#!/usr/bin/env python3
"""Seed placement probe — the machine's own eyes on the inbox.

Nothing in the send path can see whether a cold email lands in the inbox or
in spam; replies are the only proxy, and zero replies is ambiguous. So each
mailbox periodically sends ONE realistic cold email to inboxes the owner owns
(a Gmail, a Yahoo), and a later pass logs in to those inboxes over IMAP and
records which folder it landed in. ramp.py reads the result:

  inbox   → placement proven this week (the reply-rate floor stops blaming placement)
  spam    → that mailbox is held at the floor + follow-ups off until a clean probe
  missing → neither folder after give_up_after_hours — alert, check the seed creds

Seed inboxes live in env (secrets), one per entry, semicolon-separated:
  SEED_INBOXES="owner@example.com|imap.gmail.com|<app password>;you@yahoo.com|imap.mail.yahoo.com|<app password>"
Gmail: turn on 2-Step Verification, then Google Account → Security → App passwords.
Yahoo: Account Security → Generate app password.

  python3 agents/seed_probe.py --send          # each mailbox → each seed inbox (weekly cron)
  python3 agents/seed_probe.py --send --only-seed you@att.net   # a seed inbox you just added
  python3 agents/seed_probe.py --check-seeds   # can we log in to each one? (sends nothing)
  python3 agents/seed_probe.py --check         # resolve pending probes (every reply-gate fire)
  python3 agents/seed_probe.py --status        # latest result per mailbox/seed
  python3 agents/seed_probe.py --observed sales spam --at yahoo   # what a human saw, per operator
  python3 agents/seed_probe.py --auth          # what each seed's provider SAW on our newest mail: SPF, DKIM d=, DMARC
  python3 agents/seed_probe.py --set-seed you@att.net --key 'the secure mail key'   # add / re-key a seed in clawbot.env (never printed)
  python3 agents/seed_probe.py --remove-seed you@yahoo.com                          # drop one (its verdicts stay; AT&T is the same operator)

A probe is read about a minute after it is sent (seed.quick_check): Gmail files
a message at delivery, so that first look IS Gmail's verdict. Half an hour
later the folder only shows what a human did since — "Not spam" tapped from a
phone before the gate looked once handed the ramp inbox verdicts Gmail never
gave. Leave probes and warm-up notes alone in the seed inbox; the machine
rescues a spam landing itself, after recording it.

Every verdict also keeps the receiver's own Authentication-Results header —
the line Gmail writes on arrival saying whether SPF passed, which domain the
DKIM signature was for (header.i=@… / header.d=…) and whether DMARC passed.
That is the "check the DKIM d= in Show original" step of every deliverability
audit, done on every note instead of once by hand: a signature for
privateemail.com rather than the sending domain passes DKIM and still fails
DMARC alignment, and only this header shows it.
"""
from __future__ import annotations
import argparse
import hashlib
import imaplib
import json
import os
import random
import re
import string
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from lib.state import STATE_DIR, append_jsonl, now_iso
from lib import mailboxes as MBX

HERE = Path(__file__).resolve().parent
from lib.config import CFG
OUT = CFG.get("outreach", {}) or {}
SEED = OUT.get("seed", {}) or {}
PLACEMENT_LOG = STATE_DIR / "placement.jsonl"
SPAM_FOLDERS = ["[Gmail]/Spam", "Spam", "Junk", "Junk Email", "Bulk Mail", "Bulk"]

SUBJECTS = ["A quick look at your website", "Your website on a phone", "Noticed something on your site"]
BODY = """Hi there — I'm a web designer in the Sierra foothills and I took a look at your site
on my phone this week. The photos deserve better than the layout is giving them, so I put
together a quick preview of what a rebuilt one-pager could look like: {link}

If it's useful, it's yours to keep. If the timing's wrong, no worries at all.

— Your Name
ref: {token}"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def seed_inboxes() -> list[dict]:
    out = []
    for n, entry in enumerate(os.getenv("SEED_INBOXES", "").split(";"), 1):
        entry = entry.strip()
        if not entry:
            continue
        parts = [p.strip() for p in entry.split("|")]
        if len(parts) < 3 or "@" not in parts[0]:
            print(f"(ignoring malformed SEED_INBOXES entry #{n} — need addr|imap_host|password)", file=sys.stderr)
            continue
        out.append({"address": parts[0].lower(), "imap_host": parts[1], "password": parts[2],
                    "imap_port": int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 993})
    return out


def records() -> list[dict]:
    if not PLACEMENT_LOG.exists():
        return []
    out = []
    for line in PLACEMENT_LOG.read_text().splitlines():
        try:
            j = json.loads(line)
            if isinstance(j, dict):
                out.append(j)
        except Exception:
            pass
    return out


def latest(days: int | None = None, include_failed: bool = False) -> dict:
    """Latest record per (mailbox, seed) — pending or resolved. A send that was
    REFUSED (hourly rail, no password) is not a probe: it is skipped here so
    the next day's cron retries instead of waiting a week."""
    cutoff = (_now() - timedelta(days=days)).isoformat() if days else ""
    out = {}
    for r in records():
        if r.get("ts", "") >= cutoff and (include_failed or r.get("result") != "send_failed"):
            out[(r.get("mailbox"), r.get("seed"))] = r
    return out


def _token(mb_id: str) -> str:
    rnd = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(5))
    return f"seed-{mb_id}-{_now().strftime('%Y%m%d')}-{rnd}"


