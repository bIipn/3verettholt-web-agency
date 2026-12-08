#!/usr/bin/env python3
"""Who is a client right now — computed from state, never from memory, so the
Telegram report can say "4 clients pending" (the owner, 2026-10-30: "how many
clients do we have pending now … let me know that in telegram").

A PENDING client is a human who wrote back (a genuine reply, not STOP), whose
thread is not closed and who has not paid; a thread with no word either way
for STALE_DAYS drops off. Paid clients and clients with a payment link out
are the money's business (check_payments.py) and are listed from there.

  python3 agents/deals.py                         # the pending list: names and where each stands
  python3 agents/deals.py --addresses             # …with the address beside each (run logs only — never Telegram)
  python3 agents/deals.py --close <addr> --why "declined 2026-10-30"   # a decline, a wrong business, a dead end
  python3 agents/deals.py --reopen <addr>         # a mistake — or just let their next reply reopen it
  python3 agents/deals.py --revisit <addr> --on 2026-11-26 --why "designer launch, her date"   # "we have a designer"
  python3 agents/deals.py --hold <addr> --on 2026-11-29 --why "hold till he sends his page list"  # "wait for me" — no check-in till then

Closing is the reply mission's one manual mark (REPLY_MISSION step g): an
explicit "no thank you", "wrong business", or a thread that is plainly over.
A new reply after a close reopens the deal by itself. Names come from the
client folder that holds the address (03 - CLIENTS/<slug>/), never from the
address — an address is never printed unless --addresses asks.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib.state import STATE_DIR, now_iso  # noqa: E402

DEALS_LOG = STATE_DIR / "deals.jsonl"
CLIENTS_DIR = Path(os.getenv("CLAWBOT_CLIENTS_DIR") or (HERE.parent / "03 - CLIENTS"))
STALE_DAYS = 45
CHECK_IN_DAYS = 4        # we answered, they went quiet this long → one short check-in is due (playbook §2b)
MAX_CHECK_INS = 2        # never more than two per deal; after that the thread is theirs
MAX_REVISITS = 4         # "we have a designer": come back on the date they gave, up to four times (playbook §2c)
ADDR_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# the folder files a prospect's address lands in; the slug IS the business name
NAME_FILES = ("outreach.md", "thread.md", "pipeline.md", "notes.md")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(s: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _records(path: Path) -> list[dict]:
    try:
        out = []
        for line in path.read_text().splitlines():
            try:
                r = json.loads(line)
                if isinstance(r, dict):
                    out.append(r)
            except Exception:
                continue
        return out
    except Exception:
        return []


# ── the close/reopen marks ────────────────────────────────────────────────────
def marks() -> dict[str, dict]:
    """Latest mark per address: {"action": closed|reopened, "ts", "why"}."""
    out: dict[str, dict] = {}
    for r in _records(DEALS_LOG):
        a = (r.get("address") or "").lower()
        if a:
            out[a] = r
    return out


def revisits() -> dict[str, dict]:
    """Latest dated mark per address: a revisit ("we have a designer" — come back on this date) or a hold
    ("wait for me" — no check-in until this date; the day it ends the normal check-in is due again)."""
    out: dict[str, dict] = {}
    for r in _records(DEALS_LOG):
        a = (r.get("address") or "").lower()
        if a and r.get("action") in ("revisit", "hold"):
            out[a] = r
    return out


def revisit_count(addrs) -> int:
    return sum(1 for r in _records(DEALS_LOG) if r.get("action") == "revisit" and (r.get("address") or "").lower() in addrs)


def mark(addr: str, action: str, why: str = "", on: str = "") -> dict:
    addr = (addr or "").strip().lower()
    if not ADDR_RE.fullmatch(addr):
        raise SystemExit(f"not an email address: {addr!r}")
    rec = {"ts": now_iso(), "address": addr, "action": action, "why": " ".join((why or "").split())[:160]}
    if action in ("revisit", "hold"):
        try:
            rec["on"] = date.fromisoformat((on or "").strip()).isoformat()
        except ValueError:
            raise SystemExit(f"--on needs a date like 2026-11-26, got {on!r}")
    DEALS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with DEALS_LOG.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


# ── names ─────────────────────────────────────────────────────────────────────
def name_index() -> dict[str, str]:
    """{address: slug} from every client folder that mentions the address."""
    idx: dict[str, str] = {}
    try:
        folders = sorted(d for d in CLIENTS_DIR.iterdir() if d.is_dir())
    except Exception:
        return idx
    for d in folders:
        for fn in NAME_FILES:
            f = d / fn
            if not f.is_file():
                continue
            try:
                text = f.read_text(errors="replace")
            except Exception:
                continue
            for a in ADDR_RE.findall(text):
                a = a.lower()
                if not a.endswith("@youragency.com") and a not in idx:
                    idx[a] = d.name
    return idx


def display_name(slug: str) -> str:
    """'the-barn-at-siamjubp-ounc' → 'The Barn at Siamjubp Ounc'; 'jb-flower-farm-llc' → 'JB Flower Farm LLC'."""
    small = {"and", "of", "the", "at", "by", "for", "on", "in", "a", "an", "to"}
    caps = {"llc", "inc", "dds", "dvm", "cpa", "bbq", "usa", "rv", "hvac"}
    words2 = {"co", "st", "mt", "ft", "el", "la", "le", "de", "du", "da", "di", "mc", "og", "oz", "no", "we", "my", "up", "go"}
    out = []
    for i, w in enumerate(x for x in re.split(r"[-_]+", slug) if x):
        lw = w.lower()
        if i and lw in small:
            out.append(lw)
        elif lw in caps or (len(w) == 2 and w.isalpha() and lw not in small and lw not in words2):
            out.append(w.upper())
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


DOMAIN_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]+)*\.(?:com|net|org|us|co|farm|shop|store|biz|info|io|me|ca|wine|beer|coffee|cafe|bar|pub|inn|land|ranch))\b")


def _fallback_name(addr: str, subjects: dict[str, str]) -> str:
    """A name when no client folder holds the address: their business domain, else a
    domain our cold subject named (subjects name the problem on THEIR domain), else
    'a prospect'. Never the subject itself — real subjects quote broken contact
    addresses, and an address must never reach Telegram."""
    dom = addr.rsplit("@", 1)[-1].lower()
    consumer = ("gmail.com", "googlemail.com", "yahoo.com", "aol.com", "hotmail.com", "outlook.com", "icloud.com", "me.com",
                "att.net", "sbcglobal.net", "comcast.net", "msn.com", "live.com", "protonmail.com", "proton.me", "ymail.com")
    if dom not in consumer:
        return dom
    s = ADDR_RE.sub(" ", subjects.get(addr, "")).lower()
    m = DOMAIN_RE.search(s)
    return m.group(1) if m else "a prospect"


# ── the list ──────────────────────────────────────────────────────────────────
def _quiet_status(d: int, check_ins: int, due: bool) -> str:
    return (f"waiting on them, our reply {'today' if d == 0 else str(d) + 'd ago'}"
            + (f", {check_ins} check-in{'s' if check_ins != 1 else ''} sent" if check_ins else "")
            + (" — check-in due" if due else ""))


def pending_clients(now: datetime | None = None, stale_days: int | None = None) -> list[dict]:
    """Every pending client, newest activity first:
    {name, slug, address, last_in, last_out, days, status, waiting_on}. `stale_days` widens the 45-day line
    (run_summary's call list looks back further: a quote nobody followed up is still worth one call)."""
    now = now or _now()
    stale_after = STALE_DAYS if stale_days is None else max(STALE_DAYS, int(stale_days))
    import ramp                              # reply/ledger readers live there
    import check_payments as cp
    try:
        import check_replies as cr
        held = cr.held_addresses()
    except Exception:
        held = set()
    opted = ramp.opted_out_addresses()
    ledger = ramp.sent_records()
    idx = name_index()
    # money: a slug with a LIVE payment link or a LIVE payment is the money's to list
    try:
        ev = cp.events()
        # money_lines drops these too; a released link (the domain taken off our hosting for non-payment) ended
        # the deal, so a released client who writes back is a deal again, not hidden behind a dead link
        dead = {e.get("link_id") for e in ev if e.get("event") in ("void", "unwatchable", "released")}
        money_slugs = {str(e.get("slug") or "").lower() for e in ev if e.get("event") == "paid" and e.get("mode") == "LIVE"}
        money_slugs |= {str(p.get("slug") or "").lower() for p in cp.prepared()
                        if p.get("mode") == "LIVE" and p.get("link_id") not in dead}
    except Exception:
        money_slugs = set()
    # delivery: under pay when live a yes is deployed BEFORE any link exists, and stays linkless until the site
    # works on their domain — days, sometimes weeks. Left here, that client would read "check-in due" and
    # come up as a quote to call about while their own site is being put on their domain. A launch ON A DOMAIN
    # and still open (attached or later, or attach_failed) is the launch's business (launch_site.py --pending
    # nudges an attached one; an attach_failed one is the mission's 🔥 line), and its money is listed from
    # check_payments.py --unpaid-live, never as an open deal. A launch
    # with no domain yet (deployed at the public preview, waiting on them to buy one) has no launch row to
    # follow it up, so it stays here — check-in due and a call when they go quiet — and so does a launch that
    # ended (released or abandoned) whose owner writes back.
    try:
        import launch_site
        _open_on_domain = ("attach_failed", "attached", "emailed", "live", "announced")
        money_slugs |= {str(s).lower() for s, st in launch_site.launches().items()
                        if st.get("domain") and st.get("stage") in _open_on_domain}
    except Exception:
        pass
    money_slugs.discard("")
    # our side of each thread: the last reply-mode send to either address of the thread
    last_out: dict[str, datetime] = {}
    outs: dict[str, list[datetime]] = {}
    subjects: dict[str, str] = {}
    for s in ledger:
        a = (s.get("to") or "").lower()
        if not a or not s.get("sent"):
            continue
        if (s.get("mode") or "cold") == "cold" and a not in subjects:
            subjects[a] = str(s.get("subject") or "")
        if s.get("mode") == "reply":
            t = _ts(s.get("ts", ""))
            if t:
                outs.setdefault(a, []).append(t)
                if a not in last_out or t > last_out[a]:
                    last_out[a] = t
    # their side: group genuine replies by the business — the folder the prospect address resolves to, else
    # the address itself. A business written to at two addresses that answered from both is ONE deal
    # (keyed per address it was two: double-counted, listed twice, --close on one left the other open)
    threads: dict[str, dict] = {}
    for r in ramp.reply_records():
        if r.get("opted_out"):
            continue
        frm = (r.get("from") or "").lower()
        pro = (r.get("prospect") or frm).lower()
        if not pro or pro in opted or frm in opted or frm in held or pro in held:
            continue
        t = _ts(r.get("ts", ""))
        if not t:
            continue
        key = idx.get(pro) or pro
        th = threads.setdefault(key, {"addresses": set(), "last_in": t, "address": pro})
        th["addresses"] |= {x for x in (frm, pro) if x}
        if t >= th["last_in"]:
            th["last_in"], th["address"] = t, pro          # the row names the address that wrote last
    mk = marks()
    revs = revisits()
    out = []
    for th in threads.values():
        pro = th["address"]
        addrs = th["addresses"]
        slug = next((idx[a] for a in sorted(addrs) if a in idx), "")
        if slug and slug.lower() in money_slugs:
            continue                                   # a paying client or a link out: money_lines has them
        closed = any(mk.get(a, {}).get("action") == "closed" and (_ts(mk[a].get("ts", "")) or now) >= th["last_in"] for a in addrs)
        if closed:
            continue
        our = max((last_out[a] for a in addrs if a in last_out), default=None)
        last = max([th["last_in"]] + ([our] if our else []))
        # "we have a designer": a revisit date set after their last message keeps the deal
        # alive past the stale line and replaces the 4-day check-in with the dated one
        rv_on = None
        rv = next((revs[a] for a in sorted(addrs) if a in revs), None)
        if rv and (_ts(rv.get("ts", "")) or now) >= th["last_in"]:
            try:
                rv_on = date.fromisoformat(str(rv.get("on", "")))
            except ValueError:
                rv_on = None
        if (now - last).days > stale_after and not (rv_on and rv_on >= now.date() - timedelta(days=STALE_DAYS)):
            continue
        after = sum(1 for a in addrs for t in outs.get(a, []) if t > th["last_in"])
        check_ins = max(0, after - 1)              # the first send after their message is the answer; the rest are check-ins
        due = False
        rv_due = False
        hold = bool(rv) and rv.get("action") == "hold"
        if our and our >= th["last_in"] and rv_on and hold:
            # "wait for me": they asked us to hold — no check-in until their date (a promise is a promise);
            # the day it ends, the normal quiet-deal rule applies again and the list says so
            waiting = "them"
            if rv_on > now.date():
                status = f"on hold at their request — back {rv_on:%b %-d} ({(rv_on - now.date()).days}d)"
            else:
                d = (now - our).days
                due = d >= CHECK_IN_DAYS and check_ins < MAX_CHECK_INS
                status = f"hold ended {rv_on:%b %-d} — " + _quiet_status(d, check_ins, due)
        elif our and our >= th["last_in"] and rv_on:
            waiting = "them"
            # our reply-mode send on or after the date, and after the mark itself, IS the revisit: the deal
            # then waits for its next date (deals.py --revisit) instead of reading "revisit due" every run
            rv_ts = _ts(rv.get("ts", "")) or now
            revisited = any(t.date() >= rv_on and t > rv_ts for a in addrs for t in outs.get(a, []))
            if rv_on > now.date():
                status = f"waiting on their designer — revisit {rv_on:%b %-d} ({(rv_on - now.date()).days}d)"
                due = False
            elif revisited:
                status = f"revisited {rv_on:%b %-d} — set the next date: deals.py --revisit <addr> --on <three weeks out>"
                due = False
            elif revisit_count(addrs) > MAX_REVISITS:
                status = f"waiting on their designer — revisited {MAX_REVISITS} times, resting"
                due = False
            else:
                status = (f"revisit due since {rv_on:%b %-d} — check their site: live? the free fix list · "
                          f"still the old page? the same-week offer")
                due = rv_due = True
        elif our and our >= th["last_in"]:
            d = (now - our).days
            due = d >= CHECK_IN_DAYS and check_ins < MAX_CHECK_INS
            status = _quiet_status(d, check_ins, due)
            waiting = "them"
        else:
            d = (now - th["last_in"]).days
            status, waiting = f"replied {'today' if d == 0 else str(d) + 'd ago'}, waiting on us", "us"
        out.append({"name": display_name(slug) if slug else _fallback_name(pro, subjects), "slug": slug, "address": pro,
                    "last_in": th["last_in"].isoformat(), "last_out": our.isoformat() if our else "",
                    "days": (now - last).days, "status": status, "waiting_on": waiting,
                    "check_ins": check_ins, "check_in_due": due,
                    "revisit_on": rv_on.isoformat() if rv_on and not hold else "", "revisit_due": rv_due,
                    "hold_on": rv_on.isoformat() if rv_on and hold else ""})
    out.sort(key=lambda c: c["days"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--close", metavar="ADDR", help="this thread is over (a decline, a wrong business, a dead end)")
    ap.add_argument("--reopen", metavar="ADDR", help="undo a close")
    ap.add_argument("--revisit", metavar="ADDR", help="\"we have a designer\": come back on --on (their date, else three weeks out)")
    ap.add_argument("--hold", metavar="ADDR", help="they asked us to wait: no check-in until --on (their date, else three weeks out)")
    ap.add_argument("--on", default="", help="with --revisit / --hold: the date, YYYY-MM-DD")
    ap.add_argument("--why", default="", help="with --close: one line on why")
    ap.add_argument("--addresses", action="store_true", help="print the address beside each name (run logs only)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.close:
        if not a.why.strip():
            print("--close needs --why \"<one line: what they said>\"")
            return 1
        rec = mark(a.close, "closed", a.why)
        print(f"closed: {display_name(name_index().get(rec['address'], '')) or 'the thread'} — {rec['why']}")
        return 0
    if a.reopen:
        rec = mark(a.reopen, "reopened")
        print(f"reopened: {display_name(name_index().get(rec['address'], '')) or 'the thread'}")
        return 0
    if a.hold:
        rec = mark(a.hold, "hold", a.why, on=a.on)
        print(f"on hold until {rec['on']}: {display_name(name_index().get(rec['address'], '')) or 'the thread'}"
              + (f" — {rec['why']}" if rec['why'] else "") + " (no check-in until then; the day it ends the deal is check-in due again)")
        return 0
    if a.revisit:
        rec = mark(a.revisit, "revisit", a.why, on=a.on)
        print(f"revisit {rec['on']}: {display_name(name_index().get(rec['address'], '')) or 'the thread'}"
              + (f" — {rec['why']}" if rec['why'] else "") + f" (revisit {revisit_count({rec['address']})} of {MAX_REVISITS})")
        return 0
    pend = pending_clients()
    if a.json:
        print(json.dumps(pend, indent=2))
        return 0
    if not pend:
        print("0 clients pending — no open conversation (paid clients and links out: python3 agents/check_payments.py)")
        return 0
    print(f"{len(pend)} client{'s' if len(pend) != 1 else ''} pending:")
    for c in pend:
        print(f"  {c['name']:<36} {c['status']}" + (f"   {c['address']}" if a.addresses else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
