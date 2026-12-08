#!/usr/bin/env python3
"""Self-ramping send budget — the machine raises its own cold-email volume a
little every day, per mailbox, throttled by real deliverability signals, so it
never spikes, never keeps pushing while a domain is hurting, and still climbs
toward the volume a client-a-day needs.

Everything numeric lives in config.yaml under outreach.ramp / outreach.follow_up
/ outreach.tiers / outreach.mailboxes. Nothing here can RAISE a cap above the
schedule; gates only ever lower. This module is READ-ONLY: it never writes
state. Cool-downs are written at event time by send_email.py (SMTP failure) and
check_replies.py (bounces, complaints, provider notices) via trip_cooldown(),
and cleared by a human with `ramp.py --clear-cooldown`.

  python3 agents/ramp.py            # human summary; the mission obeys the DECISION line
  python3 agents/ramp.py --json     # machine-readable — send_email.py + health_check.sh
  python3 agents/ramp.py --clear-cooldown   # human: lift a cool-down / provider hold

How each MAILBOX's cold budget is computed (cold + follow-up sends share it;
replies to live threads have their own cap and are untouched):
  1. tier cap   — from the mailbox's age (days since its anchor_date) via ramp.schedule
  2. smoothing  — min(tier, max(best7 + add, ceil(mult × best7))) over THAT mailbox's
                  own history (after its last cool-down): growth is earned, never doubled
  3. gates      — global cool-down; per-mailbox infra + seed placement; domain-wide
                  soft/hard bounces, opt-outs, complaints, reply-rate floor, SMTP
                  failure rate → hold / halve. Only ever lower. With the seed probe
                  off (outreach.seed.enabled: false, since 2026-10-04) placement is
                  advisory: no operator is blocked and the reply-rate floor is the
                  one placement proxy — WARN at reply_floor_sends, HOLD only at
                  reply_floor_hold_sends.
  4. domain cap — the SUM over one domain's mailboxes is clamped to domain_daily_cap
The DECISION line then splits today's remaining budget between demo-first and
audit-first sends (outreach.tiers.demo_share) and across the runs left today.
"""
from __future__ import annotations
import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from lib.state import STATE_DIR, now_iso, write_json, read_json
from lib import mailboxes as MBX

HERE = Path(__file__).resolve().parent
from lib.config import CFG
OUT = CFG.get("outreach", {}) or {}
RAMP = OUT.get("ramp", {}) or {}
FU = OUT.get("follow_up", {}) or {}
TIERS = OUT.get("tiers", {}) or {}
SEED = OUT.get("seed", {}) or {}

SENT_LOG = STATE_DIR / "outreach_sent.jsonl"
REPLIES_LOG = STATE_DIR / "replies.jsonl"
BOUNCES_LOG = STATE_DIR / "bounces.jsonl"
COMPLAINTS_LOG = STATE_DIR / "complaints.jsonl"
HOLDS_LOG = STATE_DIR / "holds.jsonl"
NO_NUDGE_LOG = STATE_DIR / "no_nudge.jsonl"   # threads the mission decided not to nudge (ramp.py --no-nudge)
PLACEMENT_LOG = STATE_DIR / "placement.jsonl"
COOLDOWN = STATE_DIR / "ramp_cooldown.json"

# Reputation-shaped rejections ONLY (panel-scoped): enhanced status 5.7.x
# except 5.7.8 (that's OUR auth failing), 4.7.x, 421, provider spam codes, and
# explicit reputation language. "User unknown", "connection refused", timeouts
# are NOT reputation — they're bounces or infrastructure and have their own gates.
REPUTATION_RE = re.compile(
    r"\b5\.7\.(?!8\b)\d+|\b4\.7\.\d+|\b421\b|\bspam\b|blocked|block.?list|blacklist|\blisted\b|"
    r"rate.?limit|too many|reputation|unsolicited|\bpolicy\b|S3140|S3150|TSS04", re.I)
INFRA_RE = re.compile(
    r"\b535\b|5\.7\.8|authentic|password|\btls\b|\bssl\b|certificate|connection|timed?.?out|"
    r"refused|unreachable|name resolution|getaddrinfo|network", re.I)
# The mail HOST's temporary answer to one of our mailboxes at SMTP time — "(454,
# b'4.7.0 Account is temporarily unavailable.')" (hey@, 2026-10-26), a 421, any
# enhanced 4.x.x — is a throttle or a lock on ONE account, not the domain's
# reputation. It rests that mailbox (gates → `relay`); it never cools the domain.
RELAY_4XX_RE = re.compile(r"^\(?\s*4\d\d\b|\b4\d\d,\s*b?'|(?<![\d.])4\.\d{1,3}\.\d{1,3}(?![\d.])")


# ── state readers ────────────────────────────────────────────────────────────
def _records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _utcnow() -> datetime:
    """UTC now — RAMP_NOW=<iso datetime> overrides it for tests/dry-runs only."""
    ov = os.getenv("RAMP_NOW", "").strip()
    if ov:
        d = datetime.fromisoformat(ov)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _day(ts: str) -> str:
    return (ts or "")[:10]


def _is_cold_like(r: dict) -> bool:
    """Cold + follow-up sends draw from the same budget; replies and seeds do not."""
    return r.get("mode") in (None, "cold", "followup")


def _mb_id(r: dict) -> str:
    return MBX.record_mailbox(r)["id"]


def _mb_domain(r: dict) -> str:
    return MBX.record_mailbox(r)["domain"]


def sent_records(mb_id: str | None = None, domain: str | None = None) -> list[dict]:
    recs = _records(SENT_LOG)
    if mb_id:
        recs = [r for r in recs if _mb_id(r) == mb_id]
    if domain:
        recs = [r for r in recs if _mb_domain(r) == domain]
    return recs


def reply_records() -> list[dict]:
    return _records(REPLIES_LOG)


def _both(r: dict) -> set:
    """A reply names the sender AND the prospect address it answers for."""
    return {(r.get(k) or "").lower() for k in ("from", "prospect") if r.get(k)}


def _hold_actions() -> dict:
    last = {}
    for r in _records(HOLDS_LOG):
        a = (r.get("address") or "").lower()
        if a:
            last[a] = r.get("action", "")
    return last


def replied_addresses() -> set:
    out = set()
    for r in reply_records():
        out |= _both(r)
    return out


def opted_out_addresses() -> set:
    out = set()
    for r in reply_records():
        if r.get("opted_out"):
            out |= _both(r)
    out |= {a for a, act in _hold_actions().items() if act == "optout"}
    return out


def held_addresses() -> set:
    return {a for a, act in _hold_actions().items() if act == "hold"}


def no_nudge_addresses() -> set:
    """Cold threads the mission marked do-not-nudge (they fixed the finding, their facts cannot fill a
    page, a wrong business…): not a follow-up candidate, no slot reserved, the nudge refused. Until
    2026-11-08 the mark lived only as prose in pipeline.md, which the ramp cannot read — so those threads
    kept reserving slots nobody could use (2026-11-06: 21 reserved, day closed at 39 of 60)."""
    return {(r.get("address") or "").lower() for r in _records(NO_NUDGE_LOG) if r.get("address")}


def mark_no_nudge(addr: str, why: str = "") -> dict:
    rec = {"ts": now_iso(), "address": (addr or "").strip().lower(), "why": " ".join((why or "").split())[:160]}
    NO_NUDGE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with NO_NUDGE_LOG.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def genuine_reply_addresses() -> set:
    """Humans who wrote back and did NOT opt out (auto-replies are never logged here)."""
    out = set()
    for r in reply_records():
        if not r.get("opted_out"):
            out |= _both(r)
    return out


def bounce_records(kind: str | None = None, days: int | None = None) -> list[dict]:
    cutoff = (_utcnow() - timedelta(days=days)).isoformat() if days else ""
    return [b for b in _records(BOUNCES_LOG)
            if (kind is None or b.get("kind", "hard") == kind) and b.get("ts", "") >= cutoff]


def bounced_addresses(days: int | None = None) -> set:
    """HARD-bounced addresses (soft/deferred are never suppressed)."""
    return {(b.get("address") or "").lower() for b in bounce_records("hard", days) if b.get("address")}


# Which company actually decides whether our mail is seen. The address domain
# is a poor guide: half the small businesses we write to are on Google
# Workspace or Microsoft 365 behind their own name, and "not one of the big
# four" is not a provider — it was 30 of 56 prospects in one bucket, which
# says nothing about anyone (2026-09-16). The MX record names the real
# operator, so resolve it once per domain and bucket by THAT. The address-
# domain table below is only the fallback for a domain not yet resolved.
PROVIDERS = {
    "google": ("gmail.com", "googlemail.com"),
    "yahoo": ("yahoo.com", "ymail.com", "rocketmail.com", "aol.com", "att.net", "sbcglobal.net",
              "pacbell.net", "bellsouth.net", "ameritech.net", "swbell.net", "nvbell.net",
              "snet.net", "flash.net", "prodigy.net", "currently.com"),
    "microsoft": ("outlook.com", "hotmail.com", "live.com", "msn.com"),
    "apple": ("icloud.com", "me.com", "mac.com"),
}

# MX hostname fragment → who actually filters the mail. First match wins, so
# the specific entries come before the general ones.
MX_OPERATORS = [
    ("google", ("google.com", "googlemail.com", "gmail-smtp-in")),
    ("microsoft", ("protection.outlook.com", "mail.protection", "outlook.com", "hotmail.com")),
    ("yahoo", ("yahoodns.net", "prodigy.net", "yahoo.com", "aol.com")),
    ("apple", ("icloud.com", "apple.com")),
    ("turbify (yahoo small business)", ("turbify.net", "bizmail.yahoo.com", "aabaco")),
    ("godaddy", ("secureserver.net", "godaddy.com")),
    ("namecheap private email", ("privateemail.com", "registrar-servers.com")),
    ("zoho", ("zoho.com", "zohomail")),
    ("rackspace", ("emailsrvr.com",)),
    ("ionos", ("kundenserver.de", "ionos.com", "1and1")),
    ("proofpoint", ("pphosted.com", "ppe-hosted.com")),
    ("mimecast", ("mimecast.com",)),
    ("barracuda", ("barracudanetworks.com",)),
    ("intermedia", ("intermedia.net",)),
    ("fastmail", ("messagingengine.com", "fastmail.com")),
    ("proton", ("protonmail.ch", "proton.me")),
    ("cpanel host (bluehost/hostgator/…)", ("websitewelcome.com", "bluehost.com", "hostgator.com",
                                            "hostmonster.com", "justhost.com", "inmotionhosting.com",
                                            "a2hosting.com", "dreamhost.com", "siteground")),
    ("web.com / network solutions", ("netsol.com", "networksolutions.com", "web.com", "register.com")),
    ("wix", ("wixdns.net", "wix.com")),
    ("squarespace", ("squarespace.com",)),
    ("earthlink / legacy ISP", ("earthlink.net", "mindspring.com", "juno.com", "netzero.net")),
    ("comcast", ("comcast.net",)),
    ("spectrum / charter", ("charter.net", "spectrum.net", "twcable")),
    ("frontier", ("frontier.com", "frontiernet.net")),
]

MX_CACHE = STATE_DIR / "mx_cache.json"
KNOWN_OPERATORS = set(PROVIDERS) | {name for name, _ in MX_OPERATORS}


def operator_from_mx(hosts) -> str:
    """Who runs the mail for these MX hosts. '' = no MX at all (the domain
    takes no mail); 'their own server' = a real MX nobody recognises, which is
    a small shop's own box or a host we have not met yet."""
    if hosts is None:
        return "unresolved"
    if not hosts:
        return "no MX (takes no mail)"
    blob = " ".join(h.lower() for h in hosts)
    for name, frags in MX_OPERATORS:
        if any(f in blob for f in frags):
            return name
    return "their own server"