def do_send(force: bool = False, only_seed: str = "") -> int:
    if not SEED.get("enabled", True):
        print("seed probes OFF (outreach.seed.enabled: false, the owner 2026-10-04) — nothing sent; "
              "placement is assumed good and no operator is blocked. Set it to true to probe again.")
        return 0
    seeds = seed_inboxes()
    if only_seed:   # a seed inbox just added: probe it from every mailbox, leave the others' schedule alone
        seeds = [s for s in seeds if s["address"] == only_seed.strip().lower()]
        if not seeds:
            print(f"{only_seed} is not in SEED_INBOXES")
            return 2
    if not seeds:
        print("no seed inboxes — set SEED_INBOXES in clawbot.env (see this file's docstring)")
        return 2
    every = int(SEED.get("every_days", 7))
    import send_email
    link = f"https://example-preview.{(CFG.get('demo_deploy') or {}).get('custom_domain') or 'vercel.app'}"
    sent = refused = 0
    sent_tokens = set()
    mbs = MBX.mailboxes()
    weekday = _now().weekday()
    burst = len(mbs) * len(seed_inboxes())  # probes a single day would have to send
    for i, mb in enumerate(mbs):
        if not MBX.password(mb):
            print(f"[{mb['id']}] skipped — no password")
            continue
        # spread the probes over the week once a day's burst would trip the hourly
        # rail (max_per_hour 6): each mailbox's day is a stable hash of its address
        # (adding/removing a mailbox never moves the others' day)
        day = int(hashlib.sha1(mb["address"].encode()).hexdigest(), 16) % 5
        if burst > 5 and not force and not only_seed and day != weekday:
            continue
        for sd in seeds:
            last = latest().get((mb["id"], sd["address"]))
            if last and not force:
                try:   # age counts from when the probe was SENT, with half a day of cron slack
                    age = (_now() - datetime.fromisoformat(last.get("sent_ts") or last["ts"])).total_seconds() / 86400
                except Exception:
                    age = float(every)
                if age < every - 0.5:
                    print(f"[{mb['id']} → {sd['address']}] probed {age:.1f}d ago — next in {every - age:.1f}d")
                    continue
            token = _token(mb["id"])
            rc = send_email.send(sd["address"], random.choice(SUBJECTS), BODY.format(link=link, token=token),
                                 True, mailbox=mb["id"], seed=True)
            append_jsonl(PLACEMENT_LOG, {"ts": now_iso(), "mailbox": mb["id"], "seed": sd["address"],
                                         "token": token, "result": "pending" if rc == 0 else "send_failed",
                                         "rc": rc})
            if rc == 0:
                sent += 1
                sent_tokens.add(token)
            else:
                refused += 1
    print(f"seed probes sent: {sent}" + (f" · refused/failed: {refused} (retried on the next cron fire)" if refused else ""))
    quick_check(sent_tokens)
    return 0


RECENT_SCAN = 40   # how many of the newest messages to read by hand when SEARCH draws a blank
AUTH_FIELDS = "(BODY.PEEK[HEADER.FIELDS (AUTHENTICATION-RESULTS)])"
_AUTH_METHOD_RE = re.compile(r"^\s*(spf|dkim|dmarc)\s*=\s*([a-z]+)", re.I)
_AUTH_DOMAIN_RE = re.compile(r"header\.(?:d|i)\s*=\s*@?([a-z0-9.-]+)", re.I)
_AUTH_FROM_RE = re.compile(r"header\.from\s*=\s*([a-z0-9.-]+)", re.I)
_AUTH_POLICY_RE = re.compile(r"dmarc\s*=\s*[a-z]+\s*\(\s*p=([a-z]+)", re.I)


def parse_auth_results(text: str, domains: list[str] | None = None) -> dict:
    """One Authentication-Results header value → what the receiver decided.

    {"by": "mx.google.com", "spf": "pass", "dkim": "pass", "dkim_domain":
    "youragency.com", "dmarc": "pass", "dmarc_policy": "none", "from_domain":
    "youragency.com"} — any method the header does not mention is "". Gmail
    names the DKIM domain as header.i=@domain, Outlook as header.d=domain,
    Yahoo writes both; a message can carry several dkim= results (a forwarder
    signs too), so the one for OUR domain wins, then a pass, then the first."""
    text = " ".join((text or "").split())
    if not text:
        return {}
    out = {"by": "", "spf": "", "dkim": "", "dkim_domain": "", "dmarc": "", "dmarc_policy": "", "from_domain": ""}
    m = _AUTH_POLICY_RE.search(text)
    if m:
        out["dmarc_policy"] = m.group(1).lower()
    m = _AUTH_FROM_RE.search(text)
    if m:
        out["from_domain"] = m.group(1).lower()
    stripped = re.sub(r"\([^()]*\)", " ", text)      # comments carry no results, only prose
    clauses = [c.strip() for c in stripped.split(";")]
    if clauses and not _AUTH_METHOD_RE.match(clauses[0]):
        out["by"] = clauses[0].split()[0].lower() if clauses[0] else ""
        clauses = clauses[1:]
    ours = [d.lower() for d in (domains or [])]
    dkims = []
    for c in clauses:
        m = _AUTH_METHOD_RE.match(c)
        if not m:
            continue
        method, result = m.group(1).lower(), m.group(2).lower()
        if method == "dkim":
            dm = _AUTH_DOMAIN_RE.search(c)
            dkims.append((result, dm.group(1).lower() if dm else ""))
        elif not out[method]:
            out[method] = result
    if dkims:
        pick = (next((d for d in dkims if d[1] and d[1] in ours), None)
                or next((d for d in dkims if d[0] == "pass"), None) or dkims[0])
        out["dkim"], out["dkim_domain"] = pick
    return out


def auth_line(auth: dict, domain: str) -> tuple[bool, str]:
    """(all good?, one line for a human). Good = SPF pass, DKIM pass FOR OUR
    DOMAIN, and DMARC pass where the receiver evaluated it."""
    if not auth:
        return True, ""
    bits, bad = [], []
    bits.append(f"spf {auth.get('spf') or '?'}")
    if auth.get("spf") and auth["spf"] != "pass":
        bad.append(f"SPF {auth['spf']}")
    dd = auth.get("dkim_domain") or ""
    bits.append(f"dkim {auth.get('dkim') or '?'}" + (f" d={dd}" if dd else ""))
    if auth.get("dkim") != "pass":
        bad.append("no passing DKIM signature" if auth.get("dkim") in ("", "none") else f"DKIM {auth.get('dkim')}")
    elif domain and dd and dd != domain.lower() and not dd.endswith("." + domain.lower()):
        bad.append(f"DKIM signed as {dd}, not {domain} — that passes DKIM and still fails DMARC alignment "
                   f"(add the domain's own DKIM key at the mail host)")
    if auth.get("dmarc"):
        bits.append(f"dmarc {auth['dmarc']}" + (f" p={auth['dmarc_policy']}" if auth.get("dmarc_policy") else ""))
        if auth["dmarc"] != "pass":
            bad.append(f"DMARC {auth['dmarc']}")
    line = " · ".join(bits) + (f" — {auth['by']}" if auth.get("by") else "")
    return (not bad), (line if not bad else line + "  ⚠️ " + "; ".join(bad))


