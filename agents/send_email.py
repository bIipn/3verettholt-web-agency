#!/usr/bin/env python3
"""Headless outreach sender for the web-design agency — SMTP, no OAuth.

The connectors (Apollo/Gmail/Vercel) live in the claude.ai app layer, not the
self-hosted gateway, so the cron fleet can't reach them. This gives the fleet a
dependency-light way to actually SEND, with the CAN-SPAM + deliverability rails
from config.yaml enforced here in code — not left to the agent to remember.

Three modes:

COLD (default) — first touch to a prospect who has never written to us.
Rails enforced (a violation refuses the send, it never silently bends):
  * physical_address must be real (CAN-SPAM) — placeholder => refuse
  * every email carries an unsubscribe line + the physical mailing address,
    plus a List-Unsubscribe header so Gmail/Yahoo show an unsubscribe link
    instead of the spam button
  * daily cold cap — from agents/ramp.py when outreach.ramp.enabled (the
    machine raises it a little each day, gated by deliverability signals);
    if the ramp errors, the cap falls CLOSED to min(daily_send_cap, gate_floor)
  * send window — cold/follow-up only inside outreach.send_window_utc
    (weekday business hours; a bot that mails at 3am reads as a bot)
  * hourly rail — at most max_per_hour sends of any kind from ONE mailbox in any
    60 minutes, and at most domain_max_per_hour from all the mailboxes on its
    domain (six senders are six people; one shared clock capped the whole domain
    at ~6 an hour whatever the ramp allowed, 2026-10-04)
  * pacing — min_minutes_between + random jitter between ONE mailbox's real sends
  * dedup — never cold-email the same address twice (ever)
  * content uniqueness — a subject or opening already used in the last
    unique_content_days is refused (identical bodies are the bulk-mail tell)
  * recipient hygiene — on a real send the recipient domain must have MX/A
    via PUBLIC DNS (never this box's resolver alone); unverifiable = allowed
  * stop_on_reply — a prospect who replied is never cold-followed-up
  * held addresses (an ambiguous STOP awaiting the owner) — refused in all modes
  * dry_run by default — you must pass --send for anything to leave the box
  * a real --send refuses when the test clock (RAMP_NOW) or a temp state dir
    is set — test hooks can never widen production

FOLLOWUP (--followup) — up to follow_up.max_followups gentle nudges (2 since
2026-11-08; the second follow_up.second_delay_days after the first) to a
prospect who got a cold email, never replied, never opted out, never bounced,
at least follow_up.delay_days ago. Threaded onto OUR original message
(In-Reply-To) so it lands in the same conversation. Shares the cold budget
(cap + a share limit). Eligibility is decided by ramp.followup_eligibility —
fail closed. The Mode line says `nudge N of M`.

REPLY (--reply) — answering a live thread: the prospect wrote to us first.
A live conversation is not cold spam, so cold dedup, stop_on_reply, the send
window and content uniqueness do NOT apply. What still applies, fail-closed:
  * the recipient MUST actually have replied to us (recorded in
    state/replies.jsonl) — otherwise --reply refuses
  * hard opt-out (STOP etc.) is permanent — refused in every mode
  * CAN-SPAM footer (physical address + opt-out line) on every email
  * reply_daily_cap (separate ceiling) + reply_per_address_daily so a
    runaway loop can't blast one person or everyone
  * threading headers (In-Reply-To / References) set automatically

Any SMTP failure that looks like a reputation rejection (5.7.x / 4.7.x /
"spam" / "blocked") trips the ramp's cool-down at event time.

MAILBOXES — every send goes from one of outreach.mailboxes (lib/mailboxes.py).
A cold send picks the mailbox with the most budget left today (or --from <id>);
a follow-up or reply ALWAYS goes from the mailbox that started the thread. Each
mailbox has its own ramp; the domain's mailboxes share a domain_daily_cap.

TIERS — a cold send is demo-first (a verified demo link in the body) or
audit-first (the one verified finding, offering to build a preview). Pass
--tier demo|audit, or let it be detected from the link; it is logged so
ramp.py can split tomorrow's budget. With outreach.tiers.audit_first: false
(the owner, 2026-10-28) every cold email carries a demo: a cold body without one
of our demo links is refused, whatever --tier says — and so is a follow-up
without one (2026-10-29: "a demo for every single pitch"). Every ledger row
logs demo: true/false, whatever its mode, so the run report can count them.
A demo link in any mode — cold, follow-up, reply — also needs a DEMO_OK from
agents/check_demo.py inside outreach.tiers.demo_check_hours: the live page
tapped the way the prospect will (2026-10-30).

SEED (--seed) — seed_probe.py sends one realistic email to an inbox the owner
owns to measure placement; it skips dedup/budget/uniqueness but keeps the
footer, the hourly rail and the opt-out/held checks.

  # cold, preview only (safe, default):
  python3 agents/send_email.py --to owner@winery.com --subject "..." --body-file draft.txt
  # cold, actually send:
  python3 agents/send_email.py --to owner@winery.com --subject "..." --body-file draft.txt --send
  # a follow-up nudge, N of max_followups (subject defaults to Re: <our original subject>):
  python3 agents/send_email.py --followup --to owner@winery.com --body-file nudge.txt --send
  # answer a live thread (subject defaults to Re: <their subject>):
  python3 agents/send_email.py --reply --to owner@winery.com --body-file reply.txt --send
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import random
import re
import smtplib
import ssl
import sys
import tempfile
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid
from pathlib import Path

import yaml

from lib.state import STATE_DIR, append_jsonl, now_iso
from lib import mailboxes as MBX

HERE = Path(__file__).resolve().parent
from lib.config import CFG
OUT = CFG.get("outreach", {}) or {}
RAMP = OUT.get("ramp", {}) or {}
SENT_LOG = STATE_DIR / "outreach_sent.jsonl"
DEMO_LINK_RE = re.compile(r"https?://[\w.-]+\.(vercel\.app|preview\.[\w.-]+)\b", re.I)

PLACEHOLDER = "REQUIRED"  # config ships physical_address as a REQUIRED-... placeholder
WARNINGS: list[str] = []   # non-blocking notes printed with every preflight


def _sent_records() -> list[dict]:
    if not SENT_LOG.exists():
        return []
    out = []
    for line in SENT_LOG.read_text().splitlines():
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


def _now() -> datetime:
    """UTC now; RAMP_NOW=<iso> fakes it for tests/dry-runs (real sends refuse it)."""
    ov = os.getenv("RAMP_NOW", "").strip()
    if ov:
        d = datetime.fromisoformat(ov)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _today() -> str:
    return _now().date().isoformat()


def _footer(reply: bool = False, mb: dict | None = None) -> str:
    addr = str(OUT.get("physical_address", "")).strip()
    name = (mb or {}).get("from_name") or OUT.get("from_name", "")
    # the owner's phone (2026-11-18). He does not answer calls from numbers that are
    # not in his contacts — they go to voicemail — so it is always "text or call",
    # text first. An empty key leaves the line out entirely (no "Text or call" with
    # nothing after it). The machine never dials or texts anyone.
    phone = str(OUT.get("phone", "") or "").strip()
    lines = [name] + ([f"Text or call {phone}"] if phone else []) + [addr]
    sig = "\n\n—\n" + "\n".join(lines) + "\n"
    # CAN-SPAM: physical postal address + a clear opt-out on every commercial
    # email — reply mode included, just phrased for a live conversation. The old
    # cold line "You received this because your business looked like a fit." is
    # gone (the owner, 2026-11-18): it read like mass mail. The STOP line stays, in
    # the exact words check_replies.py cuts quoted footers at.
    if reply:
        return sig + "If you'd rather not hear from me again, just reply STOP."
    return sig + "Reply STOP and I won't email you again."


def normalize_addr(raw: str):
    """Return the single bare lowercase address, or None if not exactly one.

    All rails key on this — a raw string like 'Bob <b@x.com>' or 'a@x, b@x' would
    otherwise break dedup, stop_on_reply, reply-matching, and the cap. We refuse
    anything that isn't exactly one address (fail closed).
    """
    pairs = getaddresses([raw or ""])
    addrs = [a.strip().lower() for _, a in pairs if a and "@" in a]
    if len(addrs) != 1:
        return None
    return addrs[0]


def _is_reply_record(r: dict) -> bool:
    return r.get("mode") == "reply"


def _norm_subject(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _body_hash(body: str) -> str:
    """sha1 of the normalized first 200 chars — the 'same opener to everyone' tell."""
    n = re.sub(r"\s+", " ", (body or "").strip().lower())[:200]
    return hashlib.sha1(n.encode("utf-8", "replace")).hexdigest()[:16]


def _cold_cap(mb: dict) -> tuple[int, str, dict]:
    """This mailbox's cold+follow-up budget today: the ramp when enabled, else
    the static cap. Fails CLOSED: if the ramp module errors, the budget is
    min(static, gate_floor) so a code bug can never lift an active cool-down."""
    static = int(OUT.get("daily_send_cap", 5))
    floor = int(RAMP.get("gate_floor", 2))
    try:
        import ramp
        if ramp.enabled():
            ec = ramp.effective_cap(mb=mb)
            return int(ec["cap"]), f"ramp [{mb['id']}] (day {ec['age_days']}, tier {ec['tier_cap']}, gated {ec['cap']})", ec
    except Exception as e:
        WARNINGS.append(f"ramp.py errored ({type(e).__name__}: {str(e)[:100]}) — budget fell closed to {min(static, floor)}")
        return min(static, floor), f"fail-closed floor (ramp error: {e})", {"followups_suspended": True}
    return static, "static daily_send_cap", {"followups_suspended": False}


def _mb_id(r: dict) -> str:
    return MBX.record_mailbox(r)["id"]


def thread_mailbox(to_lower: str) -> dict | None:
    """The mailbox that owns this prospect's thread: the last mailbox that
    successfully sent to them (seed probes never count), else the one that
    emailed the prospect address a different-mailbox reply answered for."""
    mine = [r for r in _sent_records() if r.get("sent") and r.get("mode") != "seed"
            and (r.get("to") or "").lower() == to_lower]
    if mine:
        return MBX.record_mailbox(mine[-1])
    try:
        from check_replies import latest_inbound
        rec = latest_inbound(to_lower)
        pros = (rec or {}).get("prospect", "")
        if pros and pros.lower() != to_lower:
            theirs = [r for r in _sent_records() if r.get("sent") and r.get("mode") != "seed"
                      and (r.get("to") or "").lower() == pros.lower()]
            if theirs:
                return MBX.record_mailbox(theirs[-1])
    except Exception:
        pass
    return None


def own_verdict(address: str, probe_now: bool) -> str:
    """ACCEPTED / REJECTED / BLOCKED / UNKNOWN / NONE for one of OUR addresses at
    the domain's MX (verify_mailbox.own_deliverable, cached an hour). Never
    raises; anything unreadable is UNKNOWN, which blocks nothing."""
    try:
        import verify_mailbox
        return str(verify_mailbox.own_deliverable(address, probe_now=probe_now).get("verdict", "UNKNOWN"))
    except Exception:
        return "UNKNOWN"


def seed_addresses() -> set:
    """Inboxes the owner owns (env SEED_INBOXES) — the ONLY legal --seed recipients."""
    out = set()
    for entry in os.getenv("SEED_INBOXES", "").split(";"):
        addr = entry.split("|")[0].strip().lower()
        if "@" in addr:
            out.add(addr)
    return out


def resolve_mailbox(to_lower: str, reply: bool, followup: bool, want: str | None,
                    real: bool = False) -> tuple[dict | None, str | None]:
    """(mailbox, blocking reason). Threads stay on the mailbox that started them;
    cold sends go from the mailbox with the most budget left (or --from).
    real=True lets the receive-side check ask the MX again when its cached
    verdict is stale; a dry run only reads the cache."""
    if reply or followup:
        if want and not MBX.by_id(want):
            return None, f"--from {want}: no such mailbox in config (outreach.mailboxes)"
        owner = thread_mailbox(to_lower)
        if not owner:
            return (MBX.by_id(want) or MBX.primary()), None
        if owner.get("orphan"):
            return owner, (f"this thread was started by mailbox {owner['id']} ({owner['address']}), which is no longer "
                           "in config — re-add it under outreach.mailboxes (with its password) to answer from it")
        # a thread's own mailbox that can no longer RECEIVE (its address is unknown at
        # the domain's MX since the mail host split, 2026-09-18) must not answer: the
        # prospect's next reply would bounce. Answer from one that can, same thread.
        # Decided BEFORE the --from check: send() re-runs preflight after pacing with
        # the mailbox it resolved, and that used to read as "--from owner refused:
        # this thread belongs to hey" — every rerouted reply died there (review 2026-09-21).
        effective = owner
        if own_verdict(owner["address"], probe_now=real) == "REJECTED":
            sub = next((m for m in MBX.mailboxes() if m["id"] != owner["id"] and MBX.password(m)
                        and own_verdict(m["address"], probe_now=real) != "REJECTED"), None)
            if not sub:
                return owner, (f"{owner['id']}'s address {owner['address']} does not receive mail at the domain's MX and no "
                               f"other mailbox with a password can answer — add it as an alias at the MX host, then "
                               f"python3 agents/verify_mailbox.py --own")
            WARNINGS.append(f"answering from {sub['id']} ({sub['address']}) instead of {owner['id']}: "
                            f"{owner['address']} does not receive mail at the domain's MX, so a reply to it would "
                            f"bounce — add it as an alias at the MX host, then python3 agents/verify_mailbox.py --own")
            effective = sub
        if want and want not in (effective["id"], owner["id"]):
            return owner, f"--from {want} refused: this thread belongs to mailbox {owner['id']} ({owner['address']})"
        return effective, None
    if want:
        mb = MBX.by_id(want)
        return (mb, None) if mb else (None, f"--from {want}: no such mailbox in config (outreach.mailboxes)")
    try:
        import ramp
        if ramp.enabled():
            # six people, six clocks: a mailbox at its hourly rail is passed over
            # while another has budget, instead of refusing the send outright
            mb = ramp.choose_mailbox(avoid=_at_hourly_rail(_sent_records(), _now()))
            if mb:
                return mb, None
            return MBX.primary(), None   # nothing left anywhere: the budget rail below refuses with the numbers
    except Exception:
        pass
    return MBX.primary(), None


def detect_tier(body: str | None, want: str | None, arm: str = "") -> str:
    if want in ("demo", "audit"):
        return want
    if arm == "offer":
        return "demo"          # the link test's offer arm: the demo is built and checked, the email offers it instead of linking it
    return "demo" if (body and DEMO_LINK_RE.search(body)) else "audit"


LAST_ARM: dict = {}            # preflight → send: the link-test arm of the cold address being sent (lib/experiment.py)


def _link_arm(to_lower: str) -> str:
    try:
        from lib import experiment as EXPT
        return EXPT.arm_for_send(to_lower)
    except Exception as e:
        WARNINGS.append(f"link test: could not read the arm ({e}) — treated as the link arm")
        return ""


def _demo_check_reason(body: str | None) -> str | None:
    """A demo link in ANY send must carry a fresh DEMO_OK from check_demo.py
    (outreach.tiers.demo_check_hours; 0 = off): the live page was tapped the way
    the prospect will — every link, photo, phone and map (the owner, 2026-10-30:
    "fully functional and clickable … just like it would be on their site")."""
    hours = int((OUT.get("tiers") or {}).get("demo_check_hours", 0) or 0)
    m = DEMO_LINK_RE.search(body or "")
    if hours <= 0 or not m:
        return None
    url = m.group(0)
    try:
        import check_demo
        if check_demo.latest_pass(url, hours):
            return None
    except Exception as e:
        return f"could not read the demo checks ({type(e).__name__}) — a demo link goes out only on a DEMO_OK; refusing"
    return (f"the demo {url} has no passing check in the last {hours}h — run python3 agents/check_demo.py {url} "
            f"\"03 - CLIENTS/<slug>/demo.json\" (it taps every link, photo, phone and map on the LIVE page the way the "
            f"prospect will) and send once it prints DEMO_OK; DEMO_BROKEN means fix and redeploy first")


def _smtp_source():
    """Bind the SMTP hop to IPv4. The mail provider stamps the connecting
    address into the message's Received: header, and the VPS's IPv6 block is
    on public blocklists (learned live 2026-09-14: two recipients answered
    550 naming that IPv6). Binding 0.0.0.0 makes the IPv6 candidates fail to
    bind and the connection fall through to IPv4, so the listed address never
    appears in a header. outreach.smtp_ipv4_only: false turns it off."""
    return ("0.0.0.0", 0) if OUT.get("smtp_ipv4_only", True) else None


def rcpt_outcome(v: dict) -> tuple[str | None, str | None]:
    """(refusal, warning) for one verify_mailbox.probe() verdict.

    REJECTED is the only one that refuses: the recipient's server said that
    mailbox does not take mail, and a hard bounce is what halves the ramp.
    BLOCKED is the opposite mistake — their server refused THIS BOX's IP, which
    says nothing about the address and nothing about the send either, since the
    mail itself leaves through the provider's relay. Reading those as REJECTED
    threw away two good prospects two nights running (2026-09-15)."""
    verdict = v.get("verdict", "UNKNOWN")
    addr, code, detail = v.get("address", ""), v.get("code"), str(v.get("detail", ""))
    if verdict == "REJECTED":
        return (f"mailbox {addr} REJECTED at RCPT ({code} {detail[:80]}) — "
                "it would hard-bounce; find another address"), None
    if verdict == "BLOCKED":
        ip = f" ({v['local_ip']})" if v.get("local_ip") else ""
        return None, (f"RCPT probe for {addr} was refused for our own IP{ip}, not the mailbox "
                      f"({code} {detail[:60]}) — probe says nothing; sending anyway")
    if verdict == "UNKNOWN":
        return None, f"RCPT probe inconclusive for {addr} ({detail[:60]}) — allowing"
    return None, None


def _in_send_window(now: datetime) -> tuple[bool, str]:
    w = OUT.get("send_window_utc") or {}
    days = [int(d) for d in (w.get("weekdays") or [0, 1, 2, 3, 4])]
    start, end = int(w.get("start_hour", 15)), int(w.get("end_hour", 23))
    label = f"{start:02d}:00–{end:02d}:59 UTC on weekdays {days}"
    ok = now.weekday() in days and start <= now.hour <= end
    return ok, label


def _recent_sends(records: list[dict], now: datetime, minutes: int) -> list[dict]:
    cutoff = now.timestamp() - minutes * 60
    return [r for r in records if r.get("sent") and float(r.get("epoch") or 0) >= cutoff]


def _at_hourly_rail(records: list[dict], now: datetime) -> set:
    """Mailbox ids with max_per_hour sends of any mode in the last 60 minutes."""
    max_hour = int(OUT.get("max_per_hour", 6))
    if max_hour <= 0:
        return set()
    counts: dict[str, int] = {}
    for r in _recent_sends(records, now, 60):
        counts[_mb_id(r)] = counts.get(_mb_id(r), 0) + 1
    return {i for i, n in counts.items() if n >= max_hour}


CHOSEN: dict = {}   # the mailbox preflight resolved (send() reads it)


def paid_client(slug: str) -> bool:
    """True when the machine has SEEN a LIVE payment for this client folder
    (agents/state/payments_events.jsonl, written by check_payments.py). One of
    the two things that unlock the client-delivery cap (delivery_client: the
    other is a deployed, unreleased site under closing.pay_when_live)."""
    path = STATE_DIR / "payments_events.jsonl"
    if not slug or not path.exists():
        return False
    for line in path.read_text().splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("event") == "paid" and e.get("slug") == slug and e.get("mode") == "LIVE":
            return True
    return False


# a launch on our hosting that is neither released nor abandoned (launch_site.STAGES past "planned")
_DELIVERY_STAGES = ("deployed", "attach_failed", "attached", "emailed", "live", "announced")


def _launch_stage(slug: str) -> str:
    """launch_site.py's stage for this client folder ('' when none or unreadable)."""
    try:
        import launch_site
        return str((launch_site.launches().get(slug) or {}).get("stage") or "")
    except Exception:
        return ""


