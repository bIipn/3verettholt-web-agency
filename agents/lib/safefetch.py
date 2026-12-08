"""Safe HTTP fetch for attacker-influenced URLs (prospect pages, image links).

fetch_images.py and grade_site.py both request URLs that come from scraped,
untrusted content. Without guards that's an SSRF hole (fetch cloud-metadata /
internal hosts) and a DoS (unbounded response body). This module centralizes:

  * scheme allowlist (http/https only)
  * DNS resolution + block private/loopback/link-local/reserved IPs — re-checked
    on every redirect hop (SSRF)
  * a hard wall-clock budget and a hard byte cap while streaming (DoS)
  * optional content-type allowlist

Used by both fetchers so the policy lives in one place.
"""
from __future__ import annotations
import ipaddress
import socket
import time
from urllib.parse import urlparse

import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")


class UnsafeURL(Exception):
    pass


class BrotliUnavailable(UnsafeURL):
    """The host answered with Content-Encoding: br and this box has no brotli
    module, so the bytes are undecodable — NOT a fact about their site."""


def _has_brotli() -> bool:
    try:
        import brotli  # noqa: F401
        return True
    except Exception:
        try:
            import brotlicffi  # noqa: F401
            return True
        except Exception:
            return False


HAS_BR = _has_brotli()
ACCEPT_ENCODING = "gzip, deflate" + (", br" if HAS_BR else "")


def _host_is_public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return False
    return True


def assert_public_http(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURL(f"scheme not allowed: {p.scheme}")
    if not p.hostname:
        raise UnsafeURL("no host")
    if not _host_is_public(p.hostname):
        raise UnsafeURL(f"host resolves to a non-public address: {p.hostname}")


MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")


def safe_get(url: str, *, max_bytes: int, wall_seconds: int = 20,
             allowed_prefixes=None, max_redirects: int = 4, ua: str | None = None):
    """GET with SSRF + size + time guards. Follows redirects manually, validating
    each hop. Returns (final_url, content_bytes, content_type). Raises on violation.
    allowed_prefixes: iterable of content-type prefixes to accept (e.g. ('image/',)).
    """
    deadline = time.time() + wall_seconds
    seen = 0
    while True:
        assert_public_http(url)
        remaining = max(1, int(deadline - time.time()))
        r = requests.get(url, headers={"User-Agent": ua or UA, "Accept-Encoding": ACCEPT_ENCODING},
                         timeout=(10, remaining), stream=True, allow_redirects=False)
        if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("Location")
            r.close()
            seen += 1
            if not loc or seen > max_redirects:
                raise UnsafeURL("too many redirects / missing location")
            url = requests.compat.urljoin(url, loc)
            continue
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if allowed_prefixes and not any(ctype.startswith(p) for p in allowed_prefixes):
            r.close()
            raise UnsafeURL(f"content-type not allowed: {ctype or 'unknown'}")
        chunks, total = [], 0
        for chunk in r.iter_content(8192):
            if time.time() > deadline:
                r.close()
                raise UnsafeURL("wall-clock budget exceeded (slow-drip)")
            total += len(chunk)
            if total > max_bytes:
                r.close()
                raise UnsafeURL(f"body exceeds {max_bytes} bytes")
            chunks.append(chunk)
        r.close()
        enc = r.headers.get("Content-Encoding", "").lower()
        if "br" in [e.strip() for e in enc.split(",")] and not HAS_BR:
            # urllib3 leaves br bytes undecoded without the brotli module; grading
            # that garbage produced a false F on a Brotli-only host (2026-09-14)
            raise BrotliUnavailable("host serves Brotli-only responses and this box cannot decode them "
                                    "(python3 -m pip install --user brotli)")
        return r.url, b"".join(chunks), ctype