def auth_of(M, uid) -> dict | None:
    """The receiver's Authentication-Results for one message, or None when the
    server has none / the fetch fails (never a reason to fail the check)."""
    try:
        typ, data = M.uid("FETCH", uid, AUTH_FIELDS)
        if typ != "OK":
            return None
        raw = b"".join(part[1] for part in (data or [])
                       if isinstance(part, tuple) and len(part) > 1 and isinstance(part[1], (bytes, bytearray)))
        import email
        msg = email.message_from_bytes(raw)
        vals = msg.get_all("Authentication-Results") or []
        if not vals:
            return None
        # the topmost header is the final receiver's (headers are prepended on the way in)
        auth = parse_auth_results(str(vals[0]), MBX.domains())
        return auth or None
    except Exception:
        return None


def latest_auth() -> dict:
    """Newest Authentication-Results per (mailbox, operator) from the placement log."""
    out = {}
    for r in sorted(records(), key=lambda v: v.get("ts", "")):
        if r.get("auth") and r.get("result") in ("inbox", "spam"):
            out[(r.get("mailbox"), r.get("provider") or _provider_of(r.get("seed", "")))] = r
    return out


def _token_in_message(raw: bytes, token: str) -> bool:
    """Is the token anywhere in this message once every part is decoded? The
    body is quoted-printable on the wire, so a token can straddle a soft line
    break and never appear as one string in the raw bytes."""
    if token.encode() in raw:
        return True
    try:
        import email
        msg = email.message_from_bytes(raw)
        if token in str(msg.get("Subject", "")):
            return True
        for part in msg.walk():
            if part.get_content_maintype() != "text":
                continue
            payload = part.get_payload(decode=True) or b""
            if token.encode() in payload:
                return True
    except Exception:
        pass
    return False


HEAD_FIELDS = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT CONTENT-TYPE CONTENT-TRANSFER-ENCODING)])"
HEAD_BYTES = 4096      # of body text read per candidate — our own notes are a few hundred bytes


def _fetch_bytes(M, uid, what: str) -> bytes:
    """One UID FETCH; the literal(s) joined. Raises on a dead connection."""
    typ, data = M.uid("FETCH", uid, what)
    if typ != "OK":
        return b""
    return b"".join(part[1] for part in (data or [])
                    if isinstance(part, tuple) and len(part) > 1 and isinstance(part[1], (bytes, bytearray)))


def _our_domains() -> set:
    out = set()
    try:
        for m in MBX.mailboxes():
            d = (m.get("domain") or (m.get("address") or "").rsplit("@", 1)[-1] or "").lower()
            if d:
                out.add(d)
    except Exception:
        pass
    return out


_UID_RE = re.compile(rb"UID (\d+)")


def _from_of(hdr: bytes) -> str:
    from email.utils import parseaddr
    for line in hdr.decode("utf-8", "replace").splitlines():
        if line.lower().startswith("from:"):
            return parseaddr(line[5:].strip())[1].lower()
    return ""


def scan_folder(M, folder: str, domains: set, cache: dict | None = None, count: int | None = None) -> dict:
    """{uid: (from_addr, header_bytes)} for the newest RECENT_SCAN messages in
    the selected folder that came FROM ONE OF OUR DOMAINS — read off small
    header fetches, never a body. A seed inbox is a mailbox the owner actually
    reads: the first version of this scan pulled forty full personal messages,
    attachments and all, per token per gate fire (review, 2026-09-18).

    The newest messages are taken BY POSITION when the folder's message count
    is known (SELECT reports it): one fetch of the last RECENT_SCAN sequence
    numbers with their UIDs. Gmail's SEARCH — TEXT and, for all anyone knows,
    ALL — runs on its search index, which lags a fresh spam message; the
    message list itself never does. That is how a note the owner could see in
    Spam read as "not delivered yet" (2026-09-17). Without a count (older
    servers, tests) UID SEARCH ALL is the fallback. `cache` (per connection,
    per run) makes a folder cost one pass however many tokens are pending."""
    if cache is not None and folder in cache:
        return cache[folder]
    out = {}
    got_by_position = False
    if count and count > 0:
        lo = max(1, count - RECENT_SCAN + 1)
        try:
            typ, data = M.fetch(f"{lo}:{count}", HEAD_FIELDS.replace("(BODY", "(UID BODY", 1))
            if typ == "OK":
                for part in data or []:
                    if not (isinstance(part, tuple) and len(part) > 1 and isinstance(part[1], (bytes, bytearray))):
                        continue
                    m = _UID_RE.search(part[0] if isinstance(part[0], (bytes, bytearray)) else b"")
                    if not m:
                        continue
                    got_by_position = True
                    frm = _from_of(bytes(part[1]))
                    if frm and frm.rsplit("@", 1)[-1] in domains:
                        out[m.group(1)] = (frm, bytes(part[1]))
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            got_by_position = False
    if not got_by_position:
        typ, data = M.uid("SEARCH", None, "ALL")
        all_uids = [u for u in data[0].split()] if typ == "OK" and data and data[0] else []
        for u in all_uids[-RECENT_SCAN:]:
            try:
                hdr = _fetch_bytes(M, u, HEAD_FIELDS)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                continue
            if not hdr:
                continue
            frm = _from_of(hdr)
            if frm and frm.rsplit("@", 1)[-1] in domains:
                out[u] = (frm, bytes(hdr))
    if cache is not None:
        cache[folder] = out
    return out