def delivery_client(slug: str) -> bool:
    """May this client folder take a delivery email (--client-delivery)? A LIVE payment recorded (paid_client), or —
    under closing.pay_when_live (the owner, 2026-11-18: "pay when it's live on your domain") — a site we have deployed
    for them that is not released or abandoned (launch_site.py's stage): the hand-over and the you're-live note go
    BEFORE the payment, and the after-live link rides in them. Only a plain true turns that on; a launch state that
    cannot be read is no."""
    if paid_client(slug):
        return True
    if not slug or (CFG.get("closing") or {}).get("pay_when_live") is not True:
        return False
    return _launch_stage(slug) in _DELIVERY_STAGES


def preflight(to_addr: str, reply: bool = False, followup: bool = False,
              subject: str | None = None, body: str | None = None, real: bool = False,
              mailbox: str | None = None, seed: bool = False, recheck: bool = False,
              client: str | None = None) -> list[str]:
    """Return a list of blocking reasons; empty means OK to send.
    recheck=True is the post-pacing pass: volume rails only, no network probes.
    client=<slug>: a delivery email (hand-over, you're-live, thank-you) to a
    client (delivery_client: a LIVE payment recorded, or under
    closing.pay_when_live a site we deployed and did not release) — the
    per-address daily cap is the higher client one; every other rail still
    applies."""
    WARNINGS.clear()
    CHOSEN.clear()
    reasons = []
    if OUT.get("cold_outreach") is False and not reply and not seed:
        # the owner, 2026-12-08: cold outreach is off — no cold email and no follow-up nudge, whoever runs this
        return ["cold outreach is OFF (outreach.cold_outreach: false in config.yaml, the owner 2026-12-08): no cold "
                "email and no follow-up nudge. Replies to people who wrote (--reply) still go."]
    if client is not None:
        if not reply:
            reasons.append("--client-delivery only makes sense with --reply (a delivery email answers a live thread)")
        elif not re.match(r"^[a-z0-9][a-z0-9-]{1,62}$", client):
            reasons.append(f"--client-delivery: bad slug {client!r}")
        elif not delivery_client(client):
            stage = _launch_stage(client)
            why = ""
            if (CFG.get("closing") or {}).get("pay_when_live") is True:
                why = (f" and its launch is {stage} — the deal ended; a delivery email goes to a client whose site is "
                       f"up, so this one is the owner's to decide" if stage in ("released", "abandoned")
                       else " and no site deployed for them yet (pay when live starts at launch_site.py --deploy)")
            reasons.append(f"--client-delivery refused: no LIVE payment recorded for {client}{why} "
                           f"(prospects keep the normal cap)")
    # (finding 1) normalize to exactly one bare address before any rail
    to_lower = normalize_addr(to_addr)
    if not to_lower:
        return [f"'{to_addr}' is not exactly one valid email address — refused"]
    if reply and followup:
        return ["--reply and --followup are mutually exclusive"]
    now = _now()
    mb, why = resolve_mailbox(to_lower, reply, followup, mailbox, real=real and not recheck)
    if why:
        return [why]
    if not mb:
        return ["no sending mailbox configured (outreach.mailboxes / outreach.sender)"]
    CHOSEN.update(mb)
    if real and not MBX.password(mb):
        reasons.append(f"mailbox {mb['id']} has no password in clawbot.env ({mb['password_env']}) — that mailbox cannot send")

    if real:
        # test hooks must never widen production (review finding: RAMP_NOW on --send)
        if os.getenv("RAMP_NOW", "").strip():
            reasons.append("RAMP_NOW (test clock) is set — a real send with a fake clock is refused; unset it")
        sd = str(STATE_DIR.resolve())
        if os.getenv("CLAWBOT_STATE_DIR") and sd.startswith(tempfile.gettempdir()):
            reasons.append(f"CLAWBOT_STATE_DIR points at a temp dir ({sd}) — real sends need the real state")
        if os.getenv("CLAWBOT_CONFIG", "").strip():
            reasons.append("CLAWBOT_CONFIG (test config) is set — real sends use agents/config.yaml only; unset it")

    addr = str(OUT.get("physical_address", "")).strip()
    if not addr or addr.startswith(PLACEHOLDER):
        reasons.append("physical_address is not set (CAN-SPAM requires a real mailing address)")
    # (finding 2) fail closed: only an explicit mode == "send" may deliver
    if OUT.get("mode") != "send":
        reasons.append(f"outreach.mode is {OUT.get('mode')!r}, not 'send' — sending disabled")

    # (finding 7) hard opt-out — a prospect who said STOP is never emailed
    # again, in ANY mode. Held (ambiguous) addresses wait for the owner. Fail
    # closed: if the check itself errors, refuse.
    try:
        from check_replies import opted_out_addresses as _oo, held_addresses as _held
        opted, held = _oo(), _held()
    except Exception as e:
        reasons.append(f"opt-out check failed ({e}) — refusing to be safe")
        opted, held = set(), set()
    if to_lower in opted:
        reasons.append(f"{to_lower} opted out — permanent hard refusal")
    if to_lower in held:
        reasons.append(f"{to_lower} is HELD (ambiguous opt-out awaiting the owner: "
                       "check_replies.py --held / --clear-hold / --confirm-optout)")

    records = _sent_records()

    # hourly rail across ALL modes — a burst is a burst whatever we call it. Per
    # MAILBOX (each one paces like one careful person) plus a rail on the domain's
    # sum: one shared clock for six mailboxes capped the whole domain at ~6 an
    # hour whatever the ramp said, and the day's budget could not physically
    # leave inside the send window (2026-10-04).
    max_hour = int(OUT.get("max_per_hour", 6))
    last_hour = _recent_sends(records, now, 60)
    mine_hour = [r for r in last_hour if _mb_id(r) == mb["id"]]
    if max_hour > 0 and len(mine_hour) >= max_hour:
        # a time rail, so the refusal says how long: the oldest of the hour's sends ages out of the 60-minute window
        # in `wait` minutes. With one cold-active mailbox there is nothing to rotate to (2026-11-08: owner@ and
        # mailbox3@ rested), and the mission used to read every REFUSED as final — this one is a wait, not a skip
        oldest = min(float(r.get("epoch") or 0) for r in mine_hour)
        wait = max(1, int(math.ceil((oldest + 3600 - now.timestamp()) / 60)))
        reasons.append(f"hourly rail: {len(mine_hour)} sends in the last 60 min from {mb['id']} (max_per_hour {max_hour} per mailbox) "
                       f"— a WAIT, not a skip: the oldest ages out in {wait} min; retry this same send then")
    # absent from an older config → three mailboxes' worth, never off; an explicit 0 disables
    dom_hour_cap = int(OUT.get("domain_max_per_hour", 3 * max_hour) or 0)
    dom_hour = [r for r in last_hour if MBX.record_mailbox(r)["domain"] == mb["domain"]]
    if dom_hour_cap > 0 and len(dom_hour) >= dom_hour_cap:
        reasons.append(f"domain hourly rail: {len(dom_hour)} sends in the last 60 min across {mb['domain']} "
                       f"(domain_max_per_hour {dom_hour_cap})")

    if reply:
        # Reply mode: only allowed toward someone who actually wrote to us.
        # Fail closed — an error reading the reply log refuses the send, so
        # --reply can never become a cold-send side door.
        if not recheck:
            dc = _demo_check_reason(body)      # a preview floated back to a warm prospect must still work
            if dc:
                reasons.append(dc)
        try:
            from check_replies import replied_addresses
            replied = replied_addresses()
        except Exception as e:
            reasons.append(f"reply-log check failed ({e}) — refusing to be safe")
            replied = set()
        if to_lower not in replied:
            reasons.append(
                f"{to_lower} has never replied to us — --reply refused (use cold mode)")
        # separate, higher ceiling for live conversations
        cap = int(OUT.get("reply_daily_cap", 20))
        today = [r for r in records
                 if r.get("ts", "")[:10] == _today() and r.get("sent") and _is_reply_record(r)]
        if len(today) >= cap:
            reasons.append(f"reply_daily_cap reached ({len(today)}/{cap} today)")
        if client and delivery_client(client):
            # a paying client in delivery gets the link, the hand-over and the
            # you're-live note in one day — that is service, not spam
            per = int(OUT.get("reply_per_address_daily_client", 8))
            label = "reply_per_address_daily_client"
        else:
            per = int(OUT.get("reply_per_address_daily", 3))
            label = "reply_per_address_daily"
        mine = [r for r in today if (r.get("to") or "").lower() == to_lower]
        if per > 0 and len(mine) >= per:
            reasons.append(f"{label} reached for {to_lower} ({len(mine)}/{per} today) — "
                           "a human doesn't send a 4th email in one day; wait for them")
        return reasons

    if seed:
        # a placement probe: ONLY to an inbox the owner owns (env SEED_INBOXES — a
        # human-only list), real email, no budget, no dedup. Anything else is a
        # rails bypass and is refused. And none at all while the probe is OFF
        # (outreach.seed.enabled: false — no test mail in his inboxes, 2026-10-04):
        # the rail lives here, not in the callers' memory.
        if not bool((OUT.get("seed") or {}).get("enabled", True)):
            reasons.append("--seed refused: seed probes are OFF (outreach.seed.enabled: false, the owner 2026-10-04) — "
                           "no test mail to the seed inboxes")
            return reasons
        if to_lower not in seed_addresses():
            reasons.append(f"--seed refused: {to_lower} is not in SEED_INBOXES (seeds go only to inboxes the owner owns)")
        return reasons

    # ── cold-like rails (cold + follow-up share the budget and the window) ──
    ok_win, win_label = _in_send_window(now)
    if not ok_win and os.getenv("FORCE_HOURS", "") != "1":
        reasons.append(f"outside the send window ({win_label}); now {now.strftime('%a %H:%M')} UTC — "
                       "cold/follow-up sends wait for business hours (humans only: FORCE_HOURS=1)")

    cap, cap_src, ec = _cold_cap(mb)
    today_sends = [r for r in records
                   if r.get("ts", "")[:10] == _today() and r.get("sent") and not _is_reply_record(r)
                   and r.get("mode") != "seed" and _mb_id(r) == mb["id"]]
    # the domain's mailboxes share one reputation: their cold-like sends sum to domain_daily_cap
    dcap = MBX.domain_cap(mb["domain"])
    dom_today = [r for r in records
                 if r.get("ts", "")[:10] == _today() and r.get("sent") and not _is_reply_record(r)
                 and r.get("mode") != "seed" and MBX.record_mailbox(r)["domain"] == mb["domain"]]
    if len(dom_today) >= dcap:
        reasons.append(f"domain_daily_cap reached for {mb['domain']} ({len(dom_today)}/{dcap} today across all mailboxes)")

    # Who runs THEIR mail, and are we in their spam folder? A seed probe answers
    # that per operator, and the answer differs: Gmail filed us in the inbox for
    # weeks while Yahoo filed the same mail in spam (2026-09-16). A cold email to
    # an operator that bins us is a send nobody reads and a reputation signal
    # against us — refuse it, and let warmup.py earn that inbox first.
    # Can OUR address receive? One domain, one MX: an address the MX host does not
    # know (no mailbox or alias there) sends fine and every reply to it bounces.
    # Real sends ask the MX (cached an hour); a dry run only reads the cache.
    if not reply and not seed and not recheck:
        own = own_verdict(mb["address"], probe_now=real)
        if own == "REJECTED":
            reasons.append(f"{mb['id']}'s address {mb['address']} does not receive mail at the domain's MX — a prospect's "
                           f"reply would bounce. Add it as an alias at the host the MX names (LIVE_OPS.md 'Two mail hosts "
                           f"on one domain'), then python3 agents/verify_mailbox.py --own; or send from a mailbox that receives")

    # Who runs THEIR mail (the MX): read from the cache on a dry run, looked up on
    # public DNS for a real send (one lookup, cached forever). Two rails read it:
    blocked = list(ec.get("blocked_providers") or [])
    op = ""
    if not reply and not seed:
        try:
            import ramp as _ramp
            op = _ramp.operator_for(to_lower, resolve=bool(real and not recheck))
        except Exception as e:
            WARNINGS.append(f"could not read the recipient's mail operator ({e}) — allowing")
    if blocked and not reply and not seed:
        if op in blocked:
            reasons.append(f"{mb['id']} is in SPAM at {op}, and {to_lower} is on {op} — that email would not be read. "
                           f"warmup.py is working that operator; write to a prospect somewhere else today "
                           f"(python3 agents/ramp.py --providers shows who is where)")
    # targeting (the owner, 2026-10-28): cold sends and follow-ups go only to the
    # operators that answer (outreach.targeting.operators — google). Replies to
    # people who wrote to us are never blocked. A dry run warns when the operator
    # is not looked up yet; a REAL send looked it up above and refuses one public
    # DNS could not name — "Google only" means confirmed Google, never a guess
    # (2026-10-29: 13 of a day's 36 sends could not be confirmed from the repo).
    if not reply and not seed:
        try:
            import ramp as _ramp
            allowed = _ramp.targeting_operators()      # the operator itself was looked up once, above
            if allowed:
                if not op or op.startswith("unresolved"):
                    if real:
                        reasons.append(f"targeting: could not confirm who runs {to_lower.rsplit('@', 1)[-1]}'s mail — public DNS "
                                       f"gave no answer, and cold sends go only to {', '.join(allowed)} (outreach.targeting.operators). "
                                       f"Take the next prospect; this one can be tried next run")
                    else:
                        WARNINGS.append("targeting: who runs this address's mail is not known yet — the real send looks it up")
                elif op not in allowed:
                    reasons.append(f"targeting: {to_lower} is on {op}; cold sends go only to {', '.join(allowed)} "
                                   f"(outreach.targeting.operators — they are the ones who answer). Find an address at the "
                                   f"business on an allowed operator or move on (python3 agents/ramp.py --operator <addr>)")
        except Exception as e:
            (reasons if real else WARNINGS).append(f"targeting check failed ({e})"
                                                   + (" — a real send is refused until it reads" if real else " — the dry run goes on"))

    if followup:
        # a nudge is a pitch too: with audit_first off it carries the demo like every
        # cold email (the owner, 2026-10-29: "a demo for every single pitch")
        if not bool((OUT.get("tiers") or {}).get("audit_first", True)) and not recheck:
            if not (body and DEMO_LINK_RE.search(body)):
                reasons.append("every follow-up carries a demo too (outreach.tiers.audit_first: false) and this nudge has no demo "
                               "link — build their demo first (MISSION step 1b; CLOSING_PLAYBOOK §4 \"I went ahead and built it\") "
                               "and put the link in. A business whose facts cannot fill a page gets no nudge at all: mark its "
                               "row do-not-nudge in pipeline.md and move on")
        if not recheck:
            dc = _demo_check_reason(body)
            if dc:
                reasons.append(dc)
        # Follow-up mode: a nudge (N of follow_up.max_followups), only when ramp.followup_eligibility says so.
        # Fail closed — any error in the eligibility check refuses. The share is
        # of the TOTAL budget across mailboxes, not this mailbox's slice.
        try:
            import ramp
            ok, why, _orig = ramp.followup_eligibility(to_lower)
            allowance = ramp.followup_allowance_now()
        except Exception as e:
            reasons.append(f"follow-up eligibility check failed ({e}) — refusing to be safe")
            return reasons
        if not ok:
            reasons.extend(f"follow-up refused: {w}" for w in why)
        if not mb.get("cold", True):
            # the thread's own mailbox is rested (mailboxes[].cold: false): no cold sends and no nudges from it — say
            # so by name, not as "budget reached (0/0)" (2026-11-08 review); its replies still go out from it
            reasons.append(f"mailbox {mb['id']} is RESTED from cold sends and nudges (outreach.mailboxes[].cold: false) — a nudge "
                           f"goes from the mailbox that opened the thread, so this thread gets none until cold: true comes back; "
                           f"replies on it still go out from {mb['id']}")
        elif len(today_sends) >= cap:
            reasons.append(f"daily cold budget reached ({len(today_sends)}/{cap} today via {cap_src})")
        elif ec.get("followups_suspended"):
            reasons.append(f"follow-ups from mailbox {mb['id']} are SUSPENDED by a ramp gate (placement / opt-out cluster / provider hold) — cold only today")
        elif allowance <= 0:
            reasons.append("follow-up share of today's budget is used up (follow_up.share_of_cap)")
        return reasons

    # ── cold rails ──
    # every cold email carries a demo (outreach.tiers.audit_first: false — Your Name, 2026-10-28:
    # "I thought we were making demos for every cold"). The LINK decides, never --tier — except in the
    # link test's OFFER arm (outreach.experiments.link_in_first, the owner 2026-11-08): the demo is built
    # and checked, the email describes it and asks "want the link?", and the link goes in the reply or
    # the nudge. Which arm an address is in is a hash of the address (python3 agents/send_queue.py --arm <addr>)
    arm = _link_arm(to_lower) if not recheck else LAST_ARM.get(to_lower, "")
    LAST_ARM[to_lower] = arm
    if arm == "offer" and not recheck:
        from lib import experiment as EXPT
        if body and DEMO_LINK_RE.search(body):
            reasons.append(f"link test: {to_lower} is in the OFFER arm — the first email describes the page and asks "
                           f"'want the link?' (CLOSING_PLAYBOOK §0c); the demo link goes in the reply or the nudge, never in "
                           f"email 1. Rewrite the body without the link (python3 agents/send_queue.py --arm {to_lower})")
        elif EXPT.names_demo_host(body or ""):
            reasons.append("link test: OFFER arm — the body names the demo's host without https:// (mail clients linkify it, "
                           "so that IS the link): describe the page, never its address (CLOSING_PLAYBOOK §0c)")
        elif not EXPT.offers_link(body or ""):
            reasons.append("link test: OFFER arm — the body must offer the page ('want the link? reply with a word and I'll "
                           "send it' — CLOSING_PLAYBOOK §0c), or the test arm is wasted")
        # a demo for every pitch still holds: the page exists, was checked, and is on record for the reply
        try:
            import send_queue
            ent = send_queue.entry_for(to_lower)
        except Exception as e:
            ent = None
            reasons.append(f"link test: could not read the queue for the demo on record ({e}) — refusing to be safe")
        else:
            hours = int((OUT.get("tiers") or {}).get("demo_check_hours", 24) or 0)
            if ent is None:
                reasons.append("link test: OFFER arm — no queue entry holds this address's demo; the offer arm still needs a built, "
                               "checked demo on record (python3 agents/send_queue.py --add … queues it with its DEMO_OK), so "
                               "the reply can carry the link the moment they ask")
            elif hours > 0:
                import check_demo
                if not check_demo.latest_pass(ent.get("url", ""), hours):
                    reasons.append(f"link test: OFFER arm — the demo on record ({ent.get('url', '')}) has no DEMO_OK inside {hours}h: "
                                   f"python3 agents/send_queue.py --recheck, then send")
    elif not bool((OUT.get("tiers") or {}).get("audit_first", True)) and not recheck:
        if not (body and DEMO_LINK_RE.search(body)):
            reasons.append("every cold email carries a demo (outreach.tiers.audit_first: false) and this body has no demo "
                           "link — build it (python3 agents/build_demo.py \"03 - CLIENTS/<slug>/demo.json\"), deploy and "
                           "alias it, verify 200, then send the demo-first email (CLOSING_PLAYBOOK §0b"
                           + (" — this address is in the link test's LINK arm" if arm == "link" else "") + ")")
    if not recheck:
        dc = _demo_check_reason(body)          # and the demo itself was tapped live inside demo_check_hours
        if dc:
            reasons.append(dc)
    # (finding 12) dedup on REAL sends only — a failed send must not block
    # retries. Any prior successful cold or follow-up to the address blocks
    # another cold send forever; reply-mode sends don't count as a cold touch.
    if any(r.get("sent") and not _is_reply_record(r) and (r.get("to", "").lower() == to_lower)
           for r in records):
        reasons.append(f"already emailed {to_lower} before (dedup)")
    # (finding 3) stop_on_reply must FAIL CLOSED — an error here blocks, not proceeds
    if OUT.get("stop_on_reply", True):
        try:
            from check_replies import replied_addresses
            replied = replied_addresses()
        except Exception as e:
            reasons.append(f"stop_on_reply check failed ({e}) — refusing to be safe")
            replied = set()
        if to_lower in replied:
            reasons.append(
                f"{to_lower} already replied — cold follow-up refused; answer the "
                "thread with --reply instead")
    # content uniqueness — the same subject or opener to many people is the bulk-mail tell
    udays = int(OUT.get("unique_content_days", 14))
    if udays > 0 and (subject is not None or body is not None):
        cutoff = (now.timestamp() - udays * 86400)
        recent_cold = [r for r in records if r.get("sent") and r.get("mode") in (None, "cold")
                       and float(r.get("epoch") or 0) >= cutoff]
        if subject is not None:
            ns = _norm_subject(subject)
            dup = [r for r in recent_cold if _norm_subject(r.get("subject", "")) == ns]
            if dup:
                reasons.append(f"subject already used for a cold email in the last {udays}d "
                               f"({dup[-1].get('ts', '')[:10]}) — write one specific to this prospect")
        if body is not None:
            h = _body_hash(body)
            dup = [r for r in recent_cold if r.get("body_hash") == h]
            if dup:
                reasons.append(f"opening 200 chars identical to a cold email sent {dup[-1].get('ts', '')[:10]} — "
                               "personalize the opener (their name, their one true detail)")
    # recipient hygiene — public DNS only (this box's resolver lies), real sends
    # only, and only once every cheaper rail has passed (no network for a refusal)
    if real and not recheck and not reasons and OUT.get("recipient_dns_check", True):
        dom = to_lower.split("@")[-1]
        try:
            from lib.dns import domain_accepts_mail
            ok = domain_accepts_mail(dom)
        except Exception:
            ok = None
        if ok is False:
            reasons.append(f"{dom} has no MX/A record on public DNS — this address cannot receive mail (skip it)")
        elif ok is None:
            WARNINGS.append(f"could not verify MX for {dom} via public DNS — allowing")
    # mailbox verification — an SMTP RCPT probe (no message is sent). A rejected
    # mailbox is a guaranteed hard bounce, and hard bounces are what halve the ramp.
    if real and not recheck and not reasons and OUT.get("rcpt_verify", True):
        try:
            import verify_mailbox
            v = verify_mailbox.probe(to_lower)
        except Exception as e:
            v = {"verdict": "UNKNOWN", "detail": f"probe error: {e}"}
        CHOSEN["rcpt"] = v.get("verdict", "UNKNOWN")
        refusal, warning = rcpt_outcome({**v, "address": v.get("address") or to_lower})
        if refusal:
            reasons.append(refusal)
        if warning:
            WARNINGS.append(warning)
    # daily cap — count real cold-like sends today (replies have their own cap)
    if len(today_sends) >= cap:
        reasons.append(f"daily cold budget reached ({len(today_sends)}/{cap} today via {cap_src})")
    return reasons


