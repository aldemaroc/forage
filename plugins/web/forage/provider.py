"""Forage web search + extract (Hermes plugin form).

Subclasses :class:`agent.web_search_provider.WebSearchProvider` and talks to
the self-hosted Forage service over local HTTP. Supports both search and
extract (the hybrid static/browser strategy lives server-side).

Config keys this provider responds to::

    web:
      search_backend: "forage"
      extract_backend: "forage"

Env vars::

    FORAGE_URL=http://localhost:3672       # base URL of the Forage service
    FORAGE_API_KEY=...                     # optional Bearer key (auth.enabled)
    FORAGE_BYPASS_CACHE=true|false         # optional: always bypass cache
    FORAGE_SEARCH_TIMEOUT=90               # optional: seconds to wait for a search
    FORAGE_EXTRACT_TIMEOUT=60              # optional: seconds to wait for an extract
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import httpx

from agent.web_search_provider import WebSearchProvider

logger = logging.getLogger(__name__)


def _env(key: str, default: str = "") -> str:
    """Read a value through Hermes' credential routes, not the bare environment.

    ``agent.secret_scope.get_secret`` is profile-aware, so a multiplexed gateway
    never hands this profile another profile's key. ``get_env_value`` and the
    process environment stay as fallbacks for older releases and plain shells.
    """
    val: Optional[str] = None
    try:
        from agent.secret_scope import get_secret

        val = get_secret(key)
    except Exception:  # noqa: BLE001
        val = None
    if val is None:
        try:
            from hermes_cli.config import get_env_value

            val = get_env_value(key)
        except Exception:  # noqa: BLE001
            val = None
    if val is None:
        val = os.getenv(key, "")
    return (val or default).strip()


def _forage_url() -> str:
    return _env("FORAGE_URL", "http://localhost:3672")


def _forage_api_key() -> Optional[str]:
    return _env("FORAGE_API_KEY") or None


def _bypass_cache() -> bool:
    return _env("FORAGE_BYPASS_CACHE", "").lower() in ("1", "true", "yes")


# Client-side HTTP timeouts, in seconds. A search renders a SERP, retries a
# challenged render and may fall back to another engine, so the service can spend
# 70 to 95s on one query without misbehaving: the client must not hang up first.
# An extract is a per-URL budget server-side (extract.timeout), so its client
# timeout only has to cover the slowest allowed extraction plus the queue.
DEFAULT_SEARCH_TIMEOUT = 90.0
DEFAULT_EXTRACT_TIMEOUT = 60.0


def _timeout(key: str, default: float) -> float:
    """Seconds from an env var, or the default when it is missing or unusable.

    Read per call, not cached at import: changing the variable only requires a new
    request, not a Hermes restart.
    """
    raw = _env(key)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("%s=%r is not a number, using %.0fs", key, raw, default)
        return default
    if value <= 0:
        logger.warning("%s=%r must be positive, using %.0fs", key, raw, default)
        return default
    return value


def _search_timeout() -> float:
    return _timeout("FORAGE_SEARCH_TIMEOUT", DEFAULT_SEARCH_TIMEOUT)


def _extract_timeout() -> float:
    return _timeout("FORAGE_EXTRACT_TIMEOUT", DEFAULT_EXTRACT_TIMEOUT)


async def _blocked_reason(url: str) -> Optional[str]:
    """Why Hermes refuses this URL, or None when it may be handed to Forage.

    Forage fetches whatever URL it is given and follows redirects on its own,
    so a model-chosen URL (or one a prompt-injected page put there) would reach
    the LAN, the Docker host gateway or cloud metadata unless the policy core's
    ``web_extract`` applies is applied here too.
    """
    from tools.url_safety import async_is_safe_url
    from tools.website_policy import check_website_access

    if not await async_is_safe_url(url):
        return "private or internal network address"
    blocked = check_website_access(url)
    if blocked:
        return blocked.get("message") or "blocked by the website policy"
    return None


def _blocked_item(url: str, reason: str, *, after_redirect: bool = False) -> Dict[str, Any]:
    label = "Blocked by policy after redirect" if after_redirect else "Blocked by policy"
    return {
        "url": url,
        "title": "",
        "content": "",
        "raw_content": "",
        "error": f"{label}: {reason}",
    }


async def _screen(urls: List[str]) -> tuple[List[str], Dict[str, Dict[str, Any]]]:
    """Split the request into URLs Forage may fetch and the refused entries."""
    allowed: List[str] = []
    refused: Dict[str, Dict[str, Any]] = {}
    for url in urls:
        reason = await _blocked_reason(url)
        if reason:
            refused[url] = _blocked_item(url, reason)
        else:
            allowed.append(url)
    return allowed, refused


async def _recheck(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Re-check the URL each entry landed on after the service's redirects."""
    checked: List[Dict[str, Any]] = []
    for item in items:
        landed = item.get("final_url")
        if landed:
            reason = await _blocked_reason(landed)
            if reason:
                item = {**_blocked_item(landed, reason, after_redirect=True),
                        "url": item.get("url") or landed}
        checked.append(item)
    return checked


