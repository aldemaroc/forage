"""Configuration loading for Forage.

Resolution order:
  1. Built-in defaults (this module)
  2. YAML file (FORAGE_CONFIG env var, default /etc/forage/config.yaml)
  3. Env vars (secrets / overrides only)

The YAML file deep-merges over the defaults, so partial files are fine.
Secrets NEVER belong in the YAML; they come from the environment.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, Optional

import yaml

DEFAULT_CONFIG_PATH = "/etc/forage/config.yaml"

DEFAULTS: Dict[str, Any] = {
    "server": {
        "host": "0.0.0.0",
        "port": 3672,
        "workers": 2,
        "log_level": "info",
        "max_inflight": 64,  # generous global cap on concurrent search/extract work per worker; 0 = unlimited
    },
    "cache": {
        "enabled": True,
        "max_entries": 500,
        "search": {"enabled": True, "ttl": 300},
        "extract": {"enabled": False, "ttl": 3600},
    },
    "search": {
        "searxng_url": "http://searxng:8080",
        "default_lang": "pt-BR",
        "engines": ["google", "bing", "duckduckgo"],
        "timeout": 15,
        "provider": "forage",             # "forage" (default; own SERP engines) or "searxng"
        "serp_timeout": 20,               # provider=forage: seconds per SERP render
        "resolve_urls": True,             # provider=forage: spend engine redirect tokens (Google /goto)
        "resolve_timeout": 8,             # seconds per redirect resolution request
        "resolve_budget": 15,             # seconds for the whole URL resolution pass
    },
    "extract": {
        "timeout": 30,
        "max_content_chars": 100000,
        "only_main_content": True,
        "engine": "readability",   # "readability" (default; Readability.js + markdownify) or "trafilatura"
        "user_agent": "ForageBot/0.1 (+https://github.com/aldemaroc/forage)",
        "browser_user_agent": None,
        "respect_robots": False,
        "force_render": False,
        "wait_for": None,
        "min_content_chars": 200,
        "raw_content_markdown": True,
        "prefer_markdown": True,   # negotiate Accept: text/markdown; use native markdown when the server serves it
        "allow_private_targets": False,  # block private/loopback/link-local/metadata targets
        "fake_ip_ranges": [],  # trusted local-proxy fake-ip CIDRs (e.g. 198.18.0.0/15); metadata/LAN/loopback stay blocked
        "max_download_bytes": 134217728,  # 128 MiB hard cap on any single download (static or document)
        "domain_overrides": {},
    },
    "browser": {
        "engine": "scrapling",   # "scrapling" (default; StealthyFetcher, strongest anti-bot), "playwright", "patchright", "chrome-local"
        "cdp_url": "",       # engine=obscura: CDP endpoint of the Obscura server (http://host:port or ws://host:port)
        "min_idle": 1,
        "max_instances": 5,
        "idle_timeout": 60,
        "headless": True,
        "search": {
            # Browser that renders the SERP pages (only used when
            # search.provider=forage). Independent from the extract browser:
            # search defaults to headful, because headless Chromium is flagged
            # as automation by Google on the very first request. The instance
            # is opened at the start of a search and closed at the end of it.
            "headless": False,
            "local": True,          # allow the browser shipped in the container
            "cdp_url": "",          # when set (or browser.cdp_url), CDP wins over local
            "engine": "playwright",
            "humanize": True,       # mouse move + small scroll before each SERP
            "min_interval": 2.5,    # seconds between SERP renders (jittered)
            "retries": 2,           # per-engine retries when classified as a challenge
            "retry_backoff": 6.0,
            "settle_ms": 1200,      # extra wait after the results start rendering
            "user_agent": None,
        },
        "launch_timeout": 30,
        "stealth": True,
        "network_idle_timeout": 5,
        "scroll_steps": 0,
        "challenge_timeout": 15,
        "solve_cloudflare": False,
        "fallback_solver": True,
        # Per-search-engine browser overrides (provider=forage only).
        # Key = search engine id (google/bing/yahoo/duckduckgo), value = browser
        # engine id OR an ordered LIST of browser engine ids (fallback chain:
        # if the first one hits a challenge, the next one is tried, e.g.
        # google: [scrapling, chrome-local]). Engines not listed here use
        # browser.engine. Empty dict = all use browser.engine.
        "search_engine_overrides": {},
        # Scrapling session recycling / idle close (see BrowserConfig).
        "render_timeout_grace": 20,
        "session_max_renders": 200,
        "session_max_age": 21600,
        "close_pages_when_idle": True,
        "session_idle_timeout": 120,
    },
    "auth": {"enabled": False},
}

logger = logging.getLogger(__name__)


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into ``base`` (new dict)."""
    merged = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


