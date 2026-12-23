"""Outbound target policy: private, loopback, link-local and cloud metadata.

Extraction fetches URLs chosen by the caller (a model, or a page that injected
a prompt). httpx and the browser follow redirects on their own, so a public URL
can land on the LAN, on the Docker host gateway or on a cloud metadata
endpoint and Forage would hand the body back. This module answers one question
- may Forage dial this target? - and it is applied before every fetch, on
every redirect hop and on the URL the browser ends up at.

``extract.allow_private_targets: true`` lifts the check for private ranges.
Cloud metadata endpoints stay blocked either way.

``extract.fake_ip_ranges`` declares the synthetic DNS blocks a local
transparent proxy answers with (Mihomo/Clash/Surge/sing-box fake-ip, e.g.
``198.18.0.0/15``). Names that resolve to one of those sentinel addresses are
allowed through without broadly enabling private targets; the proxy itself
resolves and dials the real public host. The declaration is an explicit trust
grant, so ranges overlapping loopback, link-local, metadata, real LAN/CGNAT or
a catch-all are refused at compile time and the always-blocked floor is never
exempted.
"""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import logging
import socket
from typing import Any, Optional, Sequence
from urllib.parse import urljoin, urlsplit

logger = logging.getLogger(__name__)

_HTTP_SCHEMES = frozenset({"http", "https"})

_METADATA_HOSTNAMES = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "instance-data.ec2.internal",
    }
)

# IMDS addresses: AWS/GCP/Azure/OpenStack, AWS over IPv6, Alibaba Cloud.
_METADATA_IPS = frozenset({"169.254.169.254", "fd00:ec2::254", "100.100.100.200"})


class TargetBlocked(Exception):
    """The outbound target was refused by policy."""


# Address classes an ``extract.fake_ip_ranges`` declaration can never excuse.
# A local proxy owns none of them, and a declaration is trusted for whatever it
# names, so an entry overlapping one of these (including a catch-all such as
# 0.0.0.0/0, which overlaps the listed LAN nets) would make real internal hosts
# dialable. Such entries are dropped with a warning instead. Mirrors the floor
# used by the Hermes Agent ``security.fake_ip_ranges`` implementation.
_FAKE_IP_UNDECLARABLE_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/32", "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "169.254.0.0/16", "100.64.0.0/10",  # link-local (covers IMDS) + CGNAT (covers Alibaba)
    "::/128", "::1/128", "fc00::/7", "fe80::/10",  # unspecified, loopback, ULA (covers fd00:ec2::254), link-local
))


@functools.lru_cache(maxsize=16)
def _compile_fake_networks(key: tuple[str, ...]) -> tuple[Any, ...]:
    """Parse declared fake-ip CIDRs once, dropping invalid/over-broad entries.

    Cached on the sorted tuple of raw strings, so a static process config is
    compiled a single time and parse warnings are not re-logged per request.
    """
    networks = []
    for entry in key:
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            logger.warning("Ignoring unparseable extract.fake_ip_ranges entry: %r", entry)
            continue
        clash = next(
            (
                r
                for r in _FAKE_IP_UNDECLARABLE_NETWORKS
                if r.version == net.version and net.overlaps(r)
            ),
            None,
        )
        if clash is not None:
            logger.warning(
                "Ignoring extract.fake_ip_ranges entry %r: it overlaps %s, which stays blocked",
                entry,
                clash,
            )
            continue
        networks.append(net)
    return tuple(networks)


def _fake_networks(fake_ip_ranges: Optional[Sequence[str]]) -> tuple[Any, ...]:
    """Normalize list/tuple/str/None config into compiled fake-ip networks."""
    if not fake_ip_ranges:
        return ()
    if isinstance(fake_ip_ranges, str):
        fake_ip_ranges = (fake_ip_ranges,)
    key = tuple(sorted({str(r).strip() for r in fake_ip_ranges if str(r).strip()}))
    if not key:
        return ()
    return _compile_fake_networks(key)


def _ip_reason(
    ip: Any,
    allow_private: bool,
    fake_nets: Sequence[Any] = (),
) -> Optional[str]:
    # An IPv4-mapped IPv6 address (e.g. ::ffff:169.254.169.254) carries the
    # embedded IPv4 in ipv4_mapped. Without unwrapping it, str(ip) is the mixed
    # IPv6 form and never matches the IPv4 metadata set, so an
    # allow_private=True deployment would let a mapped metadata address through.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if str(ip) in _METADATA_IPS:
        return "cloud metadata endpoint"
    if allow_private:
        return None
    if ip.is_multicast:
        return "multicast address"
    if ip.is_loopback:
        return "loopback address"
    if ip.is_link_local:
        return "link-local address"
    if ip.is_unspecified:
        return "unspecified address"
    # Explicitly declared proxy sentinel range (fake-ip DNS). The hard floors
    # above (metadata, loopback, link-local, multicast, unspecified) already
    # returned, and config compilation refused LAN/CGNAT/catch-all entries, so
    # this only relaxes the broad private/reserved/global classification for
    # the block the administrator declared (e.g. 198.18.0.0/15).
    if fake_nets:
        for net in fake_nets:
            if net.version == ip.version and ip in net:
                return None
    if ip.is_private:
        return "private address"
    if ip.is_reserved:
        return "reserved address"
    if not ip.is_global:
        return "non-public address"
    return None