def provider_of(addr: str, cache: dict | None = None) -> str:
    """The operator for one address: the MX answer when we have one, else the
    address domain when it is a consumer provider, else unresolved."""
    dom = (addr or "").lower().rsplit("@", 1)[-1]
    if cache and dom in cache:
        op = (cache[dom] or {}).get("operator")
        if op and op != "unresolved":
            return op
    for name, doms in PROVIDERS.items():
        if dom in doms:
            return name
    return "unresolved (no MX lookup yet)"


def targeting_operators() -> list[str]:
    """outreach.targeting.operators — the mail operators we write to (the owner,
    2026-10-28: google only, "they actually answer"). Empty = no rail."""
    return [str(o).strip().lower() for o in ((OUT.get("targeting") or {}).get("operators") or []) if str(o).strip()]


def operator_for(addr: str, resolve: bool = False) -> str:
    """Who runs this address's mail: the MX cache first, then — only when asked —
    one public-DNS lookup that fills the cache. 'unresolved (no MX lookup yet)'
    when neither knows."""
    cache = read_json(MX_CACHE, {}) or {}
    op = provider_of(addr, cache)
    if op.startswith("unresolved") and resolve and "@" in (addr or ""):
        try:
            op = provider_of(addr, resolve_operators([addr.lower().rsplit("@", 1)[-1]], limit=1))
        except Exception:
            pass
    return op


def targeting_verdict(addr: str, resolve: bool = False, strict: bool = False) -> tuple[str, str, str]:
    """(status, operator, why) for a cold-like send: 'ok' (allowed, or no rail),
    'skip' (an operator the rail excludes). An operator public DNS could not name
    is 'ok' on a look-ahead and 'skip' when strict — what a real send does."""
    allowed = targeting_operators()
    op = operator_for(addr, resolve=resolve)
    if not allowed:
        return "ok", op, "no targeting rail (outreach.targeting.operators is empty)"
    if op.startswith("unresolved"):
        if strict:
            return "skip", op, (f"could not confirm who runs {addr.rsplit('@', 1)[-1]}'s mail (public DNS gave no answer) — "
                                f"a real send refuses it; cold sends go only to {', '.join(allowed)}")
        return "ok", op, "operator not looked up yet — the real send looks it up and refuses one DNS cannot name"
    if op in allowed:
        return "ok", op, f"{op} is on the list"
    return "skip", op, (f"{addr} is on {op}; cold sends go only to {', '.join(allowed)} "
                        f"(outreach.targeting.operators — they are the ones who answer)")


def by_mailbox() -> dict:
    """{mailbox id: {sent, replied, bounced, opted_out}} over every real cold-like
    send ever — which of OUR addresses the answers come back to."""
    replied, bounced, opted = replied_addresses(), bounced_addresses(), opted_out_addresses()
    out: dict = {}
    seen = set()
    for r in sent_records():
        if not r.get("sent") or not _is_cold_like(r):
            continue
        addr = (r.get("to") or "").lower()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        row = out.setdefault(_mb_id(r), {"sent": 0, "replied": 0, "bounced": 0, "opted_out": 0})
        row["sent"] += 1
        row["replied"] += addr in replied
        row["bounced"] += addr in bounced
        row["opted_out"] += addr in opted
    return out


def known_operator(name: str) -> bool:
    """Is this a name placement can be judged at: a consumer provider, a mail
    operator the MX table knows, or a domain (a custom-domain seed)? A
    nickname is not — `--observed sales spam --at seedinbox` (a seed's pet
    name for a Gmail inbox, 2026-09-17) minted an operator no seed could
    ever prove clean, so the block never lifted and the placement row read
    ✗ for good."""
    n = (name or "").strip().lower()
    return bool(n) and (n in KNOWN_OPERATORS or "." in n)


def unknown_operator_rows(mb_id: str) -> dict:
    """{name: verdict count} for rows recorded at a name placement ignores."""
    out = {}
    for r in _records(PLACEMENT_LOG):
        if r.get("mailbox") != mb_id or r.get("result") not in ("inbox", "spam"):
            continue
        prov = r.get("provider") or seed_operator(r.get("seed", ""))
        if not known_operator(prov):
            out[prov] = out.get(prov, 0) + 1
    return out


def seed_operator(addr: str) -> str:
    """The operator a SEED inbox is judged at. Consumer domains are known; any
    other seed domain is resolved through the MX cache like a prospect's, and a
    domain that still cannot be resolved is keyed by itself — never by the
    "unresolved" sentinel, which would pool every such seed under one name and
    block the wrong prospects (review 2026-09-18)."""
    dom = (addr or "").lower().rsplit("@", 1)[-1]
    if not dom:
        return ""
    if "@" not in (addr or ""):
        for name, doms in PROVIDERS.items():   # "att.net" means the operator that runs it (yahoo), not a new key
            if dom in doms:
                return name
        return dom                       # already an operator name (or a custom seed's own domain)
    cache = read_json(MX_CACHE, {}) or {}
    op = provider_of(addr, cache)
    if op.startswith("unresolved"):
        try:
            cache = resolve_operators([dom], limit=1)
            op = provider_of(addr, cache)
        except Exception:
            pass
    return dom if op.startswith("unresolved") else op


def resolve_operators(domains, limit: int = 60) -> dict:
    """Fill the MX cache for these domains on PUBLIC DNS (verify_mailbox does
    the lookup; this box's own resolver lies). Bounded per run, cached forever
    — a domain's mail host changes rarely, and never mid-campaign."""
    cache = read_json(MX_CACHE, {}) or {}
    todo = [d for d in dict.fromkeys(domains) if d and d not in cache][:limit]
    if not todo:
        return cache
    try:
        import verify_mailbox
    except Exception as e:
        print(f"(could not import verify_mailbox for MX lookups: {e})", file=sys.stderr)
        return cache
    for dom in todo:
        try:
            hosts = verify_mailbox.mx_hosts(dom)
        except Exception:
            hosts = None
        op = operator_from_mx(hosts)
        if op == "unresolved":          # public DNS was unreachable — try again another day
            continue
        cache[dom] = {"mx": (hosts or [])[:3], "operator": op, "ts": now_iso()}
    try:
        write_json(MX_CACHE, cache)
    except Exception as e:
        print(f"(could not write the MX cache: {e})", file=sys.stderr)
    return cache


def prospect_addresses(since: str = "") -> list[str]:
    """Every address we really cold-emailed (cold or follow-up), once each, oldest
    first — only sends at or after `since` (an ISO UTC time) when it is given."""
    seen, out = set(), []
    for r in sent_records():
        if not r.get("sent") or not _is_cold_like(r) or (since and str(r.get("ts", "")) < since):
            continue
        addr = (r.get("to") or "").lower()
        if addr and addr not in seen:
            seen.add(addr)
            out.append(addr)
    return out


def by_provider(resolve: bool = False, since: str = "") -> dict:
    """{operator: {sent, replied, bounced, opted_out}} over every real cold-like
    send ever (or since `since`). Counts, never rates: at this volume a "reply
    rate" per operator is noise, and saying so is the point (see providers_report)."""
    addrs = prospect_addresses(since)
    cache = (resolve_operators([a.rsplit("@", 1)[-1] for a in addrs]) if resolve
             else (read_json(MX_CACHE, {}) or {}))
    replied, bounced, opted = replied_addresses(), bounced_addresses(), opted_out_addresses()
    out = {}
    for addr in addrs:
        row = out.setdefault(provider_of(addr, cache), {"sent": 0, "replied": 0, "bounced": 0, "opted_out": 0})
        row["sent"] += 1
        row["replied"] += addr in replied
        row["bounced"] += addr in bounced
        row["opted_out"] += addr in opted
    return out


def _since_iso(since: str) -> str:
    """'2026-10-28', '2026-10-28T19:30' or '…Z' → the ledger's ISO form (UTC), for comparing."""
    try:
        t = datetime.fromisoformat(str(since).strip().replace("Z", "+00:00"))
    except ValueError:
        raise SystemExit(f"--since {since!r}: give a UTC time like 2026-10-28T19:30")
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def providers_report(as_json: bool = False, resolve: bool = False, since: str = "") -> int:
    since = _since_iso(since) if since else ""
    rows = by_provider(resolve=resolve, since=since)
    allowed = targeting_operators()
    if as_json:
        print(json.dumps({"providers": rows, "thin_below": 30, **({"since": since} if since else {})}, indent=2))
        return 0
    if not rows:
        print(f"no cold sends on record{' since ' + since[:16] + ' UTC' if since else ' yet'}")
        return 0
    total = sum(r["sent"] for r in rows.values())
    print(f"WHO WE ARE WRITING TO — {total} prospect(s) {'written to since ' + since[:16] + ' UTC' if since else 'ever'}, "
          f"by who runs their mail (their MX record)")
    for name, r in sorted(rows.items(), key=lambda kv: -kv[1]["sent"]):
        print(f"  {name:<34} {r['sent']:>3} sent · {r['replied']} replied · {r['bounced']} hard-bounced · {r['opted_out']} opted out")
    unres = sum(r["sent"] for n, r in rows.items() if n.startswith("unresolved"))
    if unres:
        print(f"  {unres} address(es) not looked up yet — `python3 agents/ramp.py --providers --resolve` reads their MX")
    thin = [n for n, r in rows.items() if r["sent"] < 30]
    if thin:
        print(f"  (under 30 sends: {', '.join(thin)} — counts only, a rate there would be noise)")
    if allowed:
        print(f"  targeting: cold sends go only to {', '.join(allowed)} (outreach.targeting.operators)")
    if since:
        # the question this answers: did every cold email and follow-up since then go where the rail says?
        if allowed:
            out_known = {n: r["sent"] for n, r in rows.items() if n not in allowed and not n.startswith("unresolved")}
            out_unres = sum(r["sent"] for n, r in rows.items() if n.startswith("unresolved"))
            if not out_known and not out_unres:
                print(f"  ✅ all {total} on {', '.join(allowed)} — the targeting rail held")
            else:
                if out_known:
                    print("  ⚠️  outside the targeting list: " + ", ".join(f"{n} {v}" for n, v in sorted(out_known.items())))
                if out_unres:
                    print(f"  ⚠️  {out_unres} whose mail host was never confirmed (sent while public DNS could not say) — "
                          f"`python3 agents/ramp.py --providers --since {since[:16]} --resolve` looks them up now")
        return 0
    mbs = by_mailbox()
    if mbs:
        print("WHICH OF OUR MAILBOXES THE ANSWERS COME BACK TO")
        for mid, r in sorted(mbs.items(), key=lambda kv: -kv[1]["sent"]):
            print(f"  {mid:<12} {r['sent']:>3} sent · {r['replied']} replied · {r['bounced']} hard-bounced · {r['opted_out']} opted out")
    for n, r in sorted(rows.items(), key=lambda kv: -kv[1]["sent"]):
        if r["sent"] >= 30 and r["replied"] == 0 and not n.startswith("unresolved"):
            print(f"  ⚠️  {n}: {r['sent']} sends, zero replies — either the copy is wrong for them or we are "
                  f"not landing there. " + (f"A seed inbox on {n} is the only thing that separates the two."
                                            if placement_enforced() else
                                            "Seed probes are off: weigh it against the buckets that do reply before "
                                            "rewriting the offer for them."))
    return 0


def provider_placement(mb_id: str) -> dict:
    """{operator: {"result": inbox|spam, "clean_since": N, "blocked": bool}} for one
    mailbox, from every seed inbox's verdicts grouped by WHO RUNS THAT SEED.

    Placement is not one number. Gmail has filed us in the inbox for weeks while
    Yahoo files the same mail in spam (observed 2026-09-16) — one mailbox, two
    answers, and the prospects behind them are different people. A provider is
    blocked while its latest verdict is spam, and stays blocked until
    warmup.inbox_streak verdicts in a row land in its inbox."""
    need = int((OUT.get("warmup") or {}).get("inbox_streak", 2))
    by_prov = {}
    # one verdict per token: a human correction of a probe replaces its verdict
    # instead of standing beside it (two rows for one note forged a streak, review 2026-09-21)
    by_tok = {}
    for r in _records(PLACEMENT_LOG):
        if r.get("mailbox") != mb_id or r.get("result") not in ("inbox", "spam"):
            continue
        by_tok[r.get("token") or id(r)] = r
    for r in sorted(by_tok.values(), key=lambda v: v.get("sent_ts") or v.get("ts", "")):
        prov = r.get("provider") or seed_operator(r.get("seed", ""))
        if not known_operator(prov):
            continue          # a nickname, not an operator: nothing could ever clear it (unknown_operator_rows lists them)
        by_prov.setdefault(prov, []).append(r["result"])
    out = {}
    for prov, hist in by_prov.items():
        last_spam = max((i for i, v in enumerate(hist) if v == "spam"), default=-1)
        clean = len(hist) - last_spam - 1 if last_spam >= 0 else len(hist)
        out[prov] = {"result": hist[-1], "clean_since": clean, "verdicts": len(hist),
                     "blocked": last_spam >= 0 and clean < need}
    return out