@dataclass(frozen=True)
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 3672
    workers: int = 2
    max_inflight: int = 64  # generous cap on concurrent work per worker; 0 = unlimited
    log_level: str = "info"
    # Every browser driver runs in its own session and its owner kills the session
    # on teardown. This interval belongs to the supervisor's janitor, which only
    # handles sessions whose owning worker died before it could close them.
    janitor_interval: int = 30


# Keys that older config files still carry. They are dropped with a warning
# instead of failing the load: an operator upgrading the image should not have to
# edit the config file for a knob that no longer exists.
RETIRED_SERVER_KEYS = ("reap_orphans", "reap_interval")

# Top-level sections a config file may set. Anything else is reported and
# ignored (see _filter_known).
CONFIG_SECTIONS = ("server", "cache", "search", "extract", "browser", "auth", "metrics")


def _field_names(cls: type) -> frozenset:
    return frozenset(item.name for item in fields(cls))  # type: ignore[arg-type]


def _filter_known(section: str, cls: type, data: Any) -> Dict[str, Any]:
    """Drop keys the dataclass does not know, warning once per key.

    A config file written for a newer image than the one running, or a typo,
    must not stop the service from starting: the unknown key is ignored, the
    built-in default applies, and the startup log says which key was dropped.
    """
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Config section {section} deve ser um mapa: {data!r}")
    known = _field_names(cls)
    kept: Dict[str, Any] = {}
    for key, value in data.items():
        if key in known:
            kept[key] = value
        else:
            logger.warning(
                "Config key %s.%s is not used by this version and was ignored "
                "(the built-in default applies); check the key name or the "
                "image version",
                section,
                key,
            )
    return kept


def _warn_unknown_sections(data: Dict[str, Any]) -> None:
    for key in data:
        if key not in CONFIG_SECTIONS:
            logger.warning(
                "Config section '%s' is not used by this version and was ignored",
                key,
            )



@dataclass(frozen=True)
class MetricsConfig:
    """Prometheus exposition at GET /metrics (and GET /admin/metrics)."""

    enabled: bool = True
    # Same idea as SearXNG's general.open_metrics: when set, the scrape needs
    # HTTP Basic auth whose password is this value (the username is ignored).
    # Empty means the endpoint is open, which is fine behind a private network.
    open_metrics: str = ""


@dataclass(frozen=True)
class CacheOpConfig:
    enabled: bool = True
    ttl: int = 300


@dataclass(frozen=True)
class CacheConfig:
    enabled: bool = True
    max_entries: int = 500
    sweep_interval: int = 30  # drop expired entries (and hand memory back to the OS) every N seconds
    search: CacheOpConfig = field(default_factory=lambda: CacheOpConfig(True, 300))
    extract: CacheOpConfig = field(default_factory=lambda: CacheOpConfig(False, 3600))


@dataclass(frozen=True)
class SearchConfig:
    searxng_url: str = "http://searxng:8080"
    default_lang: str = "pt-BR"
    engines: tuple = ("google", "bing", "duckduckgo")
    timeout: int = 15
    provider: str = "forage"  # "forage" (default; own SERP engines) or "searxng"
    serp_timeout: int = 20  # provider=forage: seconds per SERP render
    resolve_urls: bool = True  # provider=forage: follow engine redirect tokens for the exact URL
    resolve_timeout: int = 8  # provider=forage: seconds per redirect resolution request
    resolve_budget: int = 15  # provider=forage: seconds for the whole resolution pass