def opted_out_addresses() -> set:
    """Addresses that replied with a hard_stop_word — imported/read here and by check_replies."""
    try:
        from check_replies import opted_out_addresses as _oo
        return _oo()
    except Exception:
        return set()


def _pace(mb_id: str | None = None):
    """Honor min_minutes_between (+ random jitter) since THIS mailbox's last real
    send of any mode (all mailboxes when mb_id is None). Each mailbox keeps a
    human cadence of its own; the domain's sum is held by domain_max_per_hour."""
    gap = int(OUT.get("min_minutes_between", 0)) * 60
    if gap <= 0:
        return
    jit = int(OUT.get("jitter_minutes_max", 0)) * 60
    gap += random.randint(0, jit) if jit > 0 else 0
    sent = [r for r in _sent_records() if r.get("sent") and r.get("epoch")
            and (mb_id is None or _mb_id(r) == mb_id)]
    if not sent:
        return
    last = max(float(r["epoch"]) for r in sent)
    wait = gap - (time.time() - last)
    if 0 < wait <= gap:
        print(f"(pacing: waiting {int(wait)}s to honor min_minutes_between + jitter for {mb_id or 'the domain'})")
        time.sleep(wait)


def _thread_headers(to_lower: str, in_reply_to: str | None) -> tuple[str, str, str]:
    """Resolve (in_reply_to, references, inbound_subject) for a REPLY send.

    In-Reply-To = the prospect's latest inbound Message-ID (or the explicit
    --in-reply-to). References = our original outbound Message-ID(s) to them +
    the inbound one, so their mail client stacks it into the existing thread.
    """
    inbound_mid, inbound_subject = "", ""
    try:
        from check_replies import latest_inbound
        rec = latest_inbound(to_lower)
        if rec:
            inbound_mid = (rec.get("message_id") or "").strip()
            inbound_subject = rec.get("subject") or ""
            if not inbound_mid:
                # older records only stored key = "addr|Message-ID"
                key = rec.get("key", "")
                if "|" in key:
                    inbound_mid = key.split("|", 1)[1].strip()
    except Exception:
        pass
    irt = (in_reply_to or "").strip() or inbound_mid
    ours = [r.get("message_id", "") for r in _sent_records()
            if r.get("sent") and r.get("to", "").lower() == to_lower and r.get("message_id")]
    chain = [m for m in ours[:1] + [irt] if m]
    # de-dup while preserving order
    seen, refs = set(), []
    for m in chain:
        if m not in seen:
            seen.add(m)
            refs.append(m)
    return irt, " ".join(refs), inbound_subject