def _merge(urls: List[str], refused: Dict[str, Dict[str, Any]], results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Put refused and returned entries back in the caller's input order."""
    remaining = iter(results)
    merged: List[Dict[str, Any]] = []
    for url in urls:
        if url in refused:
            merged.append(refused[url])
        else:
            merged.append(next(remaining, {"url": url, "title": "", "content": "",
                                           "raw_content": "", "error": "Missing result"}))
    return merged


class ForageWebSearchProvider(WebSearchProvider):
    """Search + extract via the self-hosted Forage service."""

    @property
    def name(self) -> str:
        return "forage"

    @property
    def display_name(self) -> str:
        return "Forage"

    def is_available(self) -> bool:
        return bool(_forage_url())

    def supports_search(self) -> bool:
        return True

    def supports_extract(self) -> bool:
        return True

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = _forage_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if _bypass_cache():
            headers["Cache-Control"] = "no-cache"
        return headers

    def search(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search via Forage; returns the Hermes web-search envelope."""
        base = _forage_url().rstrip("/")
        try:
            resp = httpx.post(
                f"{base}/search",
                json={"query": query, "limit": max(1, min(int(limit), 50))},
                headers=self._headers(),
                timeout=_search_timeout(),
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as exc:
            return {"success": False, "error": f"Forage returned HTTP {exc.response.status_code}"}
        except httpx.RequestError as exc:
            return {"success": False, "error": f"Could not reach Forage at {base}: {exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        if not data.get("success"):
            return {"success": False, "error": data.get("error", "Forage search failed")}
        return data

    async def extract(self, urls: List[str], **kwargs: Any) -> List[Dict[str, Any]]:
        """Extract URLs via Forage; returns a per-URL result list.

        The web_extract_tool expects the raw list (``{"results": [...]}``
        wrapper is applied by the tool itself), so we return ``data``
        directly, NOT the service envelope.
        """
        base = _forage_url().rstrip("/")
        fmt = kwargs.get("format") or "markdown"
        formats = ["html"] if fmt == "html" else ["markdown"]
        url_list = list(urls)
        allowed, refused = await _screen(url_list)
        if not allowed:
            return _merge(url_list, refused, [])
        error_items = lambda msg: [  # noqa: E731
            {"url": u, "title": "", "content": "", "raw_content": "", "error": msg}
            for u in allowed
        ]
        try:
            async with httpx.AsyncClient(timeout=_extract_timeout()) as client:
                resp = await client.post(
                    f"{base}/extract",
                    json={"urls": allowed, "formats": formats},
                    headers=self._headers(),
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            return _merge(url_list, refused, error_items(f"Forage returned HTTP {exc.response.status_code}"))
        except httpx.RequestError as exc:
            return _merge(url_list, refused, error_items(f"Could not reach Forage at {base}: {exc}"))
        except Exception as exc:  # noqa: BLE001
            return _merge(url_list, refused, error_items(str(exc)))
        if not data.get("success"):
            return _merge(url_list, refused, error_items(data.get("error", "Forage extract failed")))
        # The service itself honors extract.raw_content_markdown (default
        # true), so raw_content already mirrors the clean markdown; no
        # realignment needed here.
        return _merge(url_list, refused, await _recheck(data.get("data", [])))

    async def full_extract(
        self,
        urls: List[str],
        format: str = "markdown",  # noqa: A002 (Hermes tool contract kwarg)
        force_render: bool = False,
        wait_for: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Extract FULL page text (only_main_content=false) for one or more URLs.

        Backs the ``forage_full_extract`` agent tool: live per-call control to
        keep comments / forum content that trafilatura would drop as non-main.
        Same Hermes per-URL result list contract as :meth:`extract`.
        """
        base = _forage_url().rstrip("/")
        fmt = format or "markdown"
        formats = ["html"] if fmt == "html" else ["markdown"]
        url_list = list(urls)
        allowed, refused = await _screen(url_list)
        if not allowed:
            return _merge(url_list, refused, [])
        payload: Dict[str, Any] = {
            "urls": allowed,
            "formats": formats,
            "only_main_content": False,
        }
        if force_render:
            payload["force_render"] = True
        if wait_for:
            payload["wait_for"] = wait_for
        if timeout:
            payload["timeout"] = int(timeout)

        error_items = lambda msg: [  # noqa: E731
            {"url": u, "title": "", "content": "", "raw_content": "", "error": msg}
            for u in allowed
        ]
        try:
            client_timeout = float(timeout) if timeout else _extract_timeout()
            async with httpx.AsyncClient(timeout=client_timeout) as client:
                resp = await client.post(
                    f"{base}/extract",
                    json=payload,
                    headers=self._headers(),
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            return _merge(url_list, refused, error_items(f"Forage returned HTTP {exc.response.status_code}"))
        except httpx.RequestError as exc:
            return _merge(url_list, refused, error_items(f"Could not reach Forage at {base}: {exc}"))
        except Exception as exc:  # noqa: BLE001
            return _merge(url_list, refused, error_items(str(exc)))
        if not data.get("success"):
            return _merge(url_list, refused, error_items(data.get("error", "Forage extract failed")))
        return _merge(url_list, refused, await _recheck(data.get("data", [])))