@dataclass(frozen=True)
class DomainOverride:
    """Per-domain extraction overrides.

    Fields are Optional so an override can set only what it cares about.
    ``pattern`` is the YAML key it was declared under (e.g. ``amazon.*`` or
    ``reddit.com/r/``); it is carried here so url_rewrite knows the match.
    """

    pattern: str
    force_render: Optional[bool] = None
    full_text: Optional[bool] = None
    engine: Optional[str] = None    # "trafilatura" (default) or "readability"
    wait_for: Optional[str] = None
    url_rewrite: Optional[str] = None
    scroll: Optional[bool] = None
    timeout: Optional[int] = None
    network_idle_timeout: Optional[int] = None
    challenge_timeout: Optional[int] = None


@dataclass(frozen=True)
class ExtractConfig:
    timeout: int = 30
    max_content_chars: int = 100000
    only_main_content: bool = True
    engine: str = "readability"   # "readability" (default) or "trafilatura"
    user_agent: str = "ForageBot/0.1 (+https://github.com/aldemaroc/forage)"
    browser_user_agent: Optional[str] = None
    respect_robots: bool = False
    force_render: bool = False
    wait_for: Optional[str] = None
    min_content_chars: int = 200
    raw_content_markdown: bool = True
    prefer_markdown: bool = True
    # Refuse private, loopback, link-local and cloud metadata targets. Off by
    # default: extraction is driven by URLs the caller picks (model output or a
    # prompt-injected page), and this service usually runs on the same network
    # as the things worth not exposing.
    allow_private_targets: bool = False
    fake_ip_ranges: tuple = ()  # trusted proxy fake-ip CIDRs; empty = none (netguard drops LAN/loopback/metadata overlaps)
    max_download_bytes: int = 134217728  # 128 MiB; a URL serving more is refused, not buffered
    domain_overrides: tuple = ()


@dataclass(frozen=True)
class SearchBrowserConfig:
    """Browser used to render SERP pages (``search.provider=forage``).

    Deliberately separate from the extract browser:

    - search defaults to **headful**. Headless Chromium (playwright,
      patchright and scrapling alike) is answered with an anti-bot page by
      Google on the first request; a headful browser on a virtual display
      renders the SERP normally.
    - the browser is **opened per search and closed at the end of it**, so
      there is no idle browser holding memory between searches.
    - ``cdp_url`` (falling back to ``browser.cdp_url``) points at an existing
      Chrome over CDP. When both CDP and ``local`` are configured, CDP wins.
    """

    headless: bool = False
    local: bool = True
    cdp_url: str = ""
    engine: str = "playwright"  # local mode: playwright or patchright
    humanize: bool = True
    min_interval: float = 2.5
    retries: int = 2
    retry_backoff: float = 6.0
    settle_ms: int = 1200
    user_agent: Optional[str] = None


@dataclass(frozen=True)
class BrowserConfig:
    engine: str = "scrapling"  # "scrapling" (default), "playwright", "patchright", "obscura" or "chrome-local"
    cdp_url: str = ""  # engine=obscura: CDP endpoint (http://host:port or ws://host:port)
    min_idle: int = 1
    max_instances: int = 5
    idle_timeout: int = 60
    headless: bool = True
    search: SearchBrowserConfig = field(default_factory=SearchBrowserConfig)
    launch_timeout: int = 30
    stealth: bool = True
    network_idle_timeout: int = 5
    scroll_steps: int = 0
    challenge_timeout: int = 15  # max seconds to wait for an anti-bot challenge to auto-resolve (scrapling engine)
    solve_cloudflare: bool = False  # scrapling: use its built-in Cloudflare solver (adds ~5s/page) or the page_action poll (default)
    fallback_solver: bool = True  # on anti-bot failure, retry with scrapling + built-in solver as last resort
    search_engine_overrides: dict = field(default_factory=dict)  # search engine -> browser engine (provider=forage)
    render_timeout_grace: int = 20  # hard wall-clock cap on top of the per-URL timeout (a wedged browser must fail, not hang)
    session_max_renders: int = 200  # recycle the shared scrapling session after N renders
    session_max_age: int = 21600  # recycle the shared scrapling session after N seconds (6h)
    close_pages_when_idle: bool = True  # close the session's warm tabs when no render is in flight
    session_idle_timeout: int = 120  # close the whole browser session after N idle seconds (0 = never)


