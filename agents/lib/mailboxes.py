"""Sending identities — every mailbox the machine may send from.

One mailbox on one domain tops out around 20 cold emails a day before the
domain's reputation is at risk; client-a-day volume needs several mailboxes
(and eventually several domains), each ramped on its own history. This module
is the single place that knows what mailboxes exist and how to reach them.

config.yaml  outreach.mailboxes:
  - id: hey                        # short handle used in logs, --from, and env names
    address: hey@youragency.com
    from_name: "Your Name"
    password_env: SMTP_PASSWORD    # the env var (clawbot.env) holding this mailbox's password
    anchor_date: "2026-08-19"      # "" = first real send from this mailbox
    smtp_host / smtp_port / imap_host / imap_port   # per-mailbox hosts
                                   # (Namecheap: mail.privateemail.com 465/993;
                                   #  Google Workspace: smtp.gmail.com 587 / imap.gmail.com 993)
    aliases: [old@youragency.com] # optional: addresses that now deliver to THIS mailbox —
                                   # a reply to a thread started from one is matched and answered here
    was: [old]                     # optional: ids this mailbox used to run under — old records stay its own

Mailboxes on two hosts share one domain since 2026-09-18 (Namecheap Private
Email + Google Workspace). `aliases` + `was` exist for the day one is moved:
an address kept alive as an alias of its successor hands every old thread,
send and verdict over — a thread whose sender is missing from config is
otherwise an orphan and refused.

If the list is absent, the legacy single mailbox (outreach.sender + SMTP_PASSWORD)
is used, so nothing changes until the owner adds a second line.

Secrets stay in env. Nothing here prints a password.
"""
from __future__ import annotations
import os
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent.parent
from lib.config import CFG as _CFG
OUT = _CFG.get("outreach", {}) or {}
RAMP = OUT.get("ramp", {}) or {}


def _norm(mb: dict, i: int) -> dict:
    addr = str(mb.get("address") or "").strip().lower()
    mid = str(mb.get("id") or (addr.split("@")[0] if addr else f"mb{i}")).strip()
    return {
        "id": mid,
        "address": addr,
        "from_name": mb.get("from_name") or OUT.get("from_name", ""),
        "password_env": mb.get("password_env") or ("SMTP_PASSWORD" if i == 0 else f"SMTP_PASSWORD_{mid.upper()}"),
        "anchor_date": str(mb.get("anchor_date") or "").strip(),
        "smtp_host": mb.get("smtp_host"), "smtp_port": mb.get("smtp_port"),
        "imap_host": mb.get("imap_host"), "imap_port": mb.get("imap_port"),
        "domain": addr.split("@")[-1] if "@" in addr else "",
        "enabled": bool(mb.get("enabled", True)),
        "cold": bool(mb.get("cold", True)),        # false = no cold sends from it; its threads are still answered
        "aliases": sorted({str(a).strip().lower() for a in (mb.get("aliases") or []) if "@" in str(a)}),
        "was": sorted({str(w).strip() for w in (mb.get("was") or []) if str(w).strip()}),
    }


MAILBOXES_FILE = Path(os.getenv("CLAWBOT_MAILBOXES", "") or (HERE / "mailboxes.yaml")).expanduser()


_EXTRA_OK = {"ok": True}


def _extra() -> list[dict]:
    """Mailboxes added by agents/add_mailboxes.py (agents/mailboxes.yaml) — the
    zero-typing path: a provider CSV in, mailboxes out. Config entries win on
    address collisions."""
    _EXTRA_OK["ok"] = True
    try:
        data = yaml.safe_load(MAILBOXES_FILE.read_text()) or {}
    except FileNotFoundError:
        return []
    except Exception:
        _EXTRA_OK["ok"] = False
        return []
    return [m for m in (data.get("mailboxes") or []) if isinstance(m, dict)]


_CACHE: dict = {"key": None, "value": []}