def placement_enforced() -> bool:
    """Do seed verdicts gate anything? outreach.seed.enabled: false (the owner,
    2026-10-04: no more test mail to his own inboxes) makes the placement gate
    advisory — no operator is blocked, no mailbox is zeroed, old verdicts only
    show in the health row — and leaves the reply-rate floor as the one
    placement proxy. A verdict nobody can refresh must never block for good.
    Flip it back on and the whole rail returns."""
    return bool(SEED.get("enabled", True))


def blocked_providers(mb_id: str) -> list[str]:
    """Mail operators this mailbox must not cold-email right now (none while
    the seed probe is off)."""
    if not placement_enforced():
        return []
    return sorted(p for p, v in provider_placement(mb_id).items() if v["blocked"])


# Operators whose one rejection speaks for millions of inboxes: a spam-shaped
# bounce from any of these cools the ramp at once. Everyone else — a cPanel
# box, a shop's own server, a reseller's filter — is one receiver's opinion
# (hbfeeds.com rejected an audit for spelling out the pharmacy spam it had
# found, 2026-09-29, and every mailbox restarted from the floor), so it takes
# ramp.rejection_trip_receivers DISTINCT receivers inside rejection_window_hours.
GATEKEEPERS = {"google", "microsoft", "yahoo", "apple", "proofpoint", "mimecast", "barracuda"}
# The remote's own words name it: a DSN relayed for a prospect whose domain the
# MX cache has not met yet still carries "… - gsmtp" or "protection.outlook.com"
# in its Diagnostic-Code. Judged on the REMOTE's reply only (never the relay's
# boilerplate — our own relay is Google for three mailboxes).
GATEKEEPER_MARKERS = [
    ("google", re.compile(r"googlemail\.com|google\.com|\bgsmtp\b|gmail-smtp-in", re.I)),
    ("microsoft", re.compile(r"protection\.outlook\.com|outlook\.com|hotmail\.com|office365", re.I)),
    ("yahoo", re.compile(r"yahoodns\.net|yahoo\.com|yahooinc|aol\.com", re.I)),
    ("apple", re.compile(r"icloud\.com|apple\.com", re.I)),
    ("proofpoint", re.compile(r"pphosted\.com|ppe-hosted\.com|proofpoint", re.I)),
    ("mimecast", re.compile(r"mimecast", re.I)),
    ("barracuda", re.compile(r"barracuda", re.I)),
]


def gatekeeper_in(text: str) -> str:
    """The gatekeeper a remote's reply text names, or ''."""
    for name, rx in GATEKEEPER_MARKERS:
        if text and rx.search(text):
            return name
    return ""


def _rejection_window() -> int:
    return int(RAMP.get("rejection_window_hours", 48))


def reputation_rejections(hours: int | None = None) -> list[dict]:
    """Hard bounces inside the window whose status/diagnostic is reputation-
    shaped (the same REPUTATION_RE the DSN scanner uses), oldest first, each
    with the receiver that sent it: {ts, address, receiver, operator,
    diagnostic}. receiver = the recipient's domain, or the DSN's own key when
    the bounce named no prospect."""
    hours = _rejection_window() if hours is None else int(hours)
    cutoff = (_utcnow() - timedelta(hours=hours)).isoformat()
    mx = read_json(MX_CACHE, {}) or {}
    out = []
    for b in _records(BOUNCES_LOG):
        if b.get("ts", "") < cutoff:
            continue
        # the scanner stores the reputation text it tripped on (`reputation`); older
        # records are judged on status + diagnostic. Deferrals (4.7.x / 421, kind
        # soft) count too — REPUTATION_RE names them on purpose.
        blob = b.get("reputation") or f"{b.get('status', '')} {b.get('diagnostic', '')}"
        if not REPUTATION_RE.search(blob):
            continue
        addr = (b.get("address") or "").lower()
        # a DSN that named no prospect is keyed by the host that sent it, so two
        # unattributed notices from one host are one receiver, not two
        receiver = (addr.rsplit("@", 1)[-1] if "@" in addr
                    else "dsn:" + ((b.get("reporter") or "").lower().rsplit("@", 1)[-1] or "unattributed"))
        out.append({"ts": b.get("ts", ""), "address": addr, "receiver": receiver,
                    "operator": provider_of(addr, mx) if addr else "unresolved (no address in the DSN)",
                    "diagnostic": re.sub(r"\s+", " ", blob).strip()[:160]})
    out.sort(key=lambda r: r["ts"])
    return out


def rejection_should_trip(address: str = "", hours: int | None = None, hint: str = "") -> tuple[bool, str]:
    """After a reputation-shaped DSN has been LOGGED to bounces.jsonl: does it
    cool the ramp now? (yes/no, why). A gatekeeper's rejection, yes — known from
    the MX cache, from a one-domain public-DNS lookup when the cache has not
    met the domain yet (a prospect first written to today), or from the remote's
    own reply text (`hint`, "… - gsmtp"). Any other receiver's only once
    rejection_trip_receivers distinct receivers have said so inside the window
    — the one just logged counts. A lookup that fails is not a gatekeeper: a
    resolver hiccup must never restart every mailbox from the floor."""
    need = int(RAMP.get("rejection_trip_receivers", 2))
    win = _rejection_window() if hours is None else int(hours)
    mx = read_json(MX_CACHE, {}) or {}
    addr = (address or "").lower()
    op = provider_of(addr, mx) if "@" in addr else ""
    if "@" in addr and op.startswith("unresolved"):
        try:
            op = provider_of(addr, resolve_operators([addr.rsplit("@", 1)[-1]], limit=1))
        except Exception:
            pass
    named = gatekeeper_in(hint or "")
    if op in GATEKEEPERS or named:
        who = op if op in GATEKEEPERS else named
        return True, f"{who} is a gatekeeper — one rejection there speaks for every inbox it filters"
    receivers = {r["receiver"] for r in reputation_rejections(win)}
    if "@" in addr:
        receivers.add(addr.rsplit("@", 1)[-1])
    if need <= 1 or len(receivers) >= need:
        return True, f"{len(receivers)} distinct receivers rejected us as spam inside {win}h"
    return False, (f"one receiver's opinion ({op or 'unknown operator'}) — logged as a bounce; "
                   f"{need - len(receivers)} more distinct receiver(s) inside {win}h would trip the cool-down")


def placement_latest(days: int | None = 7) -> dict:
    """Latest RESOLVED seed result per (mailbox, seed inbox), ordered by when the
    probe was SENT (a late give-up on an old probe never overrides a newer
    probe's verdict). days=None → the latest ever, whatever its age.
    {(mailbox_id, seed): {"result": inbox|spam|missing, "ts": ..., "sent_ts": ...}}"""
    cutoff = (_utcnow() - timedelta(days=days)).isoformat() if days else ""
    out = {}
    for r in _records(PLACEMENT_LOG):
        if r.get("result") not in ("inbox", "spam", "missing"):
            continue
        sent = r.get("sent_ts") or r.get("ts", "")
        if sent < cutoff:
            continue
        key = (r.get("mailbox", ""), r.get("seed", ""))
        if key not in out or sent >= (out[key].get("sent_ts") or out[key].get("ts", "")):
            out[key] = r
    return out


# ── cool-down (written at EVENT time by the senders/scanners, read here) ────
def _relay_4xx_reason(reason: str) -> bool:
    """A cool-down reason that is the mail host's temporary 4xx to one mailbox
    (`SMTP: (454, b'4.7.0 …')`). Since 2026-10-27 that rests the mailbox (gate
    `relay`) and never cools the domain; one written before then is read as
    nothing — neither active nor a restart point for the smoothing."""
    r = (reason or "").strip()
    return r.startswith("SMTP:") and bool(RELAY_4XX_RE.search(r[5:].strip()))


def cooldown_state() -> dict:
    cd = read_json(COOLDOWN, {}) or {}
    if not cd or cd.get("until", "") <= _utcnow().isoformat():
        return {}
    if _relay_4xx_reason(cd.get("reason", "")) and not cd.get("human_clear"):
        # the window was set by a relay 4xx: it stands only if a real trip inside
        # the same window would have set it anyway
        since = (_utcnow() - timedelta(hours=int(RAMP.get("cooldown_hours", 48)))).isoformat()
        if not any(t.get("at", "") >= since and not _relay_4xx_reason(t.get("reason", ""))
                   for t in (cd.get("trips") or [])):
            return {}
    return cd


def trip_cooldown(reason: str, cap: int | None = None, hours: int | None = None,
                  human_clear: bool = False, mailbox: str | None = None) -> dict:
    """Called by send_email.py / check_replies.py when a reputation-shaped event
    happens. Global (every mailbox: reputation is shared at the domain/IP level).
    Extends (never shortens) an active cool-down. human_clear=True is the
    provider-notice case: cap 0 until `ramp.py --clear-cooldown`."""
    now = _utcnow()
    # the reason reaches the health row, the pickup file and the Telegram WARN line
    # (run_summary words the cool-down from it): no prospect address rides along in it
    reason = re.sub(r"[\w.+-]+@[\w.-]+", "<addr>", reason or "")
    cap = int(RAMP.get("cooldown_cap", 2)) if cap is None else int(cap)
    hours = int(RAMP.get("cooldown_hours", 48)) if hours is None else int(hours)
    until = now + timedelta(days=365) if human_clear else now + timedelta(hours=hours)
    raw = read_json(COOLDOWN, {}) or {}
    cur = cooldown_state()
    if cur and cur.get("until", "") > until.isoformat():
        until = datetime.fromisoformat(cur["until"])
    cap = min(cap, int(cur.get("cap", cap))) if cur else cap
    trips = list(raw.get("trips") or [])          # history survives expiry/clearing
    trips = (trips + [{"at": now.isoformat(), "reason": reason[:160], "mailbox": mailbox or ""}])[-10:]
    st = {"until": until.isoformat(), "cap": cap, "reason": reason[:160],
          "set_at": now.isoformat(), "human_clear": bool(human_clear or (cur or {}).get("human_clear")),
          "trips": trips}
    write_json(COOLDOWN, st)
    return st


def clear_cooldown() -> bool:
    """Human action. The cool-down ends now, but its history stays on file so
    smoothing restarts from the floor instead of jumping back to the old best."""
    cur = read_json(COOLDOWN, {}) or {}
    if not cur:
        return False
    was_active = cur.get("until", "") > _utcnow().isoformat()
    cur.update({"until": _utcnow().isoformat(), "cleared_at": _utcnow().isoformat(), "human_clear": False})
    write_json(COOLDOWN, cur)
    return was_active


def forget_last_trip() -> dict | None:
    """Human action for a FALSE ALARM: drop the newest trip from the record so
    the volume proven before it counts again. A real incident restarts the
    ramp from the floor on purpose; a misread account notification (Google's
    "2-Step Verification turned on", 2026-09-18) must not cost every mailbox
    its earned cap. Returns the dropped trip, or None when there was none."""
    cur = read_json(COOLDOWN, {}) or {}
    trips = list(cur.get("trips") or [])
    if not trips:
        return None
    dropped = trips.pop()
    now = _utcnow().isoformat()
    cur.update({"trips": trips, "set_at": trips[-1]["at"] if trips else "",
                "until": min(cur.get("until", now), now), "human_clear": False,
                "cleared_at": now, "false_alarm": dropped})
    write_json(COOLDOWN, cur)
    return dropped