def find_uids(M, folder: str, token: str, readonly: bool = True, cache: dict | None = None) -> tuple[list, bool]:
    """(uids carrying the token, folder_ok) — UIDs, never sequence numbers.

    SEARCH TEXT first, because it is one round trip. When it comes back empty,
    read the newest RECENT_SCAN messages ourselves: Gmail's IMAP SEARCH runs
    on its search index, which can lag a fresh message — spam most of all —
    by minutes or longer, so a note the owner could see sitting in Spam was
    reported "pending" (2026-09-17). The scan reads headers only, keeps the
    messages from our own domains, and reads the first HEAD_BYTES of text of
    just those to match the token (a soft line break can split it on the
    wire, so the text is decoded first). A folder the server does not have is
    reported as such rather than read as "not there".

    A connection that dies mid-lookup (imaplib.IMAP4.abort, a socket error or
    timeout) PROPAGATES: reporting it as "folder fine, note not there" made
    tend() retire a spam-landed note un-rescued, for good (review 2026-09-18).
    Only a command the server refused (NO/BAD) is treated as "not here"."""
    try:
        typ, sel = M.select(f'"{folder}"', readonly=readonly)
        if typ != "OK":
            return [], False
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        return [], False
    try:
        count = int((sel or [b""])[0]) if (sel or [b""])[0] else None   # SELECT's EXISTS: the message count, index-free
    except (TypeError, ValueError):
        count = None
    try:
        typ, data = M.uid("SEARCH", None, "TEXT", f'"{token}"')
        hits = [u for u in data[0].split()] if typ == "OK" and data and data[0] else []
        if hits:
            return hits, True
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        pass
    found = []
    for u, (frm, hdr) in scan_folder(M, folder, _our_domains(), cache, count=count).items():
        try:
            head = _fetch_bytes(M, u, f"(BODY.PEEK[TEXT]<0.{HEAD_BYTES}>)")
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            continue
        if head and _token_in_message(hdr.rstrip(b"\r\n") + b"\r\n\r\n" + head, token):
            found.append(u)
    return found, True


def _find(M, folder: str, token: str) -> bool | None:
    """True = found in folder, False = not found, None = folder unavailable."""
    uids, ok = find_uids(M, folder, token, readonly=True)
    if not ok:
        return None
    return bool(uids)


def pending_tokens() -> list[dict]:
    """Every probe whose newest record is still pending (per token, so a probe
    sent before an older one resolved never hides it)."""
    by_tok = {}
    for r in records():
        if r.get("token"):
            by_tok[r["token"]] = r
    return [r for r in by_tok.values() if r.get("result") == "pending"]


def do_check(wait_min: int | None = None, tokens: set[str] | None = None) -> int:
    """Resolve pending probes older than wait_min (default seed.check_after_minutes);
    tokens narrows it to those probes only (the quick check right after a send).
    One login per seed inbox, one folder scan per run however many probes are
    pending there; a connection that dies leaves its probes pending for the
    next fire instead of guessing."""
    if not SEED.get("enabled", True):
        # OFF (2026-10-04): no more logins to the owner's inboxes from the gate either — an old
        # pending note stays pending as history; nothing reads it, nothing is blocked on it
        n = len(pending_tokens())
        print("seed probes OFF (outreach.seed.enabled: false) — no seed inbox is read" + (f"; {n} old pending probe(s) left as history" if n else ""))
        return 0
    seeds = {s["address"]: s for s in seed_inboxes()}
    wait_min = int(SEED.get("check_after_minutes", 10)) if wait_min is None else int(wait_min)
    give_up_h = int(SEED.get("give_up_after_hours", 48))
    resolved = waiting = undelivered = 0
    due: dict[str, list] = {}
    for r in sorted(pending_tokens(), key=lambda r: r.get("ts", "")):
        if tokens is not None and r.get("token") not in tokens:
            continue
        mb_id, seed = r.get("mailbox"), r.get("seed")
        try:
            age = _now() - datetime.fromisoformat(r["ts"])
        except Exception:
            age = timedelta(hours=999)
        if age < timedelta(minutes=wait_min):
            waiting += 1
            continue
        if seed not in seeds:
            print(f"[{mb_id} → {seed}] pending but that seed inbox is no longer in SEED_INBOXES")
            continue
        due.setdefault(seed, []).append((r, age))
    for seed, items in due.items():
        sd = seeds[seed]
        try:
            M = imaplib.IMAP4_SSL(sd["imap_host"], sd["imap_port"], timeout=60)
            M.login(sd["address"], sd["password"])
        except Exception as e:
            for r, _ in items:
                print(f"[{r.get('mailbox')} → {seed}] seed inbox IMAP error: {type(e).__name__}: {str(e)[:80]}")
            continue
        cache: dict = {}
        for r, age in items:
            mb_id = r.get("mailbox")
            result, auth, uids = None, None, []
            try:
                uids, ok = find_uids(M, "INBOX", r["token"], readonly=True, cache=cache)
                if uids:
                    result = "inbox"
                else:
                    for f in SPAM_FOLDERS:
                        uids, ok = find_uids(M, f, r["token"], readonly=True, cache=cache)
                        if uids:
                            result = "spam"
                            break
                if result and uids:
                    auth = auth_of(M, uids[-1])
            except Exception as e:
                # the connection died: this probe and the rest at this seed stay pending
                print(f"[{mb_id} → {seed}] seed inbox IMAP error: {type(e).__name__}: {str(e)[:80]} — retried next fire")
                break
            if result is None:
                if age > timedelta(hours=give_up_h):
                    result = "missing"
                else:
                    print(f"[{mb_id} → {seed}] not delivered yet ({int(age.total_seconds()//60)}m) — will re-check")
                    undelivered += 1
                    continue
            row = {"ts": now_iso(), "mailbox": mb_id, "seed": seed, "token": r["token"],
                   "result": result, "sent_ts": r["ts"]}
            if auth:
                row["auth"] = auth
            append_jsonl(PLACEMENT_LOG, row)
            icon = {"inbox": "✅", "spam": "🚨", "missing": "❓"}[result]
            mb = MBX.by_id(mb_id) or {}
            good, aline = auth_line(auth or {}, mb.get("domain", ""))
            print(f"{icon} [{mb_id} → {seed}] {result.upper()}" + (f"   ({aline})" if aline else ""))
            resolved += 1
        try:
            M.logout()
        except Exception:
            pass
    if not resolved:
        # a probe in flight is NOT "nothing pending" — saying so reads as a lost
        # send when the note is actually sitting in the seed inbox already
        if waiting:
            print(f"{waiting} probe(s) sent less than {wait_min}m ago — too fresh to judge; the next gate fire reads them")
        elif undelivered:
            print(f"{undelivered} probe(s) not in the seed inbox yet — the next gate fire reads them")
        else:
            print("no pending seed probes to resolve")
    return 0


