"""Public DNS-over-HTTPS lookups — the resolver this box does NOT control.

On 2026-09-01 the VPS's own resolver returned false NXDOMAIN for three healthy
domains. Anything that decides "this domain is dead" or "this address can't
receive mail" must therefore ask a public resolver, never only the local one.
Dependency-light: plain HTTPS via requests, JSON answers.
"""
from __future__ import annotations
import requests

_DOH = ("https://dns.google/resolve", "https://cloudflare-dns.com/dns-query")


def doh_query(host: str, rtype: str = "A"):
    """Return the parsed dns-json answer dict, or None if no resolver answered."""
    for base in _DOH:
        try:
            r = requests.get(base, params={"name": host, "type": rtype},
                             headers={"accept": "application/dns-json"}, timeout=8)
            j = r.json()
            if isinstance(j, dict) and "Status" in j:
                return j
        except Exception:
            continue
    return None


def doh_status(host: str, rtype: str = "A"):
    """True = name exists (NOERROR), False = NXDOMAIN, None = could not verify."""
    j = doh_query(host, rtype)
    if j is None:
        return None
    if j.get("Status") == 3:
        return False
    if j.get("Status") == 0:
        return True
    return None


def domain_accepts_mail(domain: str):
    """True = has MX (or an A fallback), False = NXDOMAIN / no MX and no A,
    None = could not verify (public resolvers unreachable)."""
    mx = doh_query(domain, "MX")
    if mx is None:
        return None
    if mx.get("Status") == 3:
        return False
    if mx.get("Status") == 0 and mx.get("Answer"):
        return True
    a = doh_query(domain, "A")
    if a is None:
        return None
    if a.get("Status") == 0 and a.get("Answer"):
        return True
    return False