def _cache_key():
    try:
        st = MAILBOXES_FILE.stat()
        return (str(MAILBOXES_FILE), st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return (str(MAILBOXES_FILE), None)


def mailboxes() -> list[dict]:
    """Configured, enabled mailboxes in config order (the first is the primary),
    then those in agents/mailboxes.yaml. Two entries that would share an id get
    an index suffix so neither can be charged for the other's sends.

    Memoised per process on the mailboxes file's mtime: every send record is
    resolved to its mailbox through here, and ramp.py was reading and parsing
    the YAML 59,000 times per run — 13 seconds at 150 sends, and the health
    check's 30-second budget blown on a busy box (2026-09-17). Callers get
    their own copies, so nothing they change leaks back into the cache."""
    key = _cache_key()
    if _CACHE["key"] == key:
        return [dict(m) for m in _CACHE["value"]]
    value = _load_mailboxes()
    # cache only a read the file did not change under: the same key before and
    # after, and the extra file either absent or parsed clean (a half-written
    # registry must not be pinned for the rest of the process)
    if _cache_key() == key and (not MAILBOXES_FILE.exists() or _EXTRA_OK["ok"]):
        _CACHE["key"], _CACHE["value"] = key, value
    return [dict(m) for m in value]


def _load_mailboxes() -> list[dict]:
    raw = list(OUT.get("mailboxes") or [])
    if not raw:
        raw = [{"id": (OUT.get("sender") or "primary").split("@")[0], "address": OUT.get("sender", ""),
                "from_name": OUT.get("from_name", ""), "password_env": "SMTP_PASSWORD",
                "anchor_date": RAMP.get("anchor_date", "")}]
    addrs = {str(m.get("address") or "").strip().lower() for m in raw}
    for m in raw:            # an address config now claims as an alias is no longer its own mailbox
        addrs |= {str(a).strip().lower() for a in (m.get("aliases") or [])}
    for m in _extra():
        a = str(m.get("address") or "").strip().lower()
        if a and a not in addrs:
            raw.append(m); addrs.add(a)
    out, seen = [], set()
    for i, m in enumerate(raw):
        n = _norm(m, i)
        if n["id"] in seen:
            n["id"] = f"{n['id']}{i + 1}"
            if not m.get("password_env"):
                n["password_env"] = f"SMTP_PASSWORD_{n['id'].upper()}"
        seen.add(n["id"])
        out.append(n)
    return [m for m in out if m["address"] and m["enabled"]]


def orphan(mid: str, addr: str = "") -> dict:
    """A mailbox named by a state record but not (or no longer) in config — and
    not claimed by any configured mailbox's `aliases` / `was` either. It can
    never send; its threads are refused until it is re-added, and its history
    counts for its domain but for no configured mailbox's ramp."""
    addr = (addr or "").lower()
    return {"id": mid, "address": addr, "from_name": "", "password_env": "", "anchor_date": "",
            "smtp_host": None, "smtp_port": None, "imap_host": None, "imap_port": None,
            "domain": addr.split("@")[-1] if "@" in addr else "", "enabled": False, "orphan": True,
            "aliases": [], "was": []}


def primary() -> dict:
    return mailboxes()[0]


def by_id(mid: str | None) -> dict | None:
    """The mailbox with this id — or the one that says it `was` this id."""
    if not mid:
        return None
    mbs = mailboxes()
    for m in mbs:
        if m["id"] == mid:
            return m
    for m in mbs:
        if mid in m.get("was", []):
            return m
    return None


def by_address(addr: str | None) -> dict | None:
    """The mailbox at this address — or the one it is an alias of."""
    a = (addr or "").strip().lower()
    if not a:
        return None
    mbs = mailboxes()
    for m in mbs:
        if m["address"] == a:
            return m
    for m in mbs:
        if a in m.get("aliases", []):
            return m
    return None


def own_addresses() -> set:
    """Every address that is ours: each mailbox and every alias of it."""
    out = set()
    for m in mailboxes():
        out.add(m["address"])
        out |= set(m.get("aliases", []))
    return out


def record_mailbox(r: dict) -> dict:
    """The mailbox a state record belongs to. Legacy records (no mailbox field,
    no from) are the primary's; a record naming a mailbox that is not in config
    is an ORPHAN — never re-attributed to the primary."""
    mid = r.get("mailbox")
    frm = r.get("from")
    # the ADDRESS is the identity: ids are labels that can be re-suffixed when
    # config later reuses one, the address never moves
    mb = by_address(frm) or (by_id(mid) if not frm else None)
    if mb:
        return mb
    if mid or frm:
        return orphan(str(mid or (frm or "").split("@")[0]), frm or "")
    return primary()


def password(mb: dict) -> str:
    pw = os.getenv(mb["password_env"], "").strip()
    if not pw and mb["password_env"] == "SMTP_PASSWORD":
        pw = os.getenv("GMAIL_APP_PASSWORD", "").strip()   # legacy name
    # Google shows an App Password as four groups of four ("sifg xlvz ccnn lqdk");
    # pasted that way it must still log in — a real one never contains spaces
    hosts = f"{mb.get('smtp_host') or ''} {mb.get('imap_host') or ''}".lower()
    if pw and ("gmail.com" in hosts or "google.com" in hosts):
        pw = pw.replace(" ", "")
    return pw


def is_primary(mb: dict) -> bool:
    return mb.get("id") == primary().get("id")


def smtp_settings(mb: dict) -> tuple[str, int, str]:
    """(host, port, login user). The primary mailbox keeps honoring the legacy
    SMTP_HOST/SMTP_PORT/SMTP_USER env; every other mailbox logs in as its own
    address on its own (or the default) host."""
    host = str(mb.get("smtp_host") or os.getenv("SMTP_HOST", "smtp.gmail.com")).strip()
    port = int(mb.get("smtp_port") or os.getenv("SMTP_PORT", "587"))
    legacy_user = os.getenv("SMTP_USER", "").strip()
    user = legacy_user if (is_primary(mb) and not mb.get("smtp_host") and legacy_user) else mb["address"]
    return host, port, user


def imap_settings(mb: dict) -> tuple[str, int, str]:
    host = str(mb.get("imap_host") or os.getenv("IMAP_HOST", "mail.privateemail.com")).strip()
    port = int(mb.get("imap_port") or os.getenv("IMAP_PORT", "993"))
    legacy_user = os.getenv("SMTP_USER", "").strip()
    user = legacy_user if (is_primary(mb) and not mb.get("imap_host") and legacy_user) else mb["address"]
    return host, port, user


def domains() -> list[str]:
    seen, out = set(), []
    for m in mailboxes():
        if m["domain"] and m["domain"] not in seen:
            seen.add(m["domain"]); out.append(m["domain"])
    return out


def domain_cap(domain: str) -> int:
    """Cap on the SUM of cold-like sends per day across every mailbox on one domain
    (they share one reputation). outreach.domain_daily_cap, or per-domain override."""
    per = (OUT.get("domain_caps") or {}).get(domain)
    return int(per if per is not None else OUT.get("domain_daily_cap", 60))