def quick_check(tokens: set[str]) -> int:
    """Read a probe's folder right after sending it. Gmail decides inbox-or-spam
    at delivery, seconds after the send, so this first look is Gmail's verdict;
    by the next gate fire the folder shows whatever a human did since — Your Name
    tapping "Not spam" on two warm-up notes before the gate looked handed the
    ramp two inbox verdicts Gmail never gave (2026-09-14). A note that has not
    arrived yet stays pending for the normal --check. seed.quick_check: false
    turns this off (tests; a seed provider that delivers slowly)."""
    if not tokens or not SEED.get("quick_check", True):
        return 0
    delay = int(SEED.get("quick_check_seconds", 75))
    if delay > 0:
        time.sleep(delay)
    return do_check(wait_min=0, tokens=set(tokens))


def _provider_of(addr_or_name: str) -> str:
    """'me@yahoo.com' or 'yahoo' → the operator name the ramp buckets by."""
    v = (addr_or_name or "").strip().lower()
    if not v:
        return ""
    try:
        import ramp
        return ramp.seed_operator(v)      # an address, an operator name, or a bare consumer domain (att.net → yahoo)
    except Exception:
        return v.rsplit("@", 1)[-1] if "@" in v else v


def do_observed(mb_id: str, result: str, seed: str | None = None, note: str = "", at: str = "") -> int:
    """A human saw where this mailbox's mail really landed — record THAT.
    Refused while the probe is OFF: a verdict nothing enforces would only print
    "cold sends … are refused" claims that are not true (2026-10-04).

    Two shapes, because placement is per operator:
      --at yahoo            record a verdict for one operator directly. Needs no
                            probe and no seed inbox — the only way to log what you
                            saw in an inbox the machine cannot log in to.
      (no --at)             correct the mailbox's newest resolved probe, keeping
                            its token and send time. REFUSED when that mailbox has
                            verdicts at more than one operator: "sales is in spam"
                            is not a fact until it says WHERE, and guessing would
                            pin a Yahoo observation onto a Gmail probe (2026-09-16).
    Append-only: nothing is ever edited or deleted."""
    if not SEED.get("enabled", True):
        print("seed probes OFF (outreach.seed.enabled: false) — placement is not enforced, so there is nothing to record")
        return 2
    if result not in ("inbox", "spam"):
        print("--observed takes inbox or spam")
        return 2
    mb = MBX.by_id(mb_id)
    if not mb:
        print(f"no such mailbox: {mb_id}")
        return 2
    if mb["id"] != mb_id:
        print(f"({mb_id} is now {mb['id']} — recording under {mb['id']})")
        mb_id = mb["id"]
    if at:
        prov = _provider_of(at)
        try:
            import ramp as _ramp
            ok_name = _ramp.known_operator(prov)
            names = ", ".join(sorted(_ramp.PROVIDERS))
        except Exception:
            ok_name, names = True, "google, yahoo, microsoft, apple"
        if not ok_name:
            print(f"REFUSED — {at!r} is not an operator. Say who RUNS the inbox you looked in ({names}) or give the seed "
                  f"address itself (--at seedinbox1@gmail.com → google). A nickname would make a block nothing could lift.")
            return 2
        today = _now().date().isoformat()
        for r in reversed(records()):
            if r.get("mailbox") != mb_id or r.get("source") != "human":
                continue
            r_prov = r.get("provider") or _provider_of(r.get("seed", ""))   # the correction form carries the seed, not the operator
            if r_prov != prov:
                continue
            if r.get("ts", "")[:10] == today and r.get("result") == result:
                # a paste run twice from a phone — or the same sighting typed in both forms —
                # must not turn one look into a two-probe streak
                print(f"[{mb_id}] {result.upper()} at {prov} is already recorded today ({r.get('ts', '')[11:16]} UTC) — nothing to change")
                return 0
            break
        row = {"ts": now_iso(), "mailbox": mb_id, "seed": at if "@" in at else "", "provider": prov,
               "token": f"seen-{mb_id}-{prov}-{_now().strftime('%Y%m%d%H%M%S')}-{''.join(random.choice(string.ascii_lowercase) for _ in range(4))}",
               "result": result, "sent_ts": now_iso(), "source": "human", "note": note}
        append_jsonl(PLACEMENT_LOG, row)
        icon = {"inbox": "✅", "spam": "🚨"}[result]
        print(f"{icon} [{mb_id}] {result.upper()} at {prov} (human-observed)")
        if result == "spam":
            streak = int((OUT.get("warmup") or {}).get("inbox_streak", 2))
            print(f"   cold sends from {mb_id} to {prov} recipients are refused until {streak} probes in a row "
                  f"land in a {prov} inbox. Every other operator is unaffected — check "
                  f"`python3 agents/ramp.py` for the placement row.")
        else:
            print(f"   {prov} counts as clean for {mb_id} from now; two in a row lift a block there.")
        return 0
    seen = sorted({(r.get("provider") or _provider_of(r.get("seed", "")))
                   for r in records() if r.get("mailbox") == mb_id and r.get("result") in ("inbox", "spam")})
    if len(seen) > 1 and not seed:
        print(f"REFUSED — {mb_id} has verdicts at {', '.join(seen)}; say which one you saw: "
              f"--at {seen[0]} (or --seed <the seed address>). Recording it against the wrong operator "
              f"would block the wrong prospects.")
        return 2
    rows = [r for r in records() if r.get("mailbox") == mb_id and r.get("result") in ("inbox", "spam", "missing")
            and (not seed or r.get("seed") == seed)]
    if not rows:
        print(f"[{mb_id}] no resolved probe to correct" + (f" for seed {seed}" if seed else "")
              + " — use --at <operator> to record what you saw directly")
        return 1
    last = rows[-1]
    if last.get("result") == result:
        print(f"[{mb_id}] probe {last.get('token')} is already recorded as {result.upper()} — nothing to change")
        return 0
    if result == "inbox":
        today = _now().date().isoformat()
        prov_last = last.get("provider") or _provider_of(last.get("seed", ""))
        for r in records():
            if (r.get("mailbox") == mb_id and r.get("source") == "human" and r.get("result") == "inbox"
                    and r.get("ts", "")[:10] == today and (r.get("provider") or _provider_of(r.get("seed", ""))) == prov_last):
                print(f"[{mb_id}] an INBOX sighting at {prov_last} is already recorded today ({r.get('ts', '')[11:16]} UTC) — "
                      f"one look is one verdict, whichever form it is typed in")
                return 0
    row = {"ts": now_iso(), "mailbox": mb_id, "seed": last.get("seed"), "token": last.get("token"),
           "result": result, "sent_ts": last.get("sent_ts") or last.get("ts"),
           "source": "human", "supersedes": last.get("result"), "note": note}
    if last.get("warm"):
        row["warm"] = True
    append_jsonl(PLACEMENT_LOG, row)
    icon = {"inbox": "✅", "spam": "🚨"}[result]
    print(f"{icon} [{mb_id}] probe {last.get('token')} → {result.upper()} (human-observed; the log said {last.get('result')})")
    if result == "spam":
        streak = int((OUT.get("warmup") or {}).get("inbox_streak", 2))
        print(f"   the ramp holds {mb_id}'s cold sends at 0 and its follow-ups off until {streak} probes in a row "
              "land in the inbox on their own — leave the notes alone in the seed inbox from here")
    return 0