def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return [str(info[4][0]) for info in infos]


def block_reason(
    url: str,
    *,
    allow_private: bool,
    fake_ip_ranges: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """Reason the target is refused, or None when it may be dialled.

    Every DNS answer is checked, so a name that resolves to one public and one
    private address is refused. A name that does not resolve is refused too:
    the request could not be made safely, and a proxy would resolve it instead.
    """
    fake_nets = _fake_networks(fake_ip_ranges)
    try:
        parts = urlsplit(url)
    except ValueError:
        return "unparseable URL"
    scheme = (parts.scheme or "").lower()
    if scheme not in _HTTP_SCHEMES:
        return f"unsupported URL scheme {scheme or '<empty>'!r}"
    host = (parts.hostname or "").strip().rstrip(".").lower()
    if not host:
        return "URL with no host"
    if host in _METADATA_HOSTNAMES:
        return "cloud metadata endpoint"

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return _ip_reason(literal, allow_private, fake_nets)

    if not allow_private and (host == "localhost" or host.endswith(".localhost")):
        return "loopback hostname"

    try:
        addresses = _resolve(host)
    except OSError as exc:
        return f"unresolvable host ({exc.__class__.__name__})"
    if not addresses:
        return "unresolvable host"
    for raw in addresses:
        try:
            ip = ipaddress.ip_address(raw.split("%")[0])
        except ValueError:
            return "unparseable resolved address"
        reason = _ip_reason(ip, allow_private, fake_nets)
        if reason:
            return reason
    return None


def _message(url: str, reason: str, allow_private: bool) -> str:
    host = urlsplit(url).hostname or url
    if reason == "cloud metadata endpoint":
        return f"Blocked by policy: {host} is a cloud metadata endpoint (always blocked)"
    base = f"Blocked by policy: {host} is a {reason}"
    if allow_private:
        return base
    return base + ". Set extract.allow_private_targets: true in the Forage config to allow it."


def _check(
    url: str,
    allow_private: bool,
    fake_ip_ranges: Optional[Sequence[str]] = None,
) -> None:
    reason = block_reason(
        url,
        allow_private=allow_private,
        fake_ip_ranges=fake_ip_ranges,
    )
    if reason:
        raise TargetBlocked(_message(url, reason, allow_private))


async def ensure_allowed(
    url: str,
    *,
    allow_private: bool,
    fake_ip_ranges: Optional[Sequence[str]] = None,
) -> None:
    """Raise ``TargetBlocked`` when the target is refused.

    The DNS lookup is blocking, so it runs in a worker thread: extraction is
    async and one slow resolver would otherwise stall the whole worker.
    """
    await asyncio.to_thread(_check, url, allow_private, fake_ip_ranges)


class DownloadTooLarge(Exception):
    """The response body exceeded the configured download cap."""


async def read_capped(resp: Any, max_bytes: int) -> bytes:
    """Read a streamed response body, refusing anything over ``max_bytes``.

    ``client.get`` buffers the whole body before the caller sees it, so a
    hostile or broken origin serving gigabytes would land in worker RAM
    first. Streaming through ``client.stream`` and counting bytes keeps the
    peak at the cap instead of the origin's choosing.
    """
    total = 0
    chunks: list[bytes] = []
    async for chunk in resp.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise DownloadTooLarge(f"download exceeded {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


async def get_following_redirects(
    client: Any,
    url: str,
    *,
    allow_private: bool,
    fake_ip_ranges: Optional[Sequence[str]] = None,
    headers: Optional[dict] = None,
    max_redirects: int = 10,
    max_bytes: Optional[int] = None,
) -> Any:
    """GET with redirects followed by hand, so each hop is checked.

    ``follow_redirects=True`` would let the server decide where the request
    goes after the first check. Each ``Location`` is resolved against the
    response URL and validated before it is dialled.
    """
    current = url
    for _ in range(max_redirects + 1):
        await ensure_allowed(
            current,
            allow_private=allow_private,
            fake_ip_ranges=fake_ip_ranges,
        )
        if max_bytes is not None:
            async with client.stream("GET", current, headers=headers, follow_redirects=False) as resp:
                if not resp.is_redirect or not resp.headers.get("location"):
                    body = await read_capped(resp, max_bytes)
                    # Materialize the buffered attributes callers read (.text/.content).
                    resp._content = body
                    return resp
                location = resp.headers.get("location", "")
        else:
            resp = await client.get(current, headers=headers, follow_redirects=False)
            if not resp.is_redirect:
                return resp
            location = resp.headers.get("location")
            if not location:
                return resp
        current = urljoin(str(resp.url), location)
    raise TargetBlocked(f"Blocked by policy: more than {max_redirects} redirects from {url}")