def _followup_headers(to_lower: str) -> tuple[str, str, str]:
    """(in_reply_to, references, original_subject) for a FOLLOW-UP: thread onto
    OUR original cold message so the nudge sits under it in their inbox."""
    ours = [r for r in _sent_records()
            if r.get("sent") and r.get("mode") in (None, "cold")
            and r.get("to", "").lower() == to_lower and r.get("message_id")]
    if not ours:
        return "", "", ""
    orig = ours[-1]
    mid = orig["message_id"]
    return mid, mid, orig.get("subject", "")


def _trip_if_reputation(err: str, mailbox: str | None = None):
    """An SMTP-time 5xx shaped like a reputation problem cools the ramp NOW. A
    temporary 4xx from the mail host ("454 4.7.0 Account is temporarily
    unavailable", hey@ 2026-10-26) is a throttle or a lock on ONE account: the
    failed send record rests that mailbox (ramp gate `relay`) and the domain is
    never cooled — one such 454 cost every mailbox 48 hours at cap 2."""
    try:
        import ramp
        if ramp.RELAY_4XX_RE.search(err):
            print(f"⚠️  the mail host answered a temporary 4xx — {mailbox or 'this mailbox'} rests "
                  f"{int(ramp.RAMP.get('relay_hold_hours', 6))}h (ramp gate relay); no domain cool-down")
            return
        if ramp.REPUTATION_RE.search(err) and not ramp.INFRA_RE.search(err):
            tidy = re.sub(r"^\((\d{3}),\s*b?'(.*?)'\)$", r"\1 \2", err.strip())
            st = ramp.trip_cooldown(f"SMTP: {tidy[:140]}", mailbox=mailbox)
            print(f"⚠️  reputation-shaped SMTP rejection — ramp cool-down set (cap {st.get('cap')} until {st.get('until', '')[:16]}Z)")
    except Exception as e:
        print(f"(could not write ramp cool-down: {e})")