@dataclass(frozen=True)
class AuthConfig:
    enabled: bool = False


@dataclass(frozen=True)
class ForageConfig:
    server: ServerConfig
    cache: CacheConfig
    search: SearchConfig
    extract: ExtractConfig
    browser: BrowserConfig
    auth: AuthConfig
    source_path: str
    metrics: MetricsConfig = field(default_factory=MetricsConfig)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], source_path: str) -> "ForageConfig":
        _warn_unknown_sections(data)
        for name in CONFIG_SECTIONS:
            if name in data and not isinstance(data[name], dict):
                raise ValueError(f"Config section {name} deve ser um mapa: {data[name]!r}")
        server = data.get("server", {})
        cache = data.get("cache", {})
        search = _filter_known("search", SearchConfig, data.get("search", {}))
        extract = data.get("extract", {})
        browser = data.get("browser", {})
        auth = data.get("auth", {})
        metrics = data.get("metrics", {})
        server_params = {}
        for key, value in server.items():
            if key in RETIRED_SERVER_KEYS:
                logger.warning(
                    "Config key server.%s is no longer used and was ignored "
                    "(browser sessions are killed per request now)",
                    key,
                )
                continue
            server_params[key] = value
        return cls(
            server=ServerConfig(**_filter_known("server", ServerConfig, server_params)),
            cache=CacheConfig(
                enabled=cache.get("enabled", True),
                max_entries=cache.get("max_entries", 500),
                sweep_interval=cache.get("sweep_interval", 30),
                search=CacheOpConfig(
                    **_filter_known("cache.search", CacheOpConfig, cache.get("search", {}))
                ),
                extract=CacheOpConfig(
                    **_filter_known("cache.extract", CacheOpConfig, cache.get("extract", {}))
                ),
            ),
            search=SearchConfig(
                searxng_url=search.get("searxng_url", DEFAULTS["search"]["searxng_url"]),
                default_lang=search.get("default_lang", DEFAULTS["search"]["default_lang"]),
                engines=tuple(search.get("engines", DEFAULTS["search"]["engines"])),
                timeout=search.get("timeout", DEFAULTS["search"]["timeout"]),
                provider=search.get("provider", DEFAULTS["search"]["provider"]),
                serp_timeout=search.get("serp_timeout", DEFAULTS["search"]["serp_timeout"]),
                resolve_urls=bool(search.get("resolve_urls", DEFAULTS["search"]["resolve_urls"])),
                resolve_timeout=int(search.get("resolve_timeout", DEFAULTS["search"]["resolve_timeout"])),
                resolve_budget=int(search.get("resolve_budget", DEFAULTS["search"]["resolve_budget"])),
            ),
            extract=ExtractConfig(
                **_filter_known(
                    "extract",
                    ExtractConfig,
                    {
                        **extract,
                        "fake_ip_ranges": tuple(
                            [extract["fake_ip_ranges"]]
                            if isinstance(extract.get("fake_ip_ranges"), str)
                            else (extract.get("fake_ip_ranges") or ())
                        ),
                        "domain_overrides": tuple(
                            DomainOverride(
                                pattern=pattern,
                                **_filter_known(
                                    f"extract.domain_overrides[{pattern}]",
                                    DomainOverride,
                                    {
                                        key: value
                                        for key, value in (over or {}).items()
                                        if key != "pattern"
                                    },
                                ),
                            )
                            for pattern, over in extract.get("domain_overrides", {}).items()
                        ),
                    },
                )
            ),
            browser=BrowserConfig(
                **_filter_known(
                    "browser",
                    BrowserConfig,
                    {
                        **{k: v for k, v in browser.items() if k != "search"},
                        "search": SearchBrowserConfig(
                            **_filter_known(
                                "browser.search",
                                SearchBrowserConfig,
                                browser.get("search", {}),
                            )
                        ),
                    },
                )
            ),
            auth=AuthConfig(**_filter_known("auth", AuthConfig, auth)),
            source_path=source_path,
            metrics=MetricsConfig(**_filter_known("metrics", MetricsConfig, metrics)),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Effective configuration as a plain dict, in YAML file shape.

        Used by ``python -m app.config`` to print what the service actually
        runs with (defaults merged in, ``domain_overrides`` keyed by pattern
        again). A file bind-mounted read-only is never rewritten.
        """
        data = asdict(self)
        data.pop("source_path", None)
        overrides = data.get("extract", {}).pop("domain_overrides", [])
        data["extract"]["domain_overrides"] = {
            override.pop("pattern"): override for override in overrides
        }
        data["search"]["engines"] = list(data["search"].get("engines", []))
        return data

    def validate(self) -> None:
        """Raise ValueError on invalid configuration values."""
        if not (0 < self.server.port < 65536):
            raise ValueError(f"server.port inválida: {self.server.port}")
        if self.server.workers < 1:
            raise ValueError(f"server.workers deve ser >= 1: {self.server.workers}")
        if self.server.max_inflight < 0:
            raise ValueError(f"server.max_inflight deve ser >= 0 (0 = sem limite): {self.server.max_inflight}")
        if self.cache.max_entries < 1:
            raise ValueError(f"cache.max_entries deve ser >= 1: {self.cache.max_entries}")
        for name, op in (("search", self.cache.search), ("extract", self.cache.extract)):
            if op.ttl < 0:
                raise ValueError(f"cache.{name}.ttl deve ser >= 0: {op.ttl}")
        if self.extract.max_download_bytes < 1:
            raise ValueError(f"extract.max_download_bytes deve ser >= 1: {self.extract.max_download_bytes}")
        if self.browser.max_instances < 0 or self.browser.min_idle < 0:
            raise ValueError("browser pool sizes devem ser >= 0")
        if self.browser.scroll_steps < 0:
            raise ValueError("browser.scroll_steps deve ser >= 0")
        if self.browser.challenge_timeout < 0:
            raise ValueError("browser.challenge_timeout deve ser >= 0")
        if self.browser.solve_cloudflare and self.browser.engine != "scrapling":
            raise ValueError("browser.solve_cloudflare só se aplica ao engine scrapling")
        if self.browser.engine not in ("playwright", "patchright", "scrapling", "obscura", "chrome-local"):
            raise ValueError(
                f"browser.engine inválido: {self.browser.engine} (use playwright, patchright, scrapling, obscura ou chrome-local)"
            )
        if self.browser.engine in ("obscura", "chrome-local") and not self.browser.cdp_url:
            raise ValueError(
                f"browser.engine={self.browser.engine} exige browser.cdp_url (ex.: http://172.20.0.1:9222)"
            )
        if self.extract.engine not in ("trafilatura", "readability"):
            raise ValueError(
                f"extract.engine inválido: {self.extract.engine} (use trafilatura ou readability)"
            )
        if self.browser.min_idle > self.browser.max_instances and self.browser.max_instances > 0:
            raise ValueError("browser.min_idle não pode exceder browser.max_instances")
        if self.search.provider not in ("searxng", "forage"):
            raise ValueError(
                f"search.provider inválido: {self.search.provider} (use searxng ou forage)"
            )
        if self.search.serp_timeout < 1 or self.search.serp_timeout > 120:
            raise ValueError(
                f"search.serp_timeout deve estar entre 1 e 120s: {self.search.serp_timeout}"
            )
        if self.search.resolve_timeout < 1 or self.search.resolve_timeout > 60:
            raise ValueError(
                "search.resolve_timeout must be between 1 and 60s: "
                f"{self.search.resolve_timeout}"
            )
        if self.search.resolve_budget < 1 or self.search.resolve_budget > 120:
            raise ValueError(
                "search.resolve_budget must be between 1 and 120s: "
                f"{self.search.resolve_budget}"
            )
        valid_browsers = ("playwright", "patchright", "scrapling", "obscura", "chrome-local")
        sb = self.browser.search
        if sb.engine not in ("playwright", "patchright"):
            raise ValueError(
                f"browser.search.engine inválido: {sb.engine} "
                "(use playwright ou patchright; scrapling/obscura/chrome-local não "
                "se aplicam ao browser de busca)"
            )
        if sb.min_interval < 0:
            raise ValueError(f"browser.search.min_interval deve ser >= 0: {sb.min_interval}")
        if sb.retries < 0:
            raise ValueError(f"browser.search.retries deve ser >= 0: {sb.retries}")
        if sb.retry_backoff < 0:
            raise ValueError(f"browser.search.retry_backoff deve ser >= 0: {sb.retry_backoff}")
        if sb.settle_ms < 0:
            raise ValueError(f"browser.search.settle_ms deve ser >= 0: {sb.settle_ms}")
        if not sb.local and not (sb.cdp_url or self.browser.cdp_url):
            raise ValueError(
                "browser.search.local=false exige browser.search.cdp_url "
                "(ou browser.cdp_url)"
            )
        for se, be in self.browser.search_engine_overrides.items():
            chain = be if isinstance(be, (list, tuple)) else [be]
            for b in chain:
                if b not in valid_browsers:
                    raise ValueError(
                        f"browser.search_engine_overrides[{se}]: browser engine inválido {b} "
                        f"(use {', '.join(valid_browsers)})"
                    )
        for override in self.extract.domain_overrides:
            if not override.pattern:
                raise ValueError("extract.domain_overrides: padrão de domínio não pode ser vazio")
            if override.url_rewrite and "/" not in override.url_rewrite:
                raise ValueError(
                    f"extract.domain_overrides[{override.pattern}]: url_rewrite deve ser "
                    "'host[/path-prefix]' (ex.: old.reddit.com/r/): {override.url_rewrite!r}"
                )
            if override.timeout is not None and not (1 <= override.timeout <= 120):
                raise ValueError(
                    f"extract.domain_overrides[{override.pattern}]: timeout deve estar entre 1 e 120s"
                )
            if override.network_idle_timeout is not None and not (0 <= override.network_idle_timeout <= 60):
                raise ValueError(
                    f"extract.domain_overrides[{override.pattern}]: network_idle_timeout deve estar entre 0 e 60s"
                )
            if override.challenge_timeout is not None and not (0 <= override.challenge_timeout <= 120):
                raise ValueError(
                    f"extract.domain_overrides[{override.pattern}]: challenge_timeout deve estar entre 0 e 120s"
                )
            if override.engine is not None and override.engine not in ("trafilatura", "readability"):
                raise ValueError(
                    f"extract.domain_overrides[{override.pattern}]: engine deve ser trafilatura ou readability"
                )


def _load_yaml(path: str) -> Dict[str, Any]:
    """Load YAML file, returning {} when the file does not exist."""
    if not os.path.exists(path):
        logger.info("Config file not found (%s), using defaults", path)
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Falha ao parsear config YAML ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Config YAML ({path}) deve ser um mapa no nível raiz")
    return data


def load_config(path: Optional[str] = None) -> ForageConfig:
    """Load configuration from defaults + optional YAML file.

    Args:
        path: Override FORAGE_CONFIG env var and the built-in default.
    """
    config_path = path or os.environ.get("FORAGE_CONFIG") or DEFAULT_CONFIG_PATH
    file_data = _load_yaml(config_path)
    merged = deep_merge(DEFAULTS, file_data)
    config = ForageConfig.from_dict(merged, source_path=config_path)
    config.validate()
    return config


def _main(argv: Optional[list] = None) -> int:
    """Print the effective configuration (defaults merged in) as YAML.

    ``python -m app.config`` prints what the service will actually run with,
    which is the file plus every built-in default, and also surfaces the keys
    and sections that were ignored. Nothing is written back: the file may be a
    read-only bind mount, and rewriting it would drop its comments.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m app.config",
        description="Print the effective Forage configuration as YAML.",
    )
    parser.add_argument(
        "--path",
        default=None,
        help="Config file to read (default: FORAGE_CONFIG, then %s)" % DEFAULT_CONFIG_PATH,
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        config = load_config(args.path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(yaml.safe_dump(config.to_dict(), sort_keys=False, default_flow_style=False), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