SEED_HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
              "yahoo.com": "imap.mail.yahoo.com", "ymail.com": "imap.mail.yahoo.com", "rocketmail.com": "imap.mail.yahoo.com",
              "att.net": "imap.mail.att.net", "sbcglobal.net": "imap.mail.att.net", "bellsouth.net": "imap.mail.att.net",
              "pacbell.net": "imap.mail.att.net", "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com",
              "live.com": "outlook.office365.com", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com",
              "aol.com": "imap.aol.com"}


def _env_file() -> Path:
    return Path(os.getenv("CLAWBOT_ENV_FILE", "") or (HERE / "deploy" / "clawbot.env")).expanduser()


def _seed_line_value(lines: list[str]) -> tuple[int, str]:
    """(index of the last SEED_INBOXES assignment, its unquoted value) — (-1, '') when none."""
    import shlex
    idx, val = -1, ""
    for i, line in enumerate(lines):
        body = line.strip()
        if body.startswith("export "):
            body = body[7:].strip()
        if not body.startswith("SEED_INBOXES="):
            continue
        raw = body[len("SEED_INBOXES="):]
        try:
            parts = shlex.split(raw, posix=True)
            val = parts[0] if parts else ""
        except ValueError:
            val = raw.strip("'\"")
        idx = i
    return idx, val


def _write_env(env: Path, lines: list[str]) -> None:
    """Rewrite clawbot.env atomically (mode 600); the temp file never outlives a failure."""
    env.parent.mkdir(parents=True, exist_ok=True)
    tmp = env.with_name(env.name + ".tmp")
    try:
        tmp.write_text("\n".join(lines) + "\n")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, env)
    finally:
        try:
            if tmp.exists():
                os.unlink(tmp)
        except OSError:
            pass


def do_set_seed(address: str, key: str, host: str = "", port: int = 993) -> int:
    """Add a seed inbox to clawbot.env's SEED_INBOXES, or re-key one that is
    there — the one line in that file the machine edits itself, because a
    phone cannot safely edit a quoted, semicolon-joined value. The key is
    never printed. Other lines are left byte for byte as they were."""
    addr = (address or "").strip().lower()
    key = (key or "").strip()
    if "@" not in addr or not key:
        print("--set-seed needs an address and --key")
        return 2
    dom = addr.rsplit("@", 1)[-1]
    host = (host or SEED_HOSTS.get(dom, "")).strip()
    if not host:
        print(f"no known IMAP host for @{dom} — pass --host imap.example.com")
        return 2
    if dom in ("gmail.com", "googlemail.com"):
        key = key.replace(" ", "")          # Google shows App Passwords in groups of four
    env = _env_file()
    lines = env.read_text().splitlines() if env.exists() else []
    idx, cur = _seed_line_value(lines)
    entries = [e.strip() for e in cur.split(";") if e.strip()]
    new_entry = f"{addr}|{host}|{key}" + (f"|{port}" if int(port) != 993 else "")
    replaced = False
    for i, e in enumerate(entries):
        if e.split("|")[0].strip().lower() == addr:
            entries[i] = new_entry
            replaced = True
    if not replaced:
        entries.append(new_entry)
    value = ";".join(entries)
    quoted = "'" + value.replace("'", "'\"'\"'") + "'"
    line = f"SEED_INBOXES={quoted}"
    if idx >= 0:
        lines[idx] = line
    else:
        lines.append(line)
    _write_env(env, lines)
    print(f"seed {'re-keyed' if replaced else 'added'}: {addr} via {host}:{port} — {len(entries)} seed inbox(es) in {env.name}. "
          f"Log in to prove the key: python3 agents/seed_probe.py --check-seeds (after `set -a; source {env}; set +a`)")
    return 0