def last_trip_at() -> str:
    """ISO time of the most recent cool-down trip, active or not ('' if never).
    A relay 4xx trip (the old rule's) is not a restart point for the smoothing."""
    cur = read_json(COOLDOWN, {}) or {}
    raw = cur.get("trips") or []
    trips = [t for t in raw if not _relay_4xx_reason(t.get("reason", ""))]
    if raw and not trips:
        return ""
    return max((t.get("at", "") for t in trips), default=cur.get("set_at", "") or "")


# ── the ramp, per mailbox ────────────────────────────────────────────────────
def enabled() -> bool:
    return bool(RAMP.get("enabled", False))


def anchor_date(mb: dict | None = None) -> date:
    mb = mb or MBX.primary()
    a = str(mb.get("anchor_date") or "").strip()
    if a:
        return date.fromisoformat(a)
    cold = [r.get("ts", "") for r in sent_records(mb["id"]) if r.get("sent") and _is_cold_like(r)]
    if cold:
        return date.fromisoformat(min(cold)[:10])
    return _utcnow().date()


def domain_age_days(today: date | None = None, mb: dict | None = None) -> int:
    today = today or _utcnow().date()
    return max(0, (today - anchor_date(mb)).days)


def tier_cap(age: int) -> tuple[int, str]:
    """(cap, tier label) from ramp.schedule; falls back to the static cap."""
    static = int(OUT.get("daily_send_cap", 5))
    cap, label = static, "static daily_send_cap (no schedule row matched)"
    for row in RAMP.get("schedule") or []:
        lo, hi = int(row.get("from_day", 0)), int(row.get("to_day", -1))
        if age >= lo and (hi < 0 or age <= hi):
            cap = int(row.get("cold_cap", static))
            label = f"days {lo}-{'∞' if hi < 0 else hi}"
    ceiling = int(RAMP.get("max_daily_cap", cap))
    return min(cap, ceiling), label


def daily_cold_counts(days: int = 7, today: date | None = None, mb_id: str | None = None) -> dict[str, int]:
    """Successful cold-like sends per calendar day for one mailbox (all if None),
    strictly BEFORE today and AFTER the last cool-down trip — volume proven
    before an incident is not proof any more, so the ramp restarts from the floor."""
    today = today or _utcnow().date()
    since = last_trip_at()
    counts: dict[str, int] = {}
    for r in sent_records(mb_id):
        if not (r.get("sent") and _is_cold_like(r)):
            continue
        if since and r.get("ts", "") <= since:
            continue
        d = _day(r.get("ts"))
        try:
            dd = date.fromisoformat(d)
        except Exception:
            continue
        if 0 < (today - dd).days <= days:
            counts[d] = counts.get(d, 0) + 1
    return counts


def smoothed_cap(tier: int, today: date | None = None, mb_id: str | None = None) -> tuple[int, str]:
    add = int(RAMP.get("smoothing_add", 2))
    mult = float(RAMP.get("smoothing_mult", 1.5))
    floor = int(RAMP.get("smoothing_floor", 2))
    best = max(daily_cold_counts(7, today, mb_id).values(), default=0)
    allowed = max(floor, best + add, int(math.ceil(mult * best)))
    cap = min(tier, allowed)
    since = last_trip_at()
    note = f"best day in last 7 = {best} → allows {allowed}"
    if since and since >= (_utcnow() - timedelta(days=7)).isoformat():
        note += f" (counting only sends after the {since[:10]} cool-down)"
    return cap, note


def used_today(today: date | None = None, mb_id: str | None = None, domain: str | None = None) -> tuple[int, int, int]:
    """(cold-like sends today, of which follow-ups, of which demo-tier)."""
    today = (today or _utcnow().date()).isoformat()
    tot = fu = demo = 0
    for r in sent_records(mb_id, domain):
        if r.get("sent") and _is_cold_like(r) and _day(r.get("ts")) == today:
            tot += 1
            if r.get("mode") == "followup":
                fu += 1
            if r.get("tier") == "demo":
                demo += 1
    return tot, fu, demo


def _rate(num: int, den: int) -> float:
    return (num / den) if den else 0.0


def domain_gates(domain: str, today: date | None = None) -> dict:
    """Signals shared by every mailbox on one domain. Returns
    {"rows": [...], "alerts": [...], "actions": [(kind, ...)], "fu_off": bool, "placement_ok": bool}
    where actions are applied per mailbox by gates(): ("halve",), ("hold",), ("floor",)."""
    now = _utcnow()
    today = today or now.date()
    rows, alerts, actions = [], [], []
    fu_off = False
    recs = sent_records(domain=domain)
    min_n = int(RAMP.get("gate_min_attempts", 20))

    def window(days, all_modes=False):
        cutoff = (now - timedelta(days=days)).isoformat()
        return [r for r in recs if (all_modes or _is_cold_like(r)) and r.get("ts", "") >= cutoff]

    # The absolute backstops are for SMALL numbers: with fewer than gate_min_attempts
    # sends in 7d, one deferral or two hard bounces are all the evidence there is.
    # Past that the RATES judge — above the gate rate → halve, above half of it →
    # hold. (4 hard bounces in 250 sends, 1.6%, held the ramp at the floor for a
    # week in October while the rate gate stood at 5%, 2026-10-27.)
    sent7 = [r for r in window(7) if r.get("sent")]
    sends7 = len(sent7)
    small = sends7 < min_n
    thr_b = float(RAMP.get("gate_bounce_rate", 0.05))
    hold_at_b = thr_b / 2

    # soft bounces / deferrals (4.x.x, "Delay") — Google: send below the deferral volume
    # before growing. A gatekeeper's 4.7.x deferral is also a reputation rejection
    # (reputation_rejections) and cools the domain on its own.
    soft24 = bounce_records("soft", 1)
    soft7 = bounce_records("soft", 7)
    if small:
        if len(soft7) >= 2:
            actions.append("halve")
            rows.append({"gate": "soft_bounces", "status": "STEP-DOWN", "detail": f"{len(soft7)} deferrals in 7d → cap halved"})
            alerts.append(f"{len(soft7)} deferrals in 7d — cap halved")
        elif soft24:
            actions.append("hold")
            rows.append({"gate": "soft_bounces", "status": "HOLD", "detail": f"{len(soft24)} deferral(s) in 24h → holding"})
        else:
            rows.append({"gate": "soft_bounces", "status": "ok", "detail": "no deferrals"})
    else:
        rate_s = _rate(len(soft7), sends7)
        if rate_s > thr_b:
            actions.append("halve")
            rows.append({"gate": "soft_bounces", "status": "STEP-DOWN", "detail": f"{len(soft7)} deferrals in {sends7} sends over 7d ({rate_s:.1%} > {thr_b:.0%}) → cap halved"})
            alerts.append(f"Deferral rate {rate_s:.1%} over 7d — cap halved")
        elif rate_s > hold_at_b:
            actions.append("hold")
            rows.append({"gate": "soft_bounces", "status": "HOLD", "detail": f"{len(soft7)} deferrals in {sends7} sends over 7d ({rate_s:.1%} > {hold_at_b:.1%}) → holding"})
        else:
            rows.append({"gate": "soft_bounces", "status": "ok", "detail": f"{len(soft7)} deferral(s) in {sends7} sends over 7d ({rate_s:.1%})"})

    # hard bounces: the rate over the sample — the last 7 days' sends once there are
    # gate_min_attempts of them, else the last min_n sends within 14d (the honest
    # small sample). Only bounces from the last 7 DAYS count: every send is
    # RCPT-verified now, a bounce older than a week is history, and at low volume
    # it would otherwise sit in the sample for weeks while the halving it causes
    # keeps the volume low — a loop.
    if small:
        sample = sorted([r for r in window(14) if r.get("sent")], key=lambda r: r.get("ts", ""))[-min_n:]
    else:
        sample = sent7
    sample_addrs = {(r.get("to") or "").lower() for r in sample}
    hard7 = len(bounced_addresses(7))
    hard_in_sample = len(bounced_addresses(7) & sample_addrs)
    rate_b = _rate(hard_in_sample, len(sample))
    if len(sample) >= min_n and rate_b > thr_b:
        actions.append("halve")
        rows.append({"gate": "bounces", "status": "STEP-DOWN", "detail": f"{hard_in_sample}/{len(sample)} of the last {len(sample)} sends hard-bounced (>{thr_b:.0%}) → cap halved"})
        alerts.append(f"Hard-bounce rate {rate_b:.0%} over the last {len(sample)} sends — cap halved; check recipient hygiene")
    elif small and hard7 >= int(RAMP.get("hard_bounce_backstop", 2)):
        actions.append("hold")
        rows.append({"gate": "bounces", "status": "HOLD", "detail": f"{hard7} hard bounce(s) in 7d → holding"})
        alerts.append(f"{hard7} hard bounces in 7d — ramp held")
    elif not small and rate_b > hold_at_b:
        actions.append("hold")
        rows.append({"gate": "bounces", "status": "HOLD", "detail": f"{hard_in_sample}/{len(sample)} sends in 7d hard-bounced ({rate_b:.1%} > {hold_at_b:.1%}) → holding"})
        alerts.append(f"Hard-bounce rate {rate_b:.1%} over 7d — ramp held; check recipient hygiene")
    else:
        rows.append({"gate": "bounces", "status": "ok", "detail": f"{hard_in_sample} hard bounces in the last {len(sample)} sends"})

    # opt-outs: STOP is a good outcome, but a cluster is a copy/targeting signal → hold + follow-ups off
    cutoff7 = (now - timedelta(days=7)).isoformat()
    cutoff14 = (now - timedelta(days=14)).isoformat()
    oo7 = sum(1 for r in reply_records() if r.get("opted_out") and r.get("ts", "") >= cutoff7)
    oo_in_sample = sum(1 for r in reply_records() if r.get("opted_out") and r.get("ts", "") >= cutoff14
                       and (_both(r) & sample_addrs))
    thr_o = float(RAMP.get("gate_optout_rate", 0.05))
    rate_o7 = _rate(oo7, sends7)
    if len(sample) >= min_n and _rate(oo_in_sample, len(sample)) > thr_o:
        actions.append("halve"); fu_off = True
        rows.append({"gate": "opt_outs", "status": "STEP-DOWN", "detail": f"{oo_in_sample}/{len(sample)} of the last {len(sample)} sends opted out (>{thr_o:.0%}) → cap halved, follow-ups off"})
        alerts.append(f"Opt-out rate {_rate(oo_in_sample, len(sample)):.0%} over the last {len(sample)} sends — cap halved, follow-ups suspended; review the copy")
    elif small and oo7 >= int(RAMP.get("optout_backstop", 2)):
        actions.append("hold"); fu_off = True
        rows.append({"gate": "opt_outs", "status": "HOLD", "detail": f"{oo7} opt-out(s) in 7d → holding, follow-ups off this week"})
        alerts.append(f"{oo7} opt-outs in 7d — ramp held, follow-ups suspended")
    elif not small and rate_o7 > thr_o / 2:
        actions.append("hold"); fu_off = True
        rows.append({"gate": "opt_outs", "status": "HOLD", "detail": f"{oo7} opt-outs in {sends7} sends over 7d ({rate_o7:.1%} > {thr_o / 2:.1%}) → holding, follow-ups off this week"})
        alerts.append(f"Opt-out rate {rate_o7:.1%} over 7d — ramp held, follow-ups suspended; review the copy")
    else:
        rows.append({"gate": "opt_outs", "status": "ok", "detail": f"{oo_in_sample} opt-outs in the last {len(sample)} sends"})

    # spam complaints (feedback loop): one is a red flag, two is a stop
    c7 = [c for c in _records(COMPLAINTS_LOG) if c.get("ts", "") >= cutoff7]
    c14 = [c for c in _records(COMPLAINTS_LOG) if c.get("ts", "") >= cutoff14]
    if len(c14) >= int(RAMP.get("complaint_stop", 2)):
        actions.append("floor"); fu_off = True
        rows.append({"gate": "complaints", "status": "STOP", "detail": f"{len(c14)} spam complaint(s) in 14d → floor, follow-ups off"})
        alerts.append(f"{len(c14)} SPAM COMPLAINTS in 14d — at the floor; fix targeting/copy before growing")
    elif c7:
        actions.append("halve"); fu_off = True
        rows.append({"gate": "complaints", "status": "STEP-DOWN", "detail": f"{len(c7)} spam complaint in 7d → cap halved, follow-ups off"})
        alerts.append(f"spam complaint in the last 7d — cap halved, follow-ups suspended")
    else:
        rows.append({"gate": "complaints", "status": "ok", "detail": f"{len(c14)} complaints in 14d"})

    # seed placement (domain view): every resolved seed in 7d landed in the inbox?
    pl = placement_latest(7)
    dom_pl = [v for (mbid, _), v in pl.items() if (MBX.by_id(mbid) or {}).get("domain") == domain]
    placement_ok = bool(dom_pl) and all(v.get("result") == "inbox" for v in dom_pl)

    # spam-shaped rejections from SMALL receivers: logged and shown, never acted on by
    # themselves — the cool-down (gates step 0) takes rejection_trip_receivers of them
    # inside the window, a gatekeeper's one (check_replies → rejection_should_trip).
    win = _rejection_window()
    need_rej = int(RAMP.get("rejection_trip_receivers", 2))
    rej = reputation_rejections(win)
    if rej and not cooldown_state():
        recv = {r["receiver"] for r in rej}
        ops = sorted({r["operator"] for r in rej})
        head = f"{len(recv)} receiver(s) rejected us as spam in {win}h ({', '.join(ops)})"
        if len(recv) >= need_rej:
            # the threshold is met and nothing is cooling: a human cleared it (or a
            # scan skipped the trip) — say that, never "one receiver's opinion"
            tail = "the cool-down was cleared or never tripped; sends continue at the ramp cap"
        else:
            tail = f"one receiver's opinion is logged, not acted on; {need_rej} distinct receivers trip the cool-down"
        rows.append({"gate": "rejections", "status": "WARN", "detail": f"{head} — {tail}"})
        alerts.append(f"{head} — " + ("no cool-down active (cleared or never tripped)" if len(recv) >= need_rej
                                      else f"logged, no cool-down; {need_rej} distinct receivers inside {win}h would trip it"))
    elif not rej:
        rows.append({"gate": "rejections", "status": "ok", "detail": f"no spam-shaped rejections in {win}h"})

    # reply-rate floor: with no open tracking, human responses are the only inbox-placement
    # proxy. 0 of reply_floor_sends aged sends → WARN: the copy or the targeting is wrong
    # (placement at Google is proven by DMARC / Authentication-Results, LIVE_OPS.md) and
    # the ramp keeps climbing. 0 of reply_floor_hold_sends → HOLD at proven volume: nobody
    # is reading, and more of the same only teaches receivers more of the same. (A HOLD
    # at 30 kept the ramp at the floor for weeks — 0 of 30 happens half the time at a
    # normal reply rate, and at 2 a day the window took weeks to roll, 2026-10-04.)
    floor_n = int(RAMP.get("reply_floor_sends", 100))
    hold_n = int(RAMP.get("reply_floor_hold_sends", 300))
    aged = [r for r in recs if r.get("sent") and r.get("mode") in (None, "cold")
            and r.get("ts", "") <= (now - timedelta(days=7)).isoformat()]
    # A send to an operator that files us in spam is not evidence about the copy:
    # nobody read it. Drop those from the sample rather than let them argue the
    # offer is wrong (8 of the first 56 prospects were on Yahoo, unseen, 2026-09-16).
    unseen_ops = set()
    for m in MBX.mailboxes():
        if m.get("domain") == domain:
            unseen_ops |= set(blocked_providers(m["id"]))
    mx = read_json(MX_CACHE, {}) or {}
    if unseen_ops:
        seen_aged = [r for r in aged if provider_of((r.get("to") or "").lower(), mx) not in unseen_ops]
        dropped = len(aged) - len(seen_aged)
        aged = seen_aged
    else:
        dropped = 0
    aged.sort(key=lambda r: r.get("ts", ""))
    recent_aged = aged[-floor_n:]
    unseen_note = (f" ({dropped} send(s) to {', '.join(sorted(unseen_ops))} left out — we are in their spam, "
                   f"so nobody read those)" if dropped else "")
    responders_all = genuine_reply_addresses() | opted_out_addresses()
    if len(recent_aged) >= floor_n:
        touched = {(r.get("to") or "").lower() for r in recent_aged}
        responders = touched & responders_all
        if responders:
            rows.append({"gate": "reply_floor", "status": "ok", "detail": f"{len(responders)} responder(s) among last {floor_n} aged sends{unseen_note}"})
        else:
            hold_sample = aged[-hold_n:] if hold_n > 0 else []
            hold_touched = {(r.get("to") or "").lower() for r in hold_sample}
            if hold_n > 0 and len(hold_sample) >= hold_n and not (hold_touched & responders_all):
                actions.append("hold")
                rows.append({"gate": "reply_floor", "status": "HOLD",
                             "detail": f"0 human responses to the last {hold_n} cold sends aged ≥7d → holding at proven volume; "
                                       f"nobody is reading — the copy or the targeting must change first{unseen_note}"})
                alerts.append(f"No human response to the last {hold_n} cold sends — holding at proven volume until the copy "
                              f"or the targeting changes (CLOSING_PLAYBOOK §0)")
            else:
                why = ("this week's seed probe landed in the inbox → copy/targeting, not placement" if placement_ok
                       else "placement assumed good — seed probes are off" if not placement_enforced()
                       else "this week's seed probe landed in SPAM → placement, not the copy" if dom_pl
                       else "no seed probe this week")
                rows.append({"gate": "reply_floor", "status": "WARN",
                             "detail": f"0 human responses to the last {floor_n} cold sends aged ≥7d — {why}; "
                                       f"volume keeps climbing and holds at 0/{hold_n}{unseen_note}"})
                alerts.append(f"0 human responses to the last {floor_n} cold sends — the COPY or TARGETING needs work "
                              f"({why}); the ramp keeps climbing and holds at 0/{hold_n}")
    else:
        rows.append({"gate": "reply_floor", "status": "ok", "detail": f"{len(recent_aged)}/{floor_n} aged sends read by a human — not judged yet{unseen_note}"})

    # SMTP-time failure rate over 7 days, every mode (n≥10, >10%) → hold
    w7 = window(7, all_modes=True)
    attempts, fails = len(w7), sum(1 for r in w7 if not r.get("sent"))
    thr = float(RAMP.get("gate_fail_rate", 0.10))
    min_smtp = int(RAMP.get("gate_smtp_min_attempts", 10))
    if attempts >= min_smtp and _rate(fails, attempts) > thr:
        actions.append("hold")
        rows.append({"gate": "smtp_failures", "status": "HOLD", "detail": f"{fails}/{attempts} failed in 7d (>{thr:.0%}) → holding"})
        alerts.append(f"SMTP failure rate {_rate(fails, attempts):.0%} over 7d — ramp held")
    else:
        rows.append({"gate": "smtp_failures", "status": "ok", "detail": f"{fails}/{attempts} failed in 7d"})

    return {"rows": rows, "alerts": alerts, "actions": actions, "fu_off": fu_off, "placement_ok": placement_ok}