def mark_claim(to_addr: str, body: str, slug: str | None = None, subject: str | None = None) -> str:
    """'' unless a message says THEIR logo is on the page in 3D and the page's mark is our seal, or there is none
    (send_queue.mark_claim_problem — the same rail the queue holds a first email with; the answer to a reply is
    where talk of the 3D mark comes up). The page is the one in their client folder: the queue entry for the
    address, else the folder the ledger sent them, else --slug. What the queue or the ledger knows wins: a --slug
    that names another client's folder is refused, so a claim is never checked against somebody else's page. With
    no folder to look in, or when the check itself fails, the claim cannot be checked — and a claim that cannot
    be checked is not sent."""
    try:
        import send_queue
        body = send_queue.with_subject(subject, body)          # a first email's subject is part of what it says
        said = send_queue.mark_talk(body)                      # their logo with the 3D mark, "that's your logo", a seal that turns
    except Exception:
        return ""
    if not said:
        return ""
    try:
        to_lower = normalize_addr(to_addr) or ""
        known = (send_queue.entry_for(to_lower) or {}).get("slug")
        if not known:
            known = next((r["slug"] for r in reversed(_sent_records())
                          if isinstance(r.get("to"), str) and r["to"].lower() == to_lower and r.get("slug")), None)
        if slug and not re.match(r"^[a-z0-9][a-z0-9-]{1,62}$", str(slug)):
            return f"--slug {str(slug)[:40]!r} is not a client folder name (lower-case letters, digits and hyphens)"
        if known and slug and str(slug) != str(known):
            return (f"the message speaks of their logo or the 3D mark (\"{said}\") and --slug {slug} is not the folder on "
                    f"record for {to_lower} ({known}) — a claim is checked against their own page, never another client's")
        slug = known or slug
        if not slug or not re.match(r"^[a-z0-9][a-z0-9-]{1,62}$", str(slug)) or not (send_queue.CLIENTS_DIR / str(slug)).is_dir():
            return (f"the message speaks of their logo or the 3D mark (\"{said}\") and no client folder is on record for "
                    f"{to_lower} to check that against — pass --slug <their 03 - CLIENTS folder>, or take the clause out")
        return send_queue.mark_claim_problem(str(slug), body)
    except Exception as e:
        return (f"the message speaks of their logo or the 3D mark (\"{said}\") and that could not be checked "
                f"({type(e).__name__}) — take the clause out")