def do_remove_seed(address: str) -> int:
    """Take a seed inbox out of SEED_INBOXES in clawbot.env. Its verdicts stay on
    file — placement is per OPERATOR, and a Yahoo seed read by hand and an AT&T
    seed the machine can log in to are the same operator (Yahoo runs AT&T
    mail), so dropping the unreadable one loses nothing (2026-09-19)."""
    addr = (address or "").strip().lower()
    if "@" not in addr:
        print("--remove-seed needs an address")
        return 2
    env = _env_file()
    lines = env.read_text().splitlines() if env.exists() else []
    idx, cur = _seed_line_value(lines)
    entries = [e.strip() for e in cur.split(";") if e.strip()]
    keep = [e for e in entries if e.split("|")[0].strip().lower() != addr]
    if len(keep) == len(entries):
        print(f"{addr} is not in SEED_INBOXES ({len(entries)} seed inbox(es) there)")
        return 1
    value = ";".join(keep)
    lines[idx] = "SEED_INBOXES=" + "'" + value.replace("'", "'\"'\"'") + "'"
    _write_env(env, lines)
    ended = 0
    for r in pending_tokens():
        if r.get("seed") == addr:
            append_jsonl(PLACEMENT_LOG, {"ts": now_iso(), "mailbox": r.get("mailbox"), "seed": addr, "token": r.get("token"),
                                         "result": "abandoned", "sent_ts": r.get("ts"), "note": "seed removed"})
            ended += 1
    try:
        import ramp
        op = ramp.seed_operator(addr)
    except Exception:
        op = addr.rsplit("@", 1)[-1]
    left = [e.split("|")[0] for e in keep]
    same_op = [a for a in left if _provider_of(a) == op]
    print(f"seed removed: {addr} — {len(keep)} seed inbox(es) left" + (f", {ended} pending probe(s) to it closed" if ended else "")
          + f". Its verdicts stay on file under operator '{op}'"
          + (f", which {', '.join(same_op)} still covers." if same_op else
             f"; no seed covers {op} now — the warm-up stops counting it once its notes go unread for 7 days."))
    return 0


AUTH_HINT = {
    "gmail": "Gmail: 2-Step Verification on, then Google Account → Security → App passwords (16 letters, no spaces).",
    "att": "AT&T/sbcglobal: att.com → Profile → Sign-in info → Secure mail key. The account password is ALWAYS refused over IMAP.",
    "yahoo": "Yahoo: Account Security → Generate app password.",
    "outlook": "Outlook/Hotmail: account.microsoft.com → Security → App passwords (needs 2-step on).",
}


def _off_notice(what: str) -> None:
    if not SEED.get("enabled", True):
        print(f"(seed probes are OFF — {what} is a read-only login to your own inboxes, nothing is sent or moved)")


def do_check_seeds() -> int:
    """Log in to each seed inbox and read its folder list — no probe sent, no
    state written. The one check that separates "the key is wrong" from "the
    probe is still in flight": a probe sent to an inbox we cannot log in to
    just sits pending until it is given up on, which reads like a slow send
    (2026-09-15)."""
    _off_notice("--check-seeds")
    seeds = seed_inboxes()
    if not seeds:
        print("no seed inboxes — set SEED_INBOXES in clawbot.env (see this file's docstring)")
        return 2
    bad = 0
    for sd in seeds:
        addr, host = sd["address"], sd["imap_host"]
        try:
            M = imaplib.IMAP4_SSL(host, sd["imap_port"], timeout=30)
        except Exception as e:
            print(f"❌ {addr:<34} cannot reach {host}:{sd['imap_port']} — {type(e).__name__}: {str(e)[:60]}")
            bad += 1
            continue
        try:
            M.login(addr, sd["password"])
        except Exception as e:
            kind = "REFUSED the password" if isinstance(e, imaplib.IMAP4.error) else type(e).__name__
            print(f"❌ {addr:<34} {host} {kind} — {str(e)[:70]}")
            hint = next((h for k, h in AUTH_HINT.items() if k in addr.split("@")[-1] or k in host), "")
            if hint:
                print(f"   {hint}")
            print("   (the password in SEED_INBOXES is never printed here; check clawbot.env's last "
                  "field for this entry, and keep the line in SINGLE quotes so a $ survives)")
            bad += 1
            try:
                M.logout()
            except Exception:
                pass
            continue
        folders = []
        try:
            typ, data = M.list()
            if typ == "OK":
                for row in data or []:
                    line = row.decode("utf-8", "replace") if isinstance(row, bytes) else str(row)
                    name = line.split(' "/" ')[-1].split(' "." ')[-1].strip().strip('"')
                    if name:
                        folders.append(name)
        except Exception:
            pass
        spam = [f for f in folders if f in SPAM_FOLDERS] or [f for f in SPAM_FOLDERS if f in folders]
        inbox_ok = False
        try:
            inbox_ok = M.select("INBOX", readonly=True)[0] == "OK"
        except Exception:
            pass
        try:
            M.logout()
        except Exception:
            pass
        print(f"✅ {addr:<34} login OK · INBOX {'readable' if inbox_ok else 'NOT readable'} · "
              f"spam folder: {spam[0] if spam else 'NONE of the known names — a spam landing would read as MISSING'}")
        if not spam and folders:
            print(f"   folders seen: {', '.join(folders[:8])}")
        if not inbox_ok or not spam:
            bad += 1
    print(f"SEEDS_OK={len(seeds) - bad}/{len(seeds)}")
    return 1 if bad else 0