def gates(cap: int, mb: dict, today: date | None = None, dom: dict | None = None) -> tuple[int, list[dict], list[str], bool]:
    """Apply every gate to one mailbox's smoothed cap. Returns (cap, mailbox gate
    rows, alerts, followups_suspended). Read-only; only ever lowers."""
    now = _utcnow()
    today = today or now.date()
    rows, alerts = [], []
    fu_off = False
    floor = int(RAMP.get("gate_floor", 2))
    best7 = max(daily_cold_counts(7, today, mb["id"]).values(), default=0)

    def hold(c):  # no growth beyond proven volume
        return min(c, max(floor, best7))

    def halve(c):  # never raises: a cap already under the floor stays there
        return min(c, max(floor, c // 2))

    # 0. active cool-down / provider hold (global; written at event time elsewhere)
    cd = cooldown_state()
    if cd:
        cap = min(cap, int(cd.get("cap", floor)))
        who = "PROVIDER HOLD — clear with ramp.py --clear-cooldown" if cd.get("human_clear") else f"until {cd['until'][:16]}Z"
        rows.append({"gate": "cooldown", "status": "ACTIVE", "detail": f"cap {cd.get('cap')} {who} — {cd.get('reason', '')}"})
        alerts.append(f"COOL-DOWN ACTIVE (cap {cd.get('cap')}): {cd.get('reason', '')}")
        if cd.get("human_clear"):
            fu_off = True
    else:
        rows.append({"gate": "cooldown", "status": "ok", "detail": "none active"})

    # 1. infrastructure failures in 24h for THIS mailbox (auth/TLS/connection) — hold, never "reputation"
    cutoff1 = (now - timedelta(days=1)).isoformat()
    infra = [r for r in sent_records(mb["id"]) if not r.get("sent") and r.get("ts", "") >= cutoff1
             and not REPUTATION_RE.search(str(r.get("error", "")))]
    if infra:
        cap = hold(cap)
        rows.append({"gate": "infra", "status": "HOLD",
                     "detail": f"{len(infra)} non-reputation SMTP failure(s) in 24h → no growth until a send succeeds"})
        alerts.append(f"[{mb['id']}] INFRA: {len(infra)} SMTP failure(s) in 24h — {str(infra[-1].get('error', ''))[:100]}")
    else:
        rows.append({"gate": "infra", "status": "ok", "detail": "no SMTP-time failures in 24h"})

    # 1b. the mail HOST answered a temporary 4xx to THIS mailbox ("454 4.7.0 Account is
    #     temporarily unavailable", hey@ 2026-10-26): a throttle or a lock on one
    #     account, not the domain — the mailbox rests relay_hold_hours at cap 0 while
    #     the others carry the budget. (The old rule cooled every mailbox 48h for it.)
    relay_h = int(RAMP.get("relay_hold_hours", 6))
    cutoff_r = (now - timedelta(hours=relay_h)).isoformat()
    relay = [r for r in sent_records(mb["id"]) if not r.get("sent") and r.get("ts", "") >= cutoff_r
             and RELAY_4XX_RE.search(str(r.get("error", "")))]
    if relay:
        cap = 0; fu_off = True
        host = (mb.get("smtp_host") or "").lower() or "the mail host"
        try:
            back = (datetime.fromisoformat(max(r.get("ts", "") for r in relay)) + timedelta(hours=relay_h)).strftime("%H:%M")
        except Exception:
            back = f"+{relay_h}h"
        rows.append({"gate": "relay", "status": "HOLD",
                     "detail": f"{host} answered a temporary 4xx {len(relay)} time(s) in {relay_h}h → this mailbox rests at 0 "
                               f"until {back}Z; the others carry the budget"})
        alerts.append(f"[{mb['id']}] {host} says temporarily unavailable ({str(relay[-1].get('error', ''))[:60]}) — "
                      f"resting {relay_h}h; if it repeats tomorrow, check that account at the host")
    else:
        rows.append({"gate": "relay", "status": "ok", "detail": f"no 4xx from the mail host in {relay_h}h"})

    # 2. seed placement for THIS mailbox, read chronologically across every seed
    #    inbox (weekly probes and warmup.py's daily notes alike): a SPAM verdict
    #    takes cold sends to ZERO — sending into spam only teaches Gmail more of
    #    the same and drags the domain the other mailboxes share — and they stay
    #    at zero until warmup.inbox_streak later probes land in the inbox. Never
    #    on a timer. An inbox verdict is only "fresh" for 7 days.
    fresh = [v for (mbid, _), v in placement_latest(7).items() if mbid == mb["id"]]
    streak_need = int((OUT.get("warmup") or {}).get("inbox_streak", 2))
    provs = provider_placement(mb["id"]) if placement_enforced() else {}
    blocked = sorted(p for p, v in provs.items() if v["blocked"])
    clean_provs = sorted(p for p, v in provs.items() if not v["blocked"])
    if not placement_enforced():
        # the owner's call 2026-10-04: no more test mail; a verdict nobody refreshes must not
        # hold anything. Old verdicts stay readable in the health row, nothing more.
        rows.append({"gate": "placement", "status": "ok",
                     "detail": "seed probes off (outreach.seed.enabled: false) — placement assumed good, no operator blocked"})
    elif provs and not clean_provs:
        # every operator we can see files us in spam — that is the domain, not a
        # provider, and sending more only teaches them the same thing
        cap = 0; fu_off = True
        worst = max(provs.items(), key=lambda kv: kv[1]["verdicts"])
        status = "SPAM" if worst[1]["result"] == "spam" else "WARMING"
        rows.append({"gate": "placement", "status": status,
                     "detail": f"in spam at every seeded operator ({', '.join(blocked)}) → cold sends 0, "
                               f"follow-ups off; warmup.py sends daily notes until {streak_need} in a row land in an inbox"})
        alerts.append(f"[{mb['id']}] IN SPAM AT {', '.join(blocked).upper()} — cold sends 0 while warmup.py works it; "
                      f"check mail-auth (SPF/DKIM/DMARC) if it persists")
    elif blocked:
        # mixed: keep sending where we land, and refuse the operators that file us
        # in spam (send_email checks this per recipient — their MX says who they are)
        rows.append({"gate": "placement", "status": "PARTIAL",
                     "detail": f"inbox at {', '.join(clean_provs)}; IN SPAM at {', '.join(blocked)} → "
                               f"cold sends to {', '.join(blocked)} recipients are refused until "
                               f"{streak_need} clean probes there. Budget unchanged."})
        alerts.append(f"[{mb['id']}] in spam at {', '.join(blocked)} (inbox at {', '.join(clean_provs)}) — "
                      f"those prospects are not being written to; warmup.py is working that operator")
    elif fresh and all(v.get("result") == "inbox" for v in fresh):
        rows.append({"gate": "placement", "status": "ok", "detail": f"seed(s) landed in the inbox ({len(fresh)} probe(s) this week)"})
    elif any(v.get("result") == "missing" for v in fresh):
        rows.append({"gate": "placement", "status": "WARN", "detail": "a seed went MISSING (not in inbox or spam) — check the seed inbox creds"})
    else:
        rows.append({"gate": "placement", "status": "ok", "detail": "no seed probe this week (agents/seed_probe.py)"})

    # 3. domain-wide signals, applied at this mailbox's proven level
    dom = dom or domain_gates(mb["domain"], today)
    for act in dom["actions"]:
        cap = {"halve": halve, "hold": hold, "floor": lambda c: min(c, floor)}[act](cap)
    fu_off = fu_off or dom["fu_off"]
    return cap, rows, alerts, fu_off


def effective_caps(today: date | None = None) -> dict:
    """Every mailbox's budget for today, plus domain clamps and totals."""
    today = today or _utcnow().date()
    static = int(OUT.get("daily_send_cap", 5))
    mbs = MBX.mailboxes()
    out = {"enabled": enabled(), "date": today.isoformat(), "mailboxes": [], "domains": {},
           "gate_rows": [], "alerts": [], "followups_suspended": False, "followups_suspended_mailboxes": []}
    if not enabled():
        for mb in mbs:
            out["mailboxes"].append({"id": mb["id"], "address": mb["address"], "domain": mb["domain"],
                                     "age_days": domain_age_days(today, mb), "tier_cap": static, "tier": "ramp disabled",
                                     "smoothed_cap": static, "smoothing_note": "n/a", "cap": static, "gate_rows": [],
                                     "alerts": [], "followups_suspended": False, "blocked_providers": []})
        out["cap"] = static * len(mbs)
        return out
    dom_cache = {}
    for mb in mbs:
        dom = dom_cache.get(mb["domain"])
        if dom is None:
            dom = dom_cache[mb["domain"]] = domain_gates(mb["domain"], today)
        age = domain_age_days(today, mb)
        tier, label = tier_cap(age)
        smooth, note = smoothed_cap(tier, today, mb["id"])
        gated, rows, alerts, fu_off = gates(smooth, mb, today, dom)
        ceiling = int(RAMP.get("max_daily_cap", tier))
        gated = max(0, min(gated, smooth, ceiling))   # gates only ever lower; nothing exceeds the ceiling
        if not mb.get("cold", True):
            # rested by config (mailboxes[].cold: false — designs@, 0 replies in 107 sends, 2026-11-05; owner@ and
            # mailbox3@ 2026-11-08): no cold sends and NO nudges from it — a nudge goes from the thread's own mailbox, so
            # a ripe thread it owns is not a candidate and ages out at follow_up.max_age_days unless the mailbox comes
            # back in time. Replies on the threads it opened still go out from it. Said plainly here because the old
            # row read "nudges from it wait", and they do not (2026-11-08 review)
            gated = 0
            rows.append({"gate": "paused", "status": "INFO", "detail": "cold sends paused by config (mailboxes[].cold: false) — "
                                                                      "its threads are still answered from it; a ripe thread it "
                                                                      "owns gets NO nudge and ages out at max_age_days unless "
                                                                      "cold: true comes back"})
        out["mailboxes"].append({"id": mb["id"], "address": mb["address"], "domain": mb["domain"],
                                 "age_days": age, "anchor": anchor_date(mb).isoformat(),
                                 "tier_cap": tier, "tier": label, "smoothed_cap": smooth, "smoothing_note": note,
                                 "cap": gated, "gate_rows": rows, "alerts": alerts,
                                 "followups_suspended": fu_off or dom["fu_off"], "ceiling": ceiling,
                                 "blocked_providers": blocked_providers(mb["id"])})
    # domain clamp: the mailboxes on one domain share one reputation
    for domain, dom in dom_cache.items():
        members = [m for m in out["mailboxes"] if m["domain"] == domain]
        total = sum(m["cap"] for m in members)
        dcap = MBX.domain_cap(domain)
        if total > dcap and total > 0:
            shares = [(m, m["cap"] * dcap / total) for m in members]
            for m, sh in shares:
                m["cap"] = int(math.floor(sh))
            left = dcap - sum(m["cap"] for m in members)   # hand the rounding remainder out, biggest fraction first
            for m, sh in sorted(shares, key=lambda t: -(t[1] - math.floor(t[1]))):
                if left <= 0:
                    break
                m["cap"] += 1; left -= 1
            dom["rows"].append({"gate": "domain_cap", "status": "CLAMP", "detail": f"mailbox caps summed to {total} > domain_daily_cap {dcap} → scaled down"})
        else:
            dom["rows"].append({"gate": "domain_cap", "status": "ok", "detail": f"{total}/{dcap} across {len(members)} mailbox(es)"})
        out["domains"][domain] = {"cap": min(total, dcap), "domain_cap": dcap, "mailboxes": [m["id"] for m in members],
                                  "gate_rows": dom["rows"], "alerts": dom["alerts"], "placement_ok": dom["placement_ok"]}
        out["gate_rows"].extend(dom["rows"])
        out["alerts"].extend(dom["alerts"])
    for m in out["mailboxes"]:
        out["alerts"].extend(m["alerts"])
    # follow-ups are a per-mailbox matter: a nudge goes from the mailbox that
    # opened the thread, so a young mailbox still earning the inbox (placement
    # SPAM/WARMING) silences only its own threads — never an established one's.
    # Domain-wide gates (opt-outs, complaints, provider hold) already sit on
    # every mailbox of that domain. The top-level flag means NO mailbox may
    # nudge today; the list says which ones may not.
    susp = [m["id"] for m in out["mailboxes"] if m["followups_suspended"]]
    out["followups_suspended_mailboxes"] = susp
    out["followups_suspended"] = bool(out["mailboxes"]) and len(susp) == len(out["mailboxes"])
    out["cap"] = sum(m["cap"] for m in out["mailboxes"])
    return out


def effective_cap(today: date | None = None, mb: dict | None = None) -> dict:
    """One mailbox's budget (send_email.py) — computed with the domain clamp applied."""
    mb = mb or MBX.primary()
    ec = effective_caps(today)
    for m in ec["mailboxes"]:
        if m["id"] == mb["id"]:
            m = dict(m)
            m["gate_rows"] = m["gate_rows"] + [g for g in ec["gate_rows"]]
            m["enabled"] = ec["enabled"]
            return m
    raise KeyError(f"mailbox {mb['id']} not in config")


def runs_remaining_today() -> int:
    hours = [int(h) for h in (RAMP.get("run_hours_utc") or [16, 20])]
    h = _utcnow().hour
    return max(1, len([x for x in hours if x >= h]))


def mailbox_remaining(ec: dict, today: date | None = None) -> list[dict]:
    dead = _rejected_addresses()     # an address the MX host rejects sends nothing cold: the DECISION line must not budget it
    """[{id, cap, used, remaining}] per mailbox, most remaining first (config order on ties)."""
    rows = []
    for i, m in enumerate(ec["mailboxes"]):
        used, _, _ = used_today(today, m["id"])
        rows.append({"id": m["id"], "address": m["address"], "cap": m["cap"], "used": used,
                     "remaining": 0 if m["address"].lower() in dead else max(0, m["cap"] - used), "order": i})
    rows.sort(key=lambda r: (-r["remaining"], r["used"], r["order"]))
    return rows


def sendable_remaining(ec: dict, today: date | None = None) -> int:
    """Cold-like sends that can ACTUALLY still go out today = the sum of each
    mailbox's own (cap - used). Not total cap - total used: send_email meters
    per mailbox, so a mailbox gated to 0 after it had already sent would
    otherwise charge those sends to a healthy mailbox's budget and silently
    stop it short (webdesign@ gated mid-day, hey@ dropped 2 slots to 1,
    2026-09-14)."""
    return sum(r["remaining"] for r in mailbox_remaining(ec, today))


def _rejected_addresses() -> set:
    """Our addresses whose FRESH cached verdict at the domain's MX is REJECTED
    (verify_mailbox.own_deliverable). Older than its TTL the verdict is left
    for a real send to re-probe, so a fix at the MX host is seen without a
    human running --own."""
    try:
        from verify_mailbox import own_cache, OWN_TTL
        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc)
        out = set()
        for a, v in own_cache().items():
            if v.get("verdict") != "REJECTED":
                continue
            try:
                age = (now - _dt.fromisoformat(v.get("ts", ""))).total_seconds()
            except Exception:
                age = OWN_TTL + 1
            if age <= OWN_TTL:
                out.add(a.lower())
        return out
    except Exception:
        return set()


def choose_mailbox(today: date | None = None, avoid: set | None = None) -> dict | None:
    """The mailbox a new COLD send should go from: most budget left today, among
    the mailboxes that can actually log in (a password in env). Where no
    mailbox has a password at all (dry runs / tests) the budget order alone decides.
    `avoid` = mailbox ids a rail has stopped for the moment (send_email passes
    the ones at their hourly rail): skipped while another can send, and the
    last resort otherwise, so the refusal names the rail."""
    ec = effective_caps(today)
    ranked = [r for r in mailbox_remaining(ec, today) if r["remaining"] > 0]
    with_pw = [r for r in ranked if MBX.password(MBX.by_id(r["id"]))]
    pool = with_pw or (ranked if not any(MBX.password(m) for m in MBX.mailboxes()) else [])
    free = [r for r in pool if r["id"] not in (avoid or set())]
    for r in (free or pool):
        return MBX.by_id(r["id"])
    return None


# ── follow-ups ───────────────────────────────────────────────────────────────
def followup_eligibility(addr: str, today: date | None = None, *, recs: list | None = None,
                         replied: set | None = None, opted: set | None = None, bounced: set | None = None,
                         held: set | None = None, no_nudge: set | None = None,
                         cold_by_mb: dict | None = None) -> tuple[bool, list[str], dict | None]:
    """Is a gentle follow-up to `addr` allowed right now? (ok, reasons, original cold record). One nudge per
    thread unless follow_up.max_followups says two (the second waits follow_up.second_delay_days after the
    first). The keyword sets let _followup_candidates read each ledger ONCE for every thread: without them a
    call re-reads six files, and the scan over the ledger was quadratic — 7.8 s at 1,100 sends, past the
    health check's timeout by ~4,000 (2026-11-08 review). A single call (send_email.py) reads from disk."""
    addr = (addr or "").lower()
    reasons: list[str] = []
    if not FU.get("enabled", False):
        reasons.append("follow_up.enabled is false in config")
    recs = sent_records() if recs is None else recs
    colds = [r for r in recs if r.get("sent") and r.get("mode") in (None, "cold")
             and (r.get("to") or "").lower() == addr]
    if not colds:
        reasons.append(f"no successful cold send to {addr} on record — nothing to follow up")
        return False, reasons, None
    orig = colds[-1]
    if addr in (no_nudge_addresses() if no_nudge is None else no_nudge):
        reasons.append("marked no-nudge (ramp.py --no-nudge): the mission decided this thread gets no follow-up")
        return False, reasons, orig
    mb = MBX.record_mailbox(orig)
    # The waiting period is the DOMAIN's, not the mailbox's: enable_after_day
    # exists so nobody chases before the domain has four weeks of clean history
    # and enough cold sends to have learned from, and both belong to the domain
    # the mailboxes share. Measured per mailbox it made every thread opened by a
    # day-old sales@ or webdesign@ one-touch for a month — including the best
    # prospect in the pipeline (2026-09-15). A young mailbox that lands in spam
    # still cannot nudge: that gate is per mailbox (gates() → followups_suspended).
    kin = [m for m in MBX.mailboxes() if m.get("domain") == mb.get("domain")] or [mb]
    oldest = max(kin, key=lambda m: domain_age_days(today, m))
    age = domain_age_days(today, oldest)
    # the domain is older than any of its current mailboxes when the mail host
    # changed (every account restarted at day 0 on 2026-09-18): ramp.anchor_date
    # is the domain's first real send and stays the floor for its age
    dom_anchor = str(RAMP.get("anchor_date") or "").strip()
    if dom_anchor:
        try:
            age = max(age, ((today or _utcnow().date()) - date.fromisoformat(dom_anchor)).days)
        except ValueError:
            pass
    min_age = int(FU.get("enable_after_day", 28))
    if age < min_age:
        reasons.append(f"domain {mb.get('domain', '?')} age {age}d (oldest mailbox {oldest['id']}) < follow_up.enable_after_day {min_age}")
    kin_ids = {m["id"] for m in kin}
    if cold_by_mb is None:
        n_cold = sum(1 for r in recs if r.get("sent") and r.get("mode") in (None, "cold") and _mb_id(r) in kin_ids)
    else:
        n_cold = sum(int(cold_by_mb.get(k, 0)) for k in kin_ids)
    min_cold = int(FU.get("min_cold_sends", 20))
    if n_cold < min_cold:
        reasons.append(f"only {n_cold} cold sends on record from {mb.get('domain', '?')} (< follow_up.min_cold_sends {min_cold})")
    now = _utcnow()
    try:
        sent_at = datetime.fromisoformat(orig["ts"])
    except Exception:
        sent_at = now
    hours_since = (now - sent_at).total_seconds() / 3600
    delay = int(FU.get("delay_days", 4))
    max_age = int(FU.get("max_age_days", 14))
    if hours_since < delay * 24:
        reasons.append(f"cold email was {hours_since/24:.1f}d ago; follow_up.delay_days is {delay}")
    if hours_since > max_age * 24:
        reasons.append(f"cold email was {hours_since/24:.0f}d ago (> max_age_days {max_age}) — too stale to chase")
    fus = [r for r in recs if r.get("sent") and r.get("mode") == "followup" and (r.get("to") or "").lower() == addr]
    max_fu = max(1, int(FU.get("max_followups", 1) or 1))
    if len(fus) >= max_fu:
        reasons.append(f"{addr} already received its {'one follow-up' if max_fu == 1 else f'{max_fu} follow-ups'} (max_followups={max_fu})")
    elif fus:
        # a second nudge is a new angle a few days after the first, never the next morning
        gap = int(FU.get("second_delay_days", 6))
        try:
            since_fu = (now - datetime.fromisoformat(fus[-1]["ts"])).total_seconds() / 3600
        except Exception:
            since_fu = 0.0
        if since_fu < gap * 24:
            reasons.append(f"the first follow-up was {since_fu/24:.1f}d ago; follow_up.second_delay_days is {gap}")
    if addr in (replied_addresses() if replied is None else replied):
        reasons.append(f"{addr} replied — answer the thread with --reply, never a follow-up")
    if addr in (opted_out_addresses() if opted is None else opted):
        reasons.append(f"{addr} opted out — permanent hard refusal")
    if addr in (bounced_addresses() if bounced is None else bounced):
        reasons.append(f"{addr} hard-bounced — do not re-send")
    if addr in (held_addresses() if held is None else held):
        reasons.append(f"{addr} is HELD (ambiguous opt-out awaiting the owner)")
    if not orig.get("message_id"):
        reasons.append("original cold send has no Message-ID on record — cannot thread a follow-up")
    return (not reasons), reasons, orig


def followup_candidates(today: date | None = None) -> list[dict]:
    """The threads a nudge may go to now: eligible, and on mail the targeting rail
    lets a follow-up reach."""
    return _followup_candidates(today)[0]


def _followup_candidates(today: date | None = None) -> tuple[list[dict], int]:
    """(candidates, how many eligible threads the targeting rail holds back). A
    thread on an operator the MX cache KNOWS to be outside
    outreach.targeting.operators is not a candidate: send_email.py would refuse
    the nudge, and budget the ramp reserves for follow-ups must be budget that
    can leave (2026-10-29: 13 of 16 "candidates" were on non-Google mail, and
    16 of the day's 60 sat reserved for nudges that could not go). A thread whose
    operator is not cached yet stays a candidate — the real send looks it up on
    public DNS and refuses only if DNS cannot name it; no lookups happen here
    (status() runs in every preflight)."""
    out, held = [], 0
    # every ledger once, for every thread (the per-address re-read was quadratic — see followup_eligibility)
    recs = sent_records()
    skip = no_nudge_addresses()
    replied, opted, bounced, heldset = replied_addresses(), opted_out_addresses(), bounced_addresses(), held_addresses()
    cold_recs = [r for r in recs if r.get("sent") and r.get("mode") in (None, "cold")]
    cold_by_mb = Counter(_mb_id(r) for r in cold_recs)
    fu_sent = Counter((r.get("to") or "").lower() for r in recs if r.get("sent") and r.get("mode") == "followup")
    latest: dict[str, dict] = {}
    for r in cold_recs:
        a = (r.get("to") or "").lower()
        if a:
            latest[a] = r                      # the newest cold send decides, as followup_eligibility's colds[-1] does
    now = _utcnow()
    delay_h, max_age_h = int(FU.get("delay_days", 4)) * 24, int(FU.get("max_age_days", 14)) * 24
    for a, newest in latest.items():
        if a in skip:
            continue
        try:
            hours = (now - datetime.fromisoformat(newest["ts"])).total_seconds() / 3600
        except Exception:
            continue
        if hours < delay_h or hours > max_age_h:   # the window test eligibility makes, made first: it is most of the ledger
            continue
        ok, _, orig = followup_eligibility(a, today, recs=recs, replied=replied, opted=opted, bounced=bounced,
                                           held=heldset, no_nudge=skip, cold_by_mb=cold_by_mb)
        if not (ok and orig):
            continue
        if targeting_verdict(a, resolve=False)[0] == "skip":
            held += 1
            continue
        sent_at = datetime.fromisoformat(orig["ts"])
        out.append({"to": a, "cold_sent": orig["ts"][:10], "days_ago": (_utcnow() - sent_at).days,
                    "subject": orig.get("subject", ""), "message_id": orig.get("message_id", ""),
                    "mailbox": _mb_id(orig), "nudges_sent": int(fu_sent.get(a, 0))})
    # first nudges before second ones (the first follow-up carries 2× the replies of the second in every
    # dataset, and a thread that never got its first nudge ages out at max_age_days), oldest thread first within each
    out.sort(key=lambda c: (c["nudges_sent"], -c["days_ago"]))
    return out, held


def followup_allowance(cap: int, today: date | None = None, suspended: bool = False,
                       remaining: int | None = None) -> int:
    """How many follow-ups may still go today across ALL mailboxes: share of the
    TOTAL cap, minus those already sent, never more than the budget actually
    left. `cap` must be the total (effective_caps()["cap"]); `remaining` is
    sendable_remaining() — without it the budget-left term falls back to
    total cap - total used. See followup_allowance_now."""
    if not FU.get("enabled", False) or suspended:
        return 0
    share = float(FU.get("share_of_cap", 0.4))
    used, used_fu, _ = used_today(today)
    left = (cap - used) if remaining is None else remaining
    return max(0, min(math.floor(cap * share) - used_fu, left))


def followup_allowance_now(today: date | None = None) -> int:
    """Follow-ups still allowed today, computed from every mailbox's budget."""
    ec = effective_caps(today)
    return followup_allowance(ec["cap"], today, ec.get("followups_suspended", False),
                              sendable_remaining(ec, today))


# ── report ───────────────────────────────────────────────────────────────────
def status(today: date | None = None) -> dict:
    today = today or _utcnow().date()
    ec = effective_caps(today)
    used, used_fu, used_demo = used_today(today)
    per_mb = mailbox_remaining(ec, today)
    remaining = sum(r["remaining"] for r in per_mb)   # per mailbox: a gated one never eats a healthy one's budget
    # sends already made by a mailbox whose cap has since been lowered under them.
    # cap - used + over_cap == remaining, which is why "cap 5 · used 5" can still
    # have a slot left: one of those sends is not charged to anyone's budget.
    over_cap = sum(max(0, r["used"] - r["cap"]) for r in per_mb)
    fu_susp = list(ec.get("followups_suspended_mailboxes", []))
    # a mailbox rested by config (mailboxes[].cold: false) sends no nudges either, so its ripe threads are not
    # candidates, reserve nothing, and age out at max_age_days unless it comes back — counted and printed APART
    # from the gate-suspended ones, whose threads really do wait (2026-11-08 review: ~200 owner@/mailbox3@
    # threads read as "waiting there" under hey@'s gate while they lapsed)
    paused = {m["id"] for m in ec.get("mailboxes", []) if any(r.get("gate") == "paused" for r in (m.get("gate_rows") or []))}
    fu_all, fu_held_tgt = _followup_candidates(today)
    # a nudge is charged to the thread's OWN mailbox (send_email.py resolve_mailbox), so a candidate whose owner has
    # no budget left today would be refused at send time — it reserves nothing, and an owner with one slot left
    # reserves one, not every ripe thread it owns (2026-11-06: a slot a day lost per such thread). Keyed on
    # cap - used, not `remaining`: a mailbox the MX host REJECTS shows remaining 0, yet its nudges are rerouted
    # through a substitute and charged there, so those threads stay candidates.
    dead = _rejected_addresses()
    rerouted = {r["id"] for r in per_mb if (r.get("address") or "").lower() in dead}
    room = {r["id"]: max(0, r["cap"] - r["used"]) for r in per_mb}
    fu_open = [c for c in fu_all if c.get("mailbox") not in fu_susp and c.get("mailbox") not in paused]
    fu_rested = [c for c in fu_all if c.get("mailbox") in paused]                                      # no nudge, ever, from a rested mailbox
    fu_gated = [c for c in fu_all if c.get("mailbox") in fu_susp and c.get("mailbox") not in paused]   # a gated mailbox's threads wait
    fu_cands, fu_held_budget = [], 0
    for c in fu_open:                             # oldest thread first
        mb = c.get("mailbox")
        if mb in room and mb not in rerouted:
            if room[mb] <= 0:
                fu_held_budget += 1
                continue
            room[mb] -= 1
        fu_cands.append(c)
    fu_allow = min(followup_allowance(ec["cap"], today, ec.get("followups_suspended", False), remaining), len(fu_cands))
    runs = runs_remaining_today()
    # the day's M nudges are spread over the runs left the way K is (2026-11-08 review: with one cold mailbox the
    # first run's 12 nudges + 3 demos could not leave under the 6-an-hour rail inside a 110-minute slot, and the
    # agent was told a refusal is final); the last run takes whatever is left. send_email.py enforces the DAY's
    # allowance — this is the run's share of it, printed as followups_this_run
    fu_this_run = 0 if fu_allow <= 0 else (fu_allow if runs <= 1 else max(1, math.ceil(fu_allow / runs)))
    # what the hourly rail physically lets leave in a two-hour slot: max_per_hour per cold-active mailbox, twice
    active = sorted(r["id"] for r in per_mb if r["id"] not in paused and int(r.get("cap", 0)) > 0)
    per_hour = int(OUT.get("max_per_hour", 6) or 0)
    run_physics = per_hour * max(1, len(active)) * 2 if per_hour > 0 else 0
    # follow-ups are reserved first — except in the day's LAST run, where a reservation nobody can use is a
    # cold send lost for the day (2026-11-06 closed at 39 of 60 with 25 demos ready: 21 slots sat reserved
    # for nudges with no reachable candidate). The last run may spend every remaining slot on the queue;
    # nudges still go first (MISSION step 1b) and send_email.py enforces the cap either way.
    cold_remaining = max(0, remaining - fu_allow) if runs > 1 else remaining
    per_run = int(RAMP.get("max_demos_per_run", 3))
    share = float(TIERS.get("demo_share", 0.5))
    # every cold email carries a demo when audit_first is false (the owner, 2026-10-28): the run's
    # cold sends ARE its demos, and a slot no demo can fill waits for the next run — never an audit
    audit_first = bool(TIERS.get("audit_first", True))
    demo_cap = int(math.floor(ec["cap"] * (share if audit_first else 1.0)))
    demo_remaining = max(0, min(demo_cap - used_demo, cold_remaining))
    allot = 0 if cold_remaining <= 0 else max(1, math.ceil(cold_remaining / runs))
    demos = 0 if demo_remaining <= 0 else max(1, min(per_run, math.ceil(demo_remaining / runs), allot))
    audits = max(0, allot - demos) if audit_first else 0
    return {
        "ts": now_iso(),
        **ec,
        "used_today": used, "followups_today": used_fu, "demo_sends_today": used_demo,
        "remaining": remaining, "cold_remaining": cold_remaining, "over_cap": over_cap,
        "runs_remaining_today": runs,
        # the last run spends every remaining slot on cold (above) while the nudges still go first: K and M
        # share the remainder there, and the DECISION line must not read as K on top of M
        "last_run_shared": bool(runs == 1 and fu_allow > 0 and remaining > 0),
        "demos_target_this_run": demos, "audits_target_this_run": audits,
        "followups_this_run": fu_this_run if FU.get("enabled", False) else 0,
        "active_cold_mailboxes": active, "run_send_physics": run_physics,
        "per_mailbox": per_mb,
        "follow_up": {"enabled": bool(FU.get("enabled", False)),
                      "suspended": bool(ec.get("followups_suspended", False)),
                      "suspended_mailboxes": fu_susp,
                      "held_by_mailbox_gate": len(fu_gated),
                      "held_by_rested_mailbox": len(fu_rested),
                      "rested_mailboxes": sorted({c.get("mailbox") for c in fu_rested}),
                      "held_by_budget": fu_held_budget,
                      "held_by_targeting": fu_held_tgt,
                      "enable_after_day": int(FU.get("enable_after_day", 28)),
                      "delay_days": int(FU.get("delay_days", 4)),
                      "allowed_now": fu_allow,
                      "this_run": fu_this_run,
                      "candidates": fu_cands[:max(fu_allow, 0) or 0] if fu_allow else [],
                      "waiting": len(fu_open)},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--clear-cooldown", action="store_true", help="human action: lift the active cool-down / provider hold")
    ap.add_argument("--false-alarm", action="store_true",
                    help="with --clear-cooldown: the trip was a misread (an account notification, not an abuse notice) — "
                         "forget it, so the volume proven before it counts again instead of restarting from the floor")
    ap.add_argument("--providers", action="store_true", help="who runs our prospects' mail, and how each bucket has answered")
    ap.add_argument("--resolve", action="store_true", help="with --providers: look up the MX for any domain not cached yet")
    ap.add_argument("--since", metavar="ISO", help="with --providers: only prospects written to at or after this UTC "
                    "time (e.g. 2026-10-28T19:30, the Google-only switch), and whether every one sat inside the targeting list")
    ap.add_argument("--operator", nargs="+", metavar="ADDR",
                    help="who runs these addresses' mail (MX, looked up on public DNS when not cached) and whether the "
                         "targeting rail lets a cold send go — check before researching a hook")
    ap.add_argument("--no-nudge", metavar="ADDR", help="this cold thread gets no follow-up (they fixed it, no page to build, wrong business): "
                                                       "no slot reserved, the nudge refused; --why one line")
    ap.add_argument("--why", default="", help="with --no-nudge: one line on why")
    a = ap.parse_args()
    if a.no_nudge:
        rec = mark_no_nudge(a.no_nudge, a.why)
        print(f"no-nudge: {rec['address']} — {rec['why'] or 'no reason given'} (the ramp reserves no follow-up slot for it; "
              f"send_email.py refuses the nudge)")
        return 0
    if a.operator:
        rc = 0
        for addr in a.operator:
            st, op, why = targeting_verdict(addr.strip().lower(), resolve=True, strict=True)
            print(f"{addr.strip().lower():<40} {op:<34} {'ALLOWED' if st == 'ok' else 'SKIP':<8} {why if st != 'ok' or op.startswith('unresolved') else ''}".rstrip())
            rc = rc or (1 if st == "skip" else 0)
        return rc
    if a.providers:
        return providers_report(as_json=a.json, resolve=a.resolve, since=a.since or "")
    if a.clear_cooldown:
        print("cool-down cleared" if clear_cooldown() else "no cool-down was active")
        if a.false_alarm:
            d = forget_last_trip()
            print(f"false alarm forgotten: {d.get('at', '')[:16]} {d.get('reason', '')[:100]} — proven volume counts again"
                  if d else "no trip on record to forget")
        return 0
    s = status()
    if a.json:
        print(json.dumps(s, indent=2))
        return 0
    print(f"RAMP {'ON' if s['enabled'] else 'OFF'} · {s['date']} · {len(s['mailboxes'])} mailbox(es) · "
          f"EFFECTIVE COLD CAP TODAY: {s['cap']} · used {s['used_today']} (follow-ups {s['followups_today']}, demo-tier {s['demo_sends_today']}) · "
          f"remaining {s['remaining']} · runs left today {s['runs_remaining_today']}"
          + (f" · {s['over_cap']} of those send(s) came from a mailbox gated since" if s["over_cap"] else ""))
    for m in s["mailboxes"]:
        pm = next((p for p in s["per_mailbox"] if p["id"] == m["id"]), {})
        print(f"  MAILBOX {m['id']:<10} {m['address']}  day {m['age_days']} · tier {m['tier_cap']} [{m['tier']}] → smoothed {m['smoothed_cap']} "
              f"({m['smoothing_note']}) → cap {m['cap']} · used {pm.get('used', 0)} · remaining {pm.get('remaining', 0)}")
        for g in m["gate_rows"]:
            if g["status"] != "ok":
                print(f"    gate {g['gate']:<14} {g['status']:<9} {g['detail']}")
    for domain, d in s["domains"].items():
        print(f"  DOMAIN {domain}: {d['cap']}/{d['domain_cap']} across {', '.join(d['mailboxes'])}")
    for g in s["gate_rows"]:
        print(f"  gate {g['gate']:<14} {g['status']:<9} {g['detail']}")
    fu = s["follow_up"]
    if fu["enabled"]:
        part = (f" · suspended from {', '.join(fu['suspended_mailboxes'])} ({fu['held_by_mailbox_gate']} thread(s) waiting there)"
                if fu["suspended_mailboxes"] and not fu["suspended"] else "")
        tgt = (f" · {fu['held_by_targeting']} held by targeting (non-{'/'.join(targeting_operators())} mail — "
               f"a nudge there would be refused)" if fu.get("held_by_targeting") else "")
        bud = (f" · {fu['held_by_budget']} more than their own mailbox can send today (a nudge is charged to the mailbox "
               f"that opened the thread — no slot reserved for those)" if fu.get("held_by_budget") else "")
        rest = (f" · {fu['held_by_rested_mailbox']} ripe thread(s) owned by a RESTED mailbox ({', '.join(fu['rested_mailboxes'])}, "
                f"mailboxes[].cold: false) get no nudge and age out at max_age_days {int(FU.get('max_age_days', 14))} unless "
                f"it comes back" if fu.get("held_by_rested_mailbox") else "")
        run_part = (f" · {fu['this_run']} this run" if fu["allowed_now"] and not fu["suspended"] else "")
        print(f"  follow-ups: {'SUSPENDED by a gate' if fu['suspended'] else str(fu['allowed_now']) + ' allowed today'}{run_part} · "
              f"{fu['waiting']} eligible (delay {fu['delay_days']}d, on from day {fu['enable_after_day']}){part}{tgt}{bud}{rest}")
        max_fu = max(1, int(FU.get("max_followups", 1) or 1))
        for c in fu["candidates"][:fu["this_run"]]:
            print(f"    - {c['to']}  cold sent {c['cold_sent']} ({c['days_ago']}d ago) from {c['mailbox']}  "
                  f"nudge {int(c.get('nudges_sent', 0)) + 1} of {max_fu}  \"{c['subject']}\"")
        later = len(fu["candidates"]) - fu["this_run"]
        if later > 0:
            print(f"    … {later} more of today's {fu['allowed_now']} are for the later run(s) — the day's M is spread over the "
                  f"runs left like K (followups_this_run on the DECISION line; --json lists them all)")
    else:
        print("  follow-ups: disabled")
    for al in s["alerts"]:
        print(f"  ⚠️  {al}")
    for p in s["per_mailbox"]:
        print(f"MAILBOX id={p['id']} remaining={p['remaining']} cap={p['cap']} used={p['used']}")
    if s.get("last_run_shared"):
        print(f"  NOTE last run of the day: the {fu['allowed_now']} nudge(s) and the cold sends SHARE the {s['remaining']} slot(s) "
              f"left — nudges first, then the queue up to {s['remaining']} minus the nudges sent. demos_this_run is not on top "
              f"of followups_allowed here; send_email.py enforces the cap either way")
    # in the day's last run the nudges and K SHARE the remainder (last_run_shared), so the plan is never more
    # than the slots left — the physics check compares what the cap can actually release this run
    planned = min(s["followups_this_run"] + s["demos_target_this_run"] + s["audits_target_this_run"], s["remaining"])
    if s.get("run_send_physics") and planned > s["run_send_physics"]:
        print(f"  NOTE {planned} sends planned this run from {len(s['active_cold_mailboxes'])} cold mailbox(es) "
              f"({', '.join(s['active_cold_mailboxes']) or 'none'}): the hourly rail (max_per_hour {int(OUT.get('max_per_hour', 6) or 0)} "
              f"per mailbox) lets about {s['run_send_physics']} leave in a two-hour slot. The sender's 'hourly rail' refusal "
              f"is a WAIT — it names the minutes until the oldest send ages out — never a skip; what does not leave this "
              f"run is offered again in the next")
    print(f"DECISION cold_remaining={s['cold_remaining']} followups_allowed={fu['allowed_now'] if fu['enabled'] else 0} "
          f"demos_this_run={s['demos_target_this_run']} audits_this_run={s['audits_target_this_run']} "
          f"cap={s['cap']} used={s['used_today']}"
          + (f" over_cap={s['over_cap']}" if s["over_cap"] else "")
          + f" followups_this_run={s['followups_this_run']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