def mark_claim_for(to_addr: str, subject: str | None, body: str, slug: str | None, cold: bool) -> str:
    """mark_claim for one send. A first email is read as its reader gets it, subject first. A reply's or a nudge's
    subject is the thread's own unless one was passed by hand: that one is read too, by itself."""
    claim = mark_claim(to_addr, body, slug, subject=subject if cold else None)
    if not claim and subject and not cold:
        claim = mark_claim(to_addr, subject, slug)
    return claim


def send(to_addr: str, subject: str | None, body: str, do_send: bool,
         reply: bool = False, in_reply_to: str | None = None, followup: bool = False,
         mailbox: str | None = None, tier: str | None = None, seed: bool = False,
         client: str | None = None, slug: str | None = None) -> int:
    cold = not reply and not followup and not seed

    reasons = preflight(to_addr, reply=reply, followup=followup,
                        subject=subject if cold else None, body=body, real=do_send,
                        mailbox=mailbox, seed=seed, client=client)
    if not seed:                                         # cold too: a first email sent straight from here skips the queue's rail
        claim = mark_claim_for(to_addr, subject, body, slug or client, cold)
        if claim:
            reasons.append(claim)
    for w in WARNINGS:
        print(f"⚠️  {w}")
    if reasons:
        print("REFUSED — rails not satisfied:")
        for r in reasons:
            print(f"  - {r}")
        return 2
    # rails passed => exactly one valid address; use the normalized form everywhere
    to_addr = normalize_addr(to_addr)
    mb = dict(CHOSEN)
    sender = mb["address"]
    from_name = mb.get("from_name") or OUT.get("from_name", "")
    full_body = body.rstrip() + _footer(reply=reply, mb=mb)
    arm = LAST_ARM.get(to_addr.lower(), "") if cold else ""
    tier_tag = detect_tier(body, tier, arm) if cold else None
    nudge_n = nudge_max = 0
    if followup:
        nudge_n = 1 + sum(1 for r in _sent_records() if r.get("sent") and r.get("mode") == "followup"
                          and (r.get("to") or "").lower() == to_addr.lower())
        nudge_max = max(1, int(((OUT.get("follow_up") or {}).get("max_followups", 1)) or 1))
    if not slug and cold:
        try:
            import send_queue
            ent = send_queue.entry_for(to_addr.lower())
            slug = (ent or {}).get("slug") or None
        except Exception:
            slug = None

    irt = refs = ""
    if reply:
        irt, refs, inbound_subject = _thread_headers(to_addr, in_reply_to)
        if not subject:
            base = (inbound_subject or "your website").strip()
            subject = base if base.lower().startswith("re:") else f"Re: {base}"
    elif followup:
        irt, refs, orig_subject = _followup_headers(to_addr)
        if not irt:
            print("REFUSED — no original cold message on record to thread the follow-up onto.")
            return 2
        if not subject:
            base = (orig_subject or "your website").strip()
            subject = base if base.lower().startswith("re:") else f"Re: {base}"
    if not subject:
        print("REFUSED — cold sends need an explicit --subject.")
        return 2

    mode_tag = "reply" if reply else "followup" if followup else "seed" if seed else "cold"
    list_unsub = f"<mailto:{sender}?subject=STOP>" if (not reply and OUT.get("list_unsubscribe", True) and sender) else ""
    print("=" * 60)
    print(f"Mode:    {'REPLY (live thread)' if reply else f'FOLLOW-UP (nudge {nudge_n} of {nudge_max}, threaded on our original)' if followup else 'SEED (placement probe)' if seed else 'COLD (first touch, tier ' + tier_tag + (f', link-test arm {arm}' if arm else '') + ')'}")
    print(f"To:      {to_addr}")
    print(f"From:    {formataddr((from_name, sender))}  [mailbox {mb['id']}]")
    print(f"Subject: {subject}")
    if irt:
        print(f"Thread:  In-Reply-To {irt}")
    if list_unsub:
        print(f"List-Unsubscribe: {list_unsub}")
    print("-" * 60)
    print(full_body)
    print("=" * 60)

    if not do_send:
        print("DRY-RUN (default). Re-run with --send to actually deliver.")
        return 0

    # Provider-agnostic SMTP. Defaults suit Gmail; override in clawbot.env for
    # Namecheap Private Email (SMTP_HOST=mail.privateemail.com SMTP_PORT=465) or
    # any other provider. SMTP_USER defaults to the From address.
    smtp_pw = MBX.password(mb)
    if not smtp_pw:
        print(f"REFUSED — {mb['password_env']} not set in clawbot.env; mailbox {mb['id']} cannot send.")
        return 3
    host, port, user = MBX.smtp_settings(mb)

    _pace(mb["id"])
    # re-check the volume rails after pacing (another process may have sent meanwhile)
    rcpt = CHOSEN.get("rcpt")
    again = preflight(to_addr, reply=reply, followup=followup, real=True, mailbox=mb["id"], seed=seed, recheck=True,
                      client=client)
    CHOSEN["rcpt"] = rcpt
    if again:
        print("REFUSED after pacing — rails changed while waiting:")
        for r in again:
            print(f"  - {r}")
        return 2

    msg = EmailMessage()
    msg["From"] = formataddr((from_name, sender))
    msg["To"] = to_addr
    msg["Subject"] = subject
    msgid = make_msgid(domain=sender.split("@")[-1] if "@" in sender else None)
    msg["Message-ID"] = msgid
    if irt:
        msg["In-Reply-To"] = irt
    if refs:
        msg["References"] = refs
    if list_unsub:
        msg["List-Unsubscribe"] = list_unsub
    msg.set_content(full_body)

    base_rec = {"ts": now_iso(), "epoch": time.time(), "to": to_addr, "subject": subject,
                "mode": mode_tag, "body_hash": _body_hash(body), "mailbox": mb["id"], "from": sender,
                **({"client": client} if client else {}),
                **({"slug": slug} if slug else {}),
                **({"variant": arm} if arm else {}),             # the link test's arm (lib/experiment.py) — read out by experiment.py
                **({"nudge": nudge_n} if followup else {}),
                "tier": tier_tag, "demo": bool(body and DEMO_LINK_RE.search(body)), "rcpt": CHOSEN.get("rcpt")}
    try:
        ctx = ssl.create_default_context()
        src = _smtp_source()
        # Namecheap's SMTP greeting can take well over 30s at busy hours (two
        # warm-up sends timed out 2026-09-14); a slow greeting is not a failure
        tmo = int(OUT.get("smtp_timeout_seconds", 90))
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=tmo, source_address=src) as s:
                s.login(user, smtp_pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=tmo, source_address=src) as s:
                s.starttls(context=ctx)
                s.login(user, smtp_pw)
                s.send_message(msg)
    except Exception as e:
        err = str(e)
        append_jsonl(SENT_LOG, {**base_rec, "sent": False, "error": err[:500]})
        print(f"SEND FAILED: {err}")
        _trip_if_reputation(err, mb["id"])
        return 4

    append_jsonl(SENT_LOG, {**base_rec, "message_id": msgid, "in_reply_to": irt or None, "sent": True})
    print(f"SENT to {to_addr} from {mb['id']}" + (" (threaded reply)" if reply else " (follow-up nudge)" if followup else " (seed)" if seed else f" ({tier_tag}-tier cold)"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", required=True)
    ap.add_argument("--subject", help="required for cold; defaults to Re: <subject> with --reply / --followup")
    ap.add_argument("--body", help="inline body text")
    ap.add_argument("--body-file", help="path to a file with the body text")
    ap.add_argument("--reply", action="store_true",
                    help="answer a live thread (recipient must have replied to us)")
    ap.add_argument("--followup", action="store_true",
                    help="a nudge (N of follow_up.max_followups) to a cold-emailed non-replier (eligibility via ramp.py)")
    ap.add_argument("--in-reply-to",
                    help="explicit inbound Message-ID to thread onto (reply mode; default: latest logged reply)")
    ap.add_argument("--from", dest="mailbox", metavar="ID",
                    help="mailbox id from outreach.mailboxes (cold only; threads stay on their own mailbox)")
    ap.add_argument("--tier", choices=["demo", "audit"],
                    help="cold tier (default: demo if the body carries a demo link, else audit)")
    ap.add_argument("--seed", action="store_true",
                    help="placement probe to an inbox you own (seed_probe.py) — no budget, no dedup")
    ap.add_argument("--client-delivery", dest="client", metavar="SLUG",
                    help="a delivery email to a client (a LIVE payment recorded for this 03 - CLIENTS slug, or — under "
                         "closing.pay_when_live — a site deployed for them and not released): the per-address daily cap "
                         "is the client one; every other rail still applies")
    ap.add_argument("--slug", help="the client folder under 03 - CLIENTS this send is for (recorded in the ledger; "
                                   "a queued send takes it from the queue entry)")
    ap.add_argument("--send", action="store_true", help="actually deliver (default is dry-run)")
    args = ap.parse_args()
    if not args.body and not args.body_file:
        print("need --body or --body-file")
        return 1
    if args.reply and args.followup:
        print("--reply and --followup are mutually exclusive")
        return 1
    if not args.reply and not args.followup and not args.subject:
        print("cold sends need --subject")
        return 1
    if args.seed and (args.reply or args.followup):
        print("--seed cannot be combined with --reply/--followup")
        return 1
    body = args.body if args.body else Path(args.body_file).read_text()
    return send(args.to, args.subject, body, args.send,
                reply=args.reply, in_reply_to=args.in_reply_to, followup=args.followup,
                mailbox=args.mailbox, tier=args.tier, seed=args.seed, client=args.client, slug=args.slug)


if __name__ == "__main__":
    sys.exit(main())