def do_auth(scan: int = 8) -> int:
    """Log in to every seed inbox and read the receiver's Authentication-Results
    on the newest messages from each of our mailboxes — inbox and spam folder
    both. Sends nothing, writes nothing. Exit 1 when any mailbox's newest mail
    at any seed shows a failing or misaligned result."""
    _off_notice("--auth")
    seeds = seed_inboxes()
    if not seeds:
        print("no seed inboxes — set SEED_INBOXES in clawbot.env")
        return 2
    ours = {m["address"]: m for m in MBX.mailboxes()}
    domains = MBX.domains()
    import email as _email
    from email.utils import parseaddr, parsedate_to_datetime
    bad = shown = unreadable = 0
    for sd in seeds:
        addr = sd["address"]
        try:
            M = imaplib.IMAP4_SSL(sd["imap_host"], sd["imap_port"], timeout=30)
            M.login(addr, sd["password"])
        except Exception as e:
            print(f"❌ {addr:<34} cannot log in — {type(e).__name__}: {str(e)[:60]} (seed_probe.py --check-seeds)")
            unreadable += 1
            continue
        newest = {}     # our address → (date, folder, auth)
        for folder in ["INBOX"] + SPAM_FOLDERS:
            try:
                typ, _ = M.select(f'"{folder}"', readonly=True)
                if typ != "OK":
                    continue
            except Exception:
                continue
            uids = []
            for d in domains:
                try:
                    typ, data = M.uid("SEARCH", None, "FROM", f'"@{d}"')
                    if typ == "OK" and data and data[0]:
                        uids += data[0].split()
                except Exception:
                    continue
            for u in sorted(set(uids), key=lambda x: int(x))[-scan:]:
                try:
                    typ, data = M.uid("FETCH", u, "(BODY.PEEK[HEADER.FIELDS (FROM DATE AUTHENTICATION-RESULTS)])")
                except Exception:
                    continue
                raw = b"".join(part[1] for part in (data or [])
                               if isinstance(part, tuple) and len(part) > 1 and isinstance(part[1], (bytes, bytearray)))
                if not raw:
                    continue
                h = _email.message_from_bytes(raw)
                frm = parseaddr(str(h.get("From", "")))[1].lower()
                if frm not in ours:
                    continue
                vals = h.get_all("Authentication-Results") or []
                auth = parse_auth_results(str(vals[0]), domains) if vals else {}
                date = str(h.get("Date", ""))[:31]
                try:
                    when = parsedate_to_datetime(date).timestamp()
                except Exception:
                    when = 0.0
                key = (when, folder == "INBOX", int(u))
                if frm not in newest or key > newest[frm][0]:
                    newest[frm] = (key, folder, auth, date)
        try:
            M.logout()
        except Exception:
            pass
        prov = _provider_of(addr) or addr.split("@")[-1]
        if not newest:
            print(f"— {addr:<34} nothing from our mailboxes in the newest mail there")
            continue
        for frm, (_, folder, auth, date) in sorted(newest.items()):
            mb = ours[frm]
            good, aline = auth_line(auth, mb.get("domain", ""))
            if not auth:
                aline, good = "no Authentication-Results header — this receiver does not write one", True
            where = "INBOX" if folder == "INBOX" else "SPAM"
            print(f"{'✅' if good else '⚠️ '} {mb['id']:<10} @ {prov:<9} {where:<5} {date[:16]:<16} {aline}")
            shown += 1
            if not good:
                bad += 1
    print(f"AUTH_BAD={bad} AUTH_SHOWN={shown}" + (f" SEEDS_UNREADABLE={unreadable}" if unreadable else ""))
    return 1 if bad or unreadable else 0


def do_status() -> int:
    if not SEED.get("enabled", True):
        print("seed probes OFF (outreach.seed.enabled: false) — the verdicts below are history, not enforced")
    rows = latest()
    if not rows:
        print("no seed probes yet")
        return 0
    for (mb_id, seed), r in sorted(rows.items()):
        print(f"{mb_id:<10} → {seed:<32} {r.get('result', '?'):<8} {r.get('ts', '')[:16]}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--force", action="store_true", help="with --send: ignore every_days")
    ap.add_argument("--only-seed", metavar="ADDR", default="", help="with --send: probe just this seed inbox (one you just added), from every mailbox")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--check-seeds", action="store_true",
                    help="log in to every seed inbox and show its spam folder — sends nothing, writes nothing")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--auth", action="store_true",
                    help="read each seed's Authentication-Results (SPF / DKIM d= / DMARC) on our newest mail there — sends nothing, writes nothing")
    ap.add_argument("--observed", nargs=2, metavar=("MAILBOX", "RESULT"),
                    help="a human saw where MAILBOX's newest probe really sat (inbox|spam) — record that as its verdict")
    ap.add_argument("--seed", metavar="ADDR", help="with --observed: the probe to this seed inbox")
    ap.add_argument("--at", metavar="OPERATOR", default="",
                    help="with --observed: the operator you saw it at (yahoo, google, microsoft, or a seed address) "
                         "— records a verdict directly, no probe or seed login needed")
    ap.add_argument("--note", default="", help="with --observed: what happened (e.g. 'found in Spam, tapped Not spam before the check')")
    ap.add_argument("--set-seed", metavar="ADDR", default="",
                    help="add this seed inbox to SEED_INBOXES in clawbot.env, or re-key it (needs --key; host by provider, or --host)")
    ap.add_argument("--key", default="", help="with --set-seed: the app password / secure mail key (never printed)")
    ap.add_argument("--host", default="", help="with --set-seed: the IMAP host when the provider is not a known one")
    ap.add_argument("--port", type=int, default=993, help="with --set-seed: IMAP port (993)")
    ap.add_argument("--remove-seed", metavar="ADDR", default="", help="take this seed inbox out of SEED_INBOXES (its verdicts stay)")
    a = ap.parse_args()
    if a.set_seed:
        sys.exit(do_set_seed(a.set_seed, a.key, host=a.host, port=a.port))
    if a.remove_seed:
        sys.exit(do_remove_seed(a.remove_seed))
    if a.send:
        sys.exit(do_send(force=a.force, only_seed=a.only_seed))
    if a.check_seeds:
        sys.exit(do_check_seeds())
    if a.auth:
        sys.exit(do_auth())
    if a.check:
        sys.exit(do_check())
    if a.observed:
        sys.exit(do_observed(a.observed[0], a.observed[1].lower(), seed=a.seed, note=a.note, at=a.at))
    sys.exit(do_status())
