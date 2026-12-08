#!/usr/bin/env python3
"""Notice when a client actually PAID — so delivery starts without the owner.

prepare_payment.py makes one-time Stripe Payment Links. Stripe records every
payment made through a link as a Checkout Session on that link. This polls
those sessions — READ-ONLY: it lists, it never charges or refunds — and
records each paid link exactly once in agents/state/payments_events.jsonl.
The reply gate runs it every 30 minutes and launches the reply mission when a
LIVE payment is waiting to be acted on (finish the site, put it on their
domain — REPLY_MISSION.md "Delivery"). TEST-mode payments are recorded and
shown but never counted for the gate, so a sandbox click can't start a real
delivery.

  python3 agents/check_payments.py                    # poll Stripe; one PAID line per new payment
  python3 agents/check_payments.py --pending          # JSON per paid link the mission has not handled yet
  python3 agents/check_payments.py --pending --count  # LIVE payments waiting (the gate uses this)
  python3 agents/check_payments.py --mark <link_id> handled|nipbiz|noticed|released
  python3 agents/check_payments.py --void "<client name or link id>"   # a link that was never real money: out of links-out / nudges / polling
  python3 agents/check_payments.py --unpaid-live          # JSON list: every client whose site is up and nothing is paid
  python3 agents/check_payments.py --unpaid-live --count  # one integer (the pay-when-live cap reads it)
  python3 agents/check_payments.py --status

Pay when live (closing.pay_when_live): the site goes onto their domain first,
and the you're-live note carries ONE link for the price (prepare_payment.py
--after-live). From that link, `--pending` offers at most, in this order:
  nudge_payment  one polite nudge after closing.balance_nudge_days (a balance
                 link of the old order keeps its own name: nudge_balance)
  unpaid_notice  nothing paid closing.unpaid_notice_days after the link: the
                 ONE notice — their domain's old records, and the date the site
                 leaves our hosting (closing.unpaid_release_days later). Never
                 on the same day as the nudge; if the nudge never went out, the
                 notice is the first and only ask. `--mark <link_id> noticed`.
  release_due    that date has come and nothing is paid: the mission runs
                 `launch_site.py --release <slug>`, then `--mark <link_id> released`.
                 No email; the deal ends.
Every one of them waits for a Stripe poll that reached Stripe recently and for
weekday business hours, and never goes to someone who opted out, is held, or
is waiting on an answer from us. A client with ANY payment on file is never
sent the notice and never released. Explanations go to stderr only.

A link is polled until it is paid or marked — Payment Links never expire on
their own, so nothing is ever dropped from the watch (a released link too: a
payment on it is money, and is reported as such). No-op without
STRIPE_SECRET_KEY. Never prints the key, a card, or a customer's email —
only the client name, the amount, the stage and the link id.
"""
from __future__ import annotations
import argparse
import json
import os
import pathlib
import re
import sys
from datetime import date, datetime, timedelta, timezone

import requests

from lib.config import CFG
from lib.state import STATE_DIR, append_jsonl, now_iso
from prepare_payment import PAY_LOG, STRIPE_API

EVENTS = STATE_DIR / "payments_events.jsonl"
MAX_PAGES = 5
CLOSING = CFG.get("closing", {}) or {}


def _rows(path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def prepared() -> list[dict]:
    return _rows(PAY_LOG)


def events() -> list[dict]:
    return _rows(EVENTS)


def _iso(unix) -> str:
    try:
        return datetime.fromtimestamp(int(unix), tz=timezone.utc).isoformat()
    except Exception:
        return ""


class StripeAuthError(Exception):
    pass


class StripeNotFound(Exception):
    """This key cannot see that link — ever. Stripe answers 404, or 400 with
    resource_missing, when a link was created under a different account or key
    (a rotated key, a test link polled with a live key). Retrying it every 30
    minutes forever is noise, so it is recorded once and dropped from the watch."""


def _err_code(r) -> str:
    try:
        return str(((r.json() or {}).get("error") or {}).get("code") or "")
    except Exception:
        return ""


def stripe_get(path: str, key: str, params: dict) -> dict:
    """Read-only Stripe call (monkeypatched by tests)."""
    r = requests.get(f"{STRIPE_API}/{path}", auth=(key, ""), params=params, timeout=30)
    if r.status_code in (401, 403):
        raise StripeAuthError(str(r.status_code))
    # a link this key cannot see is 404, or 400/resource_missing ("No such
    # payment link") — both are permanent, not a blip to retry every gate
    if r.status_code == 404 or (r.status_code == 400 and _err_code(r) == "resource_missing"):
        raise StripeNotFound(f"{params.get('payment_link') or path}: HTTP {r.status_code} resource_missing")
    r.raise_for_status()
    return r.json()


def paid_sessions(link_id: str, key: str) -> list[dict]:
    """Completed sessions on the link (Stripe lists newest first; a one-time
    link has at most one, but paginate anyway)."""
    out, params = [], {"payment_link": link_id, "status": "complete", "limit": 20}
    for _ in range(MAX_PAGES):
        j = stripe_get("checkout/sessions", key, params)
        data = j.get("data") or []
        out += [s for s in data if s.get("payment_status") == "paid" and s.get("status") == "complete"]
        if not j.get("has_more") or not data:
            break
        params = {**params, "starting_after": data[-1].get("id")}
    return out


def poll(key: str, notify: bool = True) -> list[dict]:
    """Record every newly paid link once; returns the new PAID events."""
    known = {e.get("link_id") for e in events() if e.get("event") in ("paid", "unwatchable")}
    voided = voided_links()       # still watched: a voided link stays live on Stripe, and money paid on it is money
    released = released_links()   # the same for a link whose site was released for non-payment
    new = []
    reached_stripe = False
    for p in prepared():
        lid = p.get("link_id")
        if not lid or lid in known:
            continue
        try:
            sessions = paid_sessions(lid, key)
        except StripeAuthError as e:
            print(f"PAYMENTS_ERROR=auth (Stripe rejected the key: HTTP {e} — rotated, revoked or the wrong mode; "
                  f"nothing is being watched until clawbot.env is fixed)")
            break
        except StripeNotFound as e:
            append_jsonl(EVENTS, {"ts": now_iso(), "event": "unwatchable", "link_id": lid,
                                  "client": p.get("client", ""), "stage": p.get("stage") or "full",
                                  "amount": p.get("amount", ""), "reason": str(e)[:200]})
            known.add(lid)
            print(f"PAYMENTS_UNWATCHABLE link={lid} client={p.get('client', '')!r} — this Stripe key cannot see "
                  f"that link (made under a different account or key mode). Recorded once and dropped from the "
                  f"watch; if that client still owes money, make a fresh link with prepare_payment.py")
            continue
        except Exception as e:
            print(f"[stripe] {lid}: {type(e).__name__} — retried next gate")
            continue
        reached_stripe = True
        if not sessions:
            continue
        s = sessions[0]
        rec = {"ts": now_iso(), "event": "paid", "link_id": lid, "client": p.get("client", ""),
               "slug": p.get("slug", ""), "stage": p.get("stage") or "full",
               "description": p.get("description", ""),
               "amount": round((s.get("amount_total") or 0) / 100, 2), "session_id": s.get("id", ""),
               "paid_at": now_iso(), "session_created": _iso(s.get("created")), "mode": p.get("mode", ""),
               **({"voided": True} if lid in voided else {}),
               # a pay-when-live link is paid for a site that already works on their domain: the
               # mission thanks them, it does not start a build (REPLY_MISSION "Delivery")
               **({"after_live": True} if p.get("after_live") is True else {}),
               **({"released": True} if lid in released else {})}
        # a monthly-care sign-up is a subscription: keep the customer and
        # subscription ids so the portal link (cancel / change card) can be
        # minted later without hunting through the Stripe dashboard
        for k in ("customer", "subscription"):
            v = s.get(k)
            if isinstance(v, dict):
                v = v.get("id")
            if isinstance(v, str) and v:
                rec[k] = v
        append_jsonl(EVENTS, rec)
        known.add(lid)
        new.append(rec)
        print(f"PAID client={rec['client']!r} amount=${rec['amount']:.2f} stage={rec['stage']} link={lid}"
              + (" [TEST MODE — not counted for delivery]" if rec.get("mode") != "LIVE" else ""))
    if reached_stripe or not prepared():
        record_poll_ok()
    if new and notify:
        try:
            from notify import send as _notify
            for rec in new:
                test = "" if rec.get("mode") == "LIVE" else " [TEST]"
                if rec.get("stage") == "balance":
                    body = "Balance received — the thank-you note goes out within 30 minutes."
                elif rec.get("stage") == "care":
                    body = (f"Monthly care started — ${rec['amount']:.0f}/mo, billed by Stripe from today until "
                            f"they cancel. The welcome note goes out within 30 minutes; no site work is owed.")
                elif rec.get("after_live"):
                    body = ("Paid in full for a site that is already live on their domain — the thank-you note goes "
                            "out within 30 minutes; no site work is owed.")
                else:
                    body = (f"{rec.get('description') or 'web design'} — the delivery mission starts within 30 minutes "
                            f"(finish the site, put it on their domain, email the DNS records).")
                if rec.get("voided"):
                    body = "Paid on a link that had been VOIDED (a key test / withdrawn quote) — the delivery mission stops and reports it; decide what they bought. " + body
                if rec.get("released"):
                    body = ("Paid on a link whose site had been RELEASED for non-payment — their domain is no longer "
                            "on our hosting. The delivery mission stops and reports it; a re-launch is launch_site.py "
                            "--deploy again (it reopens now that a payment is on file).")
                if test:
                    body = "Sandbox payment — recorded, NOT delivered on. " + body
                _notify(f"💵 PAID{test} — {rec['client']} ${rec['amount']:.0f}", body)
        except Exception as e:
            print(f"[notify] skipped: {type(e).__name__}")
    return new


def _age_days(ts: str) -> float:
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return 0.0


CLIENTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "03 - CLIENTS"
ADDR_RE = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}")


def _sent_rows() -> list[dict]:
    from lib.state import STATE_DIR as _SD
    return _rows(_SD / "outreach_sent.jsonl")


def client_address(slug: str) -> str:
    """The address we deliver to for this client.

    First choice is a delivery email tagged with this client (send_email
    --client-delivery records `client`). Older clients were delivered to
    before that flag existed, and returning "" for them would hold their
    balance nudge forever — the exact silence this whole path exists to end.
    So the fallback reads the addresses written in their own client folder and
    keeps only ones we have held a REPLY-mode conversation with — a paying
    client has written to us and been answered, while a competitor named in a
    research note has, at most, been cold-emailed. Requiring both the folder
    and a live thread is what stops a balance nudge going to the wrong person."""
    sent = _sent_rows()
    for r in reversed(sent):
        if r.get("client") == slug and r.get("sent") and r.get("to"):
            return str(r["to"]).lower()
    d = CLIENTS_DIR / slug
    if not d.is_dir():
        return ""
    in_folder = set()
    for f in sorted(d.glob("*")):
        if f.suffix.lower() not in (".md", ".txt") or not f.is_file():
            continue
        try:
            in_folder |= set(ADDR_RE.findall(f.read_text(errors="replace").lower()))
        except Exception:
            continue
    if not in_folder:
        return ""
    ours = set()
    try:
        from lib import mailboxes as _M
        ours = {m["address"].lower() for m in _M.mailboxes()}
    except Exception:
        pass
    for r in reversed(sent):
        to = str(r.get("to") or "").lower()
        if r.get("sent") and r.get("mode") == "reply" and to in in_folder and to not in ours:
            return to
    return ""


def waiting_on_us(slug: str):
    """True when this client has written to us and has not been answered yet.
    True / False / None, where None means it could not be determined.

    A money nudge must never cross an unanswered email from the same person:
    asking for the balance while their question sits unanswered is how a happy
    client stops being one. When the answer is unknown the nudge is HELD — a
    late nudge is recoverable, a crossed one is not."""
    addr = client_address(slug)
    if not addr:
        return None
    try:
        from check_replies import pending_replies
        for r in pending_replies():
            if addr in ((r.get("from") or "").lower(), (r.get("prospect") or "").lower()):
                return True
        return False
    except Exception:
        return None


def balance_links() -> list[dict]:
    """Every LIVE balance link still unpaid, whatever its age."""
    done = {e.get("link_id") for e in events() if e.get("event") in ("paid", "unwatchable", "nipbiz", "void")}
    out = []
    for p in prepared():
        lid = p.get("link_id")
        if not lid or lid in done or p.get("mode") != "LIVE" or (p.get("stage") or "full") != "balance":
            continue
        out.append({**p, "age_days": _age_days(p.get("ts", ""))})
    return out


# ── pay when live: the links the machine may still ask about ─────────────────
NOTICE_GAP_HOURS = 24      # the notice never lands within a day of the nudge ("never both on one day")
RELEASE_RETRY_HOURS = 24   # a release Vercel refused is tried again the next day, not every 30 minutes
RELEASE_MAX_TRIES = 3      # ...and after three refusals it is the owner's (the gate must never spin on it)


def _ts(ts: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _pacific_today() -> date:
    """The calendar day in California, where the owner and his clients are. A date written in an email ("the
    site stays up until Nov 25") must never arrive early on a UTC clock: Nov 25 00:00 UTC is still the
    afternoon of the 24th there. Without the zone database, UTC-8 — never earlier than the real date."""
    now = datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    except Exception:
        return (now - timedelta(hours=8)).date()


def _days(key: str, default: float) -> float:
    try:
        return float(CLOSING.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def unpaid_cap() -> int:
    """closing.max_unpaid_live — sites up with nothing paid, at once. A value that is not a number reads as 0:
    every new yes then pays half first, which is the old order and costs nobody anything."""
    try:
        return max(0, int(CLOSING.get("max_unpaid_live", 3)))
    except (TypeError, ValueError):
        return 0


def pay_when_live() -> bool:
    """Only a plain true turns the notice and the release on: a typo or a missing key leaves every client's
    site up and every after-live link down to its one nudge — the outcome that costs nobody anything."""
    return CLOSING.get("pay_when_live") is True


def release_date(from_day: date | None = None) -> str:
    """The day the site leaves our hosting, if a notice went out today (closing.unpaid_release_days later)."""
    return ((from_day or _pacific_today()) + timedelta(days=int(round(_days("unpaid_release_days", 7))))).isoformat()


def paid_slugs(live_only: bool = False) -> set:
    """Every client with ANY paid event — any stage, any mode, a voided or released link included. The one
    question behind "a paid client is never noticed and never released": money of any kind on file means a
    person decides, not this machine. A paid event without a slug (an old row) is matched by its link.
    live_only: real money only (a paying client, for the review ask)."""
    by_link = {p.get("link_id"): p.get("slug") for p in prepared() if p.get("link_id")}
    out = set()
    for e in events():
        if e.get("event") == "paid" and (not live_only or e.get("mode") == "LIVE"):
            s = e.get("slug") or by_link.get(e.get("link_id")) or ""
            if s:
                out.add(str(s))
    return out


def released_links() -> set:
    return {e.get("link_id") for e in events() if e.get("event") == "released"}


def chase_links() -> list[dict]:
    """Every LIVE link the machine may still ask about: a balance link (the old order's second half) and a
    pay-when-live link (prepare_payment.py --after-live), unpaid and not void, unwatchable or released.
    Each carries its age and what has already been said about it — nipbiz_at, noticed_at, release_on."""
    ev = events()
    closed = {e.get("link_id") for e in ev if e.get("event") in ("paid", "unwatchable", "void", "released")}
    nipbiz, last_nipbiz, noticed = {}, {}, {}
    for e in ev:
        lid = e.get("link_id")
        if e.get("event") == "nipbiz" and lid:
            nipbiz.setdefault(lid, e.get("ts", ""))
            # the latest money mention (the mission marks nipbiz again when an answer names the link): the
            # notice's "never two money emails on one day" gap is measured from it
            last_nipbiz[lid] = max(last_nipbiz.get(lid, ""), str(e.get("ts", "")))
        elif e.get("event") == "noticed" and lid:
            noticed.setdefault(lid, e)          # the first notice is the one the client read: its date stands
    out = []
    for p in prepared():
        lid = p.get("link_id")
        if not lid or lid in closed or p.get("mode") != "LIVE":
            continue
        stage = p.get("stage") or "full"
        after = p.get("after_live") is True
        if stage != "balance" and not (after and stage == "full"):
            continue
        n = noticed.get(lid) or {}
        out.append({**p, "stage": stage, "after_live": after, "age_days": _age_days(p.get("ts", "")),
                    "nipbiz_at": nipbiz.get(lid, ""), "last_nipbiz_at": last_nipbiz.get(lid, ""),
                    "noticed_at": n.get("ts", ""),
                    "release_on": str(n.get("release_on") or "")})
    return out


def _ripe(link: dict, paid: set, today: date) -> str:
    """What this link is ripe for by its dates alone — release_due / unpaid_notice / nudge / ''. The guards
    (poll, hours, opt-outs, a thread waiting on us) come after, in owed()."""
    if link["noticed_at"]:
        try:
            return "release_due" if date.fromisoformat(link["release_on"]) <= today else ""
        except ValueError:
            return ""                           # a notice with no readable date is never acted on
    if (link["after_live"] and pay_when_live() and link.get("slug", "") not in paid
            and link["age_days"] >= _days("unpaid_notice_days", 14)):
        return "unpaid_notice"                  # nipbiz or not: if the nudge never went out, this is the only ask
    if not link["nipbiz_at"] and link["age_days"] >= _days("balance_nudge_days", 3):
        return "nudge"
    return ""


def _launches():
    """launch_site.launches(), or None when it cannot be read (then nothing that leans on it is released)."""
    try:
        import launch_site
        return launch_site.launches()
    except Exception as e:
        print(f"[unpaid] cannot read the launch state ({type(e).__name__})", file=sys.stderr)
        return None


def _launch_events(slug: str) -> list[dict]:
    try:
        import launch_site
        return [e for e in launch_site.events() if e.get("slug") == slug]
    except Exception:
        return []


def _old_records(slug: str):
    try:
        import launch_site
        return launch_site.old_records(slug)
    except Exception:
        return None


def replied_since(slug: str, since: str):
    """True / False / None — has this client written to us after <since>? None = cannot tell.

    A client who answered the unpaid notice ("paying Friday", "please don't take it down") is a person to
    talk to, not a date to act on: their release is held for the owner from then on."""
    addr = client_address(slug)
    t0 = _ts(since)
    if not addr or not t0:
        return None
    try:
        from check_replies import REPLIES_LOG
    except Exception:
        return None
    for r in _rows(REPLIES_LOG):
        t = _ts(r.get("ts", ""))
        if t and t > t0 and addr in ((r.get("from") or "").lower(), (r.get("prospect") or "").lower()):
            return True
    return False


def release_ready(slug: str) -> tuple[bool, str]:
    """(True, '') when launch_site.py --release may detach this client's domain, else (False, why).

    The hard facts only, so a stray --release can never take a site down: no payment of any kind on file, a
    Stripe poll that reached Stripe recently (a revoked key looks exactly like "unpaid"), pay_when_live on, and
    a notice sent on one of their after-live links whose release date has come (California's calendar)."""
    if slug in paid_slugs():
        return False, f"a payment for {slug} is on file — a paid client is never released"
    if polling_healthy() is not True:
        return False, "no Stripe poll has succeeded recently, so 'unpaid' cannot be trusted"
    if not pay_when_live():
        return False, "closing.pay_when_live is off — no site is released while it is"
    today = _pacific_today()
    ev = events()
    dead = {e.get("link_id") for e in ev if e.get("event") in ("void", "unwatchable")}   # the owner withdrew it
    noticed = [e for e in ev if e.get("event") == "noticed" and e.get("slug") == slug and e.get("link_id") not in dead]
    if not noticed:
        return False, f"{slug} was never sent the unpaid notice — a site is only released on the date that notice gave"
    on = str(noticed[0].get("release_on") or "")
    try:
        if date.fromisoformat(on) > today:
            return False, f"the notice gave {on} as the release date; today is {today.isoformat()} in California"
    except ValueError:
        return False, f"the notice on file has no readable release date ({on!r})"
    return True, ""


POLL_STATE = STATE_DIR / "payments_poll.json"


def record_poll_ok() -> None:
    from lib.state import write_json
    try:
        write_json(POLL_STATE, {"last_ok": now_iso()})
    except Exception:
        pass


def polling_healthy():
    """True / False / None — did a Stripe poll succeed recently?

    `unpaid` here means "no paid event on file", which is also what a revoked
    key, a dropped STRIPE_SECRET_KEY or a dead network look like. Chasing a
    client who already paid is the worst email this machine could send, so a
    nudge is only ever released on top of a poll that actually reached Stripe."""
    from lib.state import read_json
    st = read_json(POLL_STATE, None)
    if not isinstance(st, dict) or not st.get("last_ok"):
        return None
    return _age_days(st["last_ok"]) * 24 <= float(CLOSING.get("poll_max_age_hours", 2))


def in_business_hours():
    """True / False / None — is this a reasonable hour to ask a client for money?

    A reply is exempt from the send window because answering a live question
    promptly is good service. A balance nudge is not a reply: it is an
    outbound money ask, and one that lands at 3am reads like a machine and
    cheapens the relationship the work just earned. So it waits for the same
    weekday business window cold sends use (outreach.send_window_utc)."""
    try:
        from send_email import _in_send_window
        ok, _label = _in_send_window(datetime.now(timezone.utc))
        return bool(ok)
    except Exception:
        return None


def owed() -> list[dict]:
    """The money questions ripe right now, one row per client at most:

      nudge_balance  a balance link (the old order's second half) unpaid after closing.balance_nudge_days
      nudge_payment  the same ONE nudge for a pay-when-live link (prepare_payment.py --after-live)
      unpaid_notice  a pay-when-live link with nothing paid closing.unpaid_notice_days after it went out:
                     the ONE notice, with the release date and their domain's old records
      release_due    the date that notice gave has come and nothing is paid: launch_site.py --release

    The site is live, the you're-live note carried the link, and nothing ever looked again — a finished job
    can sit unpaid forever in silence. One polite nudge per client, then (pay when live only) one notice;
    never a dunning loop, never a new price. Every row waits for a Stripe poll that actually reached Stripe
    and for weekday business hours, and never goes to someone who opted out, is held, or is waiting on an
    answer from us. A client with ANY payment on file is never noticed and never released."""
    today = _pacific_today()
    paid = paid_slugs()
    ripe = [(lk, k) for lk in chase_links() for k in [_ripe(lk, paid, today)] if k]
    if not ripe:
        return []
    healthy = polling_healthy()
    if healthy is not True:
        print(f"[balance] {len(ripe)} money row(s) ripe — holding: no Stripe poll has succeeded "
              f"recently, so 'unpaid' cannot be trusted and a paid client must never be chased "
              f"(check STRIPE_SECRET_KEY in clawbot.env)", file=sys.stderr)
        return []
    hours = in_business_hours()
    if hours is not True:
        print(f"[balance] {len(ripe)} money row(s) ripe — "
              + ("waiting for weekday business hours; a money ask at 3am reads like a machine"
                 if hours is False else "cannot read the send window, so not sending a money ask blind"),
              file=sys.stderr)
        return []
    ev = events()
    # ONE nudge per CLIENT, not per link: two balance links for the same person
    # would otherwise be two separate chases — and one notice per client, ever
    nipbiz_clients = {e.get("slug") for e in ev if e.get("event") == "nipbiz" and e.get("slug")}
    noticed_clients = {e.get("slug") for e in ev if e.get("event") == "noticed" and e.get("slug")}
    try:
        from check_replies import opted_out_addresses, held_addresses
        quiet = opted_out_addresses() | held_addresses()
    except Exception:
        quiet = None
    ls = None
    if any(k in ("unpaid_notice", "release_due") for _, k in ripe):
        ls = _launches()
    out, seen = [], set()
    # the most advanced step first, and one row per client per run: a release, a notice or a nudge, never two
    order = {"release_due": 0, "unpaid_notice": 1, "nudge": 2}
    for p, kind in sorted(ripe, key=lambda x: order[x[1]]):
        age = p["age_days"]
        slug = p.get("slug", "")
        who = repr(p.get("client") or slug)
        if slug in seen:
            continue
        if kind == "nudge" and slug in nipbiz_clients:
            continue                     # they have had their one nudge on another link
        if kind == "unpaid_notice" and slug in noticed_clients:
            continue                     # one notice per client: its date is the one that stands
        addr = client_address(slug)
        if quiet is None:
            print(f"[balance] {who} — cannot read the opt-out list, holding the {kind}", file=sys.stderr)
            continue
        if addr and addr in quiet:
            # pending_replies() drops opted-out and held people, so without this
            # they read as "not waiting on us", the row is released, send_email
            # refuses it, --mark never runs, and the row relaunches the reply
            # mission every 30 minutes forever. A release is held too: a client
            # who stopped hearing from us is never taken down by a date.
            print(f"[balance] {who} owes ${p.get('amount', '?')} but has opted out or is held for the owner — "
                  f"no {kind.replace('_', ' ')} will ever be sent or acted on; this one is his to collect "
                  f"(check_payments.py --unpaid-live lists it)", file=sys.stderr)
            continue
        hold = waiting_on_us(slug)
        if hold is not False:
            # stderr, never stdout: `--pending --count` is parsed as an integer by
            # the cron gate, and one stray line there silently zeroes the count
            print(f"[balance] {who} owes ${p.get('amount', '?')} after {age:.1f}d — "
                  + (f"holding the {kind.replace('_', ' ')}: they are waiting on an answer from us"
                     + (", and that answer comes before any date is acted on" if kind == "release_due"
                        else ", so the reply mission folds the money into that answer instead") if hold
                     else f"holding the {kind.replace('_', ' ')}: cannot tell whether they are waiting on us, and "
                          f"a crossed email costs more than the delay"), file=sys.stderr)
            continue
        base = {"link_id": p["link_id"], "client": p.get("client", ""), "slug": slug,
                "amount": p.get("amount", ""), "url": p.get("url", ""),
                "days_unpaid": round(age, 1), "since": p.get("ts", "")}
        if kind == "nudge":
            out.append({"action": "nudge_balance" if p["stage"] == "balance" else "nudge_payment", **base})
            seen.add(slug)
            continue
        if ls is None:
            print(f"[balance] {who} — {kind.replace('_', ' ')} held: the launch state cannot be read",
                  file=sys.stderr)
            continue
        st = ls.get(slug)
        if kind == "unpaid_notice":
            last_s = p.get("last_nipbiz_at") or p.get("nipbiz_at") or ""
            last_nudge = _ts(last_s)
            if last_nudge and (datetime.now(timezone.utc) - last_nudge).total_seconds() < NOTICE_GAP_HOURS * 3600:
                print(f"[balance] {who} — the unpaid notice waits a day: the last money mention went out "
                      f"{last_s[:16]}, and two money emails never land on one day", file=sys.stderr)
                continue
            if not st or st.get("stage") not in ("live", "announced") or not st.get("domain"):
                print(f"[balance] {who} — unpaid notice held: their launch is "
                      f"{(st or {}).get('stage') or 'not on file'}, not live on a domain; a notice that names a "
                      f"release date only makes sense for a site that is up. the owner's to look at",
                      file=sys.stderr)
                continue
            rec = _old_records(slug)
            lines = []
            try:
                import launch_site
                lines = launch_site.old_records_lines(rec)
            except Exception:
                lines = []
            row = {"action": "unpaid_notice", **base, "domain": st.get("domain"), "nipbiz": bool(p.get("nipbiz_at")),
                   "release_on": release_date(today), "old_records": rec, "old_records_lines": lines}
            if not lines:
                row["old_records_note"] = ("their domain's records from before the launch are not on file — say so "
                                           "plainly and never invent values: the company that hosted the old site, or "
                                           "the registrar's DNS page history, has them")
            elif not (rec or {}).get("apex") or not (rec or {}).get("www"):
                row["old_records_note"] = ("only part of the old records is on file (the lines given) — say the "
                                           "other is unknown rather than guess it")
            out.append(row)
            seen.add(slug)
            continue
        # release_due
        if slug in paid:
            print(f"[balance] {who} — a payment is on file (on another link), so this site is never released; the "
                  f"notice's date does nothing. the owner's to settle what is still open", file=sys.stderr)
            continue
        if not pay_when_live():
            print(f"[balance] {who} — release date {p['release_on']} has come, but closing.pay_when_live is off: "
                  f"nothing is released while it is; the owner's to decide", file=sys.stderr)
            continue
        if not st or st.get("stage") == "abandoned" or not st.get("domain"):
            print(f"[balance] {who} — release held: the launch is {(st or {}).get('stage') or 'not on file'}; "
                  f"the owner's to look at", file=sys.stderr)
            continue
        answered = replied_since(slug, p["noticed_at"])
        if answered is not False:
            print(f"[balance] {who} — release held: "
                  + ("they wrote to us after the notice, and an answer to it is a person to talk to, not a date to "
                     "act on" if answered else "cannot tell whether they wrote back after the notice")
                  + " — Your Name's to decide (launch_site.py --release by hand, or leave it up)", file=sys.stderr)
            continue
        # failures since this notice: a refused DELETE is retried once a day, three times, then it is a person's
        t_notice = _ts(p["noticed_at"])
        fails = [e for e in _launch_events(slug) if e.get("event") == "release_failed"
                 and t_notice and (_ts(e.get("ts", "")) or t_notice) >= t_notice]
        if len(fails) >= RELEASE_MAX_TRIES:
            print(f"[balance] {who} — the release failed {len(fails)} times (see launch_site.py --status); "
                  f"the owner's to finish by hand", file=sys.stderr)
            continue
        if fails and _age_days(fails[-1].get("ts", "")) * 24 < RELEASE_RETRY_HOURS:
            print(f"[balance] {who} — the release failed {fails[-1].get('ts', '')[:16]}; tried again tomorrow",
                  file=sys.stderr)
            continue
        out.append({"action": "release_due", **base, "domain": st.get("domain"), "release_on": p["release_on"],
                    "noticed_at": p["noticed_at"],
                    "next": f"python3 agents/launch_site.py --release {slug}, then "
                            f"python3 agents/check_payments.py --mark {p['link_id']} released (no email)"})
        seen.add(slug)
    return out


def pending(live_only: bool = False) -> list[dict]:
    handled = {e.get("link_id") for e in events() if e.get("event") == "handled"}
    rows = [e for e in events() if e.get("event") == "paid" and e.get("link_id") not in handled]
    if live_only:
        rows = [e for e in rows if e.get("mode") == "LIVE"]
    return rows


def voided_links() -> set:
    return {e.get("link_id") for e in events() if e.get("event") == "void"}


# launch_site.py stages where the site is on our hosting ("deployed or later"); released / abandoned end it
LAUNCHED = ("deployed", "attach_failed", "attached", "emailed", "live", "announced")


def unpaid_live() -> list[dict]:
    """One row per client whose site is up on our hosting with NOTHING paid — the work the pay-when-live cap
    (closing.max_unpaid_live) keeps small: every launch deployed or later (not released, not abandoned) for a
    client with no paid event of any stage, plus every LIVE pay-when-live link still unpaid. Each row says how
    long since the deploy and since the link. Raises when the launch state cannot be read — the caller decides
    what that means (the count fails closed)."""
    import launch_site
    ls = launch_site.launches()
    paid = paid_slugs()
    rows: dict[str, dict] = {}

    def base(slug: str, st: dict) -> dict:
        dep = st.get("deployed_at") or st.get("attached_at") or st.get("updated") or ""
        return {"slug": slug, "client": st.get("business") or slug, "domain": st.get("domain") or "",
                "launch_stage": st.get("stage") or "", "deployed_at": dep,
                "days_since_deploy": round(_age_days(dep), 1) if dep else None,
                "link_id": "", "link_stage": "", "amount": "", "link_at": "", "days_since_link": None,
                "nipbiz": False, "noticed": False, "release_on": ""}
    for slug, st in ls.items():
        if st.get("stage") in LAUNCHED and slug not in paid:
            rows[slug] = base(slug, st)
    for lk in chase_links():
        if not lk["after_live"]:
            continue
        slug = lk.get("slug") or ""
        if slug in paid:
            continue                     # half paid (two halves): not unpaid work, and never noticed or released
        st = ls.get(slug) or {}
        if st.get("stage") in getattr(launch_site, "TERMINALS", ("abandoned", "released")):
            continue                     # the deal ended: released for non-payment, or closed by hand
        r = rows.setdefault(slug, {**base(slug, st), "client": lk.get("client") or st.get("business") or slug})
        r.update({"link_id": lk["link_id"], "link_stage": lk["stage"], "amount": lk.get("amount", ""),
                  "link_at": lk.get("ts", ""), "days_since_link": round(lk["age_days"], 1),
                  "nipbiz": bool(lk["nipbiz_at"]), "noticed": bool(lk["noticed_at"]), "release_on": lk["release_on"]})
    # the people the machine will never write to about it: the owner's list, said in the row itself
    try:
        from check_replies import opted_out_addresses, held_addresses
        quiet = opted_out_addresses() | held_addresses()
        for r in rows.values():
            addr = client_address(r["slug"])
            if addr and addr in quiet:
                r["owner"] = "opted out or held — the machine sends them nothing about it; his to handle"
    except Exception:
        pass
    return sorted(rows.values(), key=lambda r: (-(r["days_since_deploy"] or 0), r["slug"]))


def unpaid_live_count() -> tuple[int, bool]:
    """(count, known). When the state cannot be read the count is reported AT the cap
    (closing.max_unpaid_live), so the mission falls back to the old order — half up front — instead of
    stacking unpaid work on a number nobody could read."""
    try:
        return len(unpaid_live()), True
    except Exception as e:
        print(f"[unpaid-live] cannot read the launch state ({type(e).__name__}: {e}) — reporting the cap "
              f"so the old order (half to start) is used", file=sys.stderr)
        return unpaid_cap(), False


def _find_link(ref: str) -> dict | None:
    """A prepared link by its id, or by its client name (case-insensitive, must
    be unique among the unpaid ones) — a phone knows the name, not the id."""
    rows = prepared()
    hit = next((r for r in rows if r.get("link_id") == ref), None)
    if hit:
        return hit
    gone = {e.get("link_id") for e in events() if e.get("event") in ("paid", "unwatchable", "void")}
    named = [r for r in rows if (r.get("client") or "").strip().lower() == (ref or "").strip().lower()
             and r.get("link_id") not in gone]
    return named[-1] if len(named) == 1 else None


def mark_noticed(link_id: str) -> int:
    """The unpaid notice went out on this pay-when-live link: record it with the release date it gave. Marking
    it again never moves that date — the date the client read is the one that stands."""
    row = next((r for r in prepared() if r.get("link_id") == link_id), None)
    if not row:
        print(f"unknown link {link_id}")
        return 1
    if row.get("after_live") is not True or (row.get("stage") or "full") not in ("full", "balance"):
        print(f"REFUSED — {link_id} is not a pay-when-live link (prepare_payment.py --after-live); the unpaid "
              f"notice belongs only to those")
        return 1
    ev = events()
    state = {e.get("event") for e in ev if e.get("link_id") == link_id}
    if state & {"paid", "void", "unwatchable", "released"}:
        print(f"REFUSED — {link_id} is already {', '.join(sorted(state & {'paid', 'void', 'unwatchable', 'released'}))}")
        return 1
    slug = row.get("slug", "")
    if slug in paid_slugs():
        print(f"REFUSED — a payment for {slug} is on file; a client who has paid anything is never sent the notice")
        return 1
    prior = next((e for e in ev if e.get("event") == "noticed" and e.get("link_id") == link_id), None)
    if prior:
        print(f"ALREADY NOTICED {link_id} on {str(prior.get('ts', ''))[:10]} — the release date stays "
              f"{prior.get('release_on', '?')}")
        return 0
    on = release_date()
    append_jsonl(EVENTS, {"ts": now_iso(), "event": "noticed", "link_id": link_id, "slug": slug,
                          "client": row.get("client", ""), "release_on": on})
    print(f"MARKED {link_id} noticed — the site leaves our hosting on {on} if nothing is paid by then "
          f"(release_due comes up that day)")
    return 0


def mark_released(link_id: str) -> int:
    """The mission ran launch_site.py --release for this client: close the link's chase. Only true once the
    launch itself says released — a mark is never a substitute for the domain actually coming off."""
    row = next((r for r in prepared() if r.get("link_id") == link_id), None)
    if not row:
        print(f"unknown link {link_id}")
        return 1
    ev = events()
    if link_id in {e.get("link_id") for e in ev if e.get("event") == "released"}:
        print(f"ALREADY RELEASED {link_id}")
        return 0
    if link_id not in {e.get("link_id") for e in ev if e.get("event") == "noticed"}:
        print(f"REFUSED — {link_id} was never noticed; a site is only released on the date its notice gave")
        return 1
    slug = row.get("slug", "")
    ls = _launches()
    stage = ((ls or {}).get(slug) or {}).get("stage")
    if stage != "released":
        print(f"REFUSED — the launch for {slug} is {stage or 'not on file'}, not released: run "
              f"`python3 agents/launch_site.py --release {slug}` first (it must print RELEASED=)")
        return 1
    append_jsonl(EVENTS, {"ts": now_iso(), "event": "released", "link_id": link_id, "slug": slug,
                          "client": row.get("client", "")})
    print(f"MARKED {link_id} released — the deal is over; no further email. The Stripe link stays live and "
          f"watched: a payment on it is still recorded and reported")
    return 0


def mark(link_id: str, what: str) -> int:
    if what not in ("handled", "nipbiz", "void", "noticed", "released"):
        print("mark must be: handled | nipbiz | void | noticed | released")
        return 1
    if what == "noticed":
        return mark_noticed(link_id)
    if what == "released":
        return mark_released(link_id)
    if what == "void":
        # a link that was never real money — a test of the live key, a quote
        # withdrawn — must stop reading as revenue on the table (the Telegram
        # summary carried a 43-day-old "Live Key Test" for $1,200, 2026-09-21)
        row = _find_link(link_id)
        if not row:
            print(f"no unpaid prepared link matches {link_id!r} (an id from check_payments.py --status, or the exact client name)")
            return 1
        if row["link_id"] in {e.get("link_id") for e in events() if e.get("event") == "paid"}:
            print(f"{row['link_id']} was PAID — a paid link cannot be voided")
            return 1
        append_jsonl(EVENTS, {"ts": now_iso(), "event": "void", "link_id": row["link_id"], "client": row.get("client", ""),
                              "slug": row.get("slug", ""), "amount": row.get("amount", "")})
        print(f"VOIDED {row['link_id']} — {row.get('client', '?')} ${float(row.get('amount') or 0):,.0f}: no longer counted as a link out "
              f"and never nipbiz. The Stripe link itself stays live and is still watched: a payment on it is recorded as "
              f"'paid on a voided link' for you to look at")
        return 0
    if what == "nipbiz":
        if link_id not in {r.get("link_id") for r in prepared()}:
            print(f"unknown link {link_id}")
            return 1
        slug = next((r.get("slug") for r in prepared() if r.get("link_id") == link_id), "")
        append_jsonl(EVENTS, {"ts": now_iso(), "event": "nipbiz", "link_id": link_id, "slug": slug})
        print(f"MARKED {link_id} nipbiz (one nudge per link, ever)")
        return 0
    if link_id not in {e.get("link_id") for e in events() if e.get("event") == "paid"}:
        print(f"unknown paid link {link_id}")
        return 1
    append_jsonl(EVENTS, {"ts": now_iso(), "event": "handled", "link_id": link_id})
    print(f"MARKED {link_id} handled")
    return 0


def status() -> int:
    ev = events()
    paid = [e for e in ev if e.get("event") == "paid"]
    unwatchable = [e for e in ev if e.get("event") == "unwatchable"]
    pend = pending()
    pend_ids = {p.get("link_id") for p in pend}
    total = sum(float(e.get("amount") or 0) for e in paid if e.get("mode") == "LIVE")
    care = [e for e in paid if e.get("stage") == "care" and e.get("mode") == "LIVE"]
    mrr = sum(float(e.get("amount") or 0) for e in care)
    void = voided_links()
    print(f"{len(prepared())} links prepared · {len(paid)} paid · {len(pend)} awaiting delivery · "
          f"${total:,.0f} collected (live mode)" + (f" · {len(void)} voided" if void else "")
          + (f" · ${mrr:,.0f}/mo recurring from {len(care)} care plan(s)" if care else "")
          + (f" · {len(unwatchable)} unwatchable (wrong key/account — make a fresh link if still owed)" if unwatchable else ""))
    for e in unwatchable:
        print(f"  unwatchable  {e.get('client', '?'):<32} {e.get('link_id', '')}")
    wait = _days("balance_nudge_days", 3)
    notice_days = _days("unpaid_notice_days", 14)
    due = {r["link_id"]: r["action"] for r in owed()}          # prints its own held-reason lines
    paid_any = paid_slugs()
    for b in chase_links():
        act = due.get(b["link_id"])
        noticeable = b["after_live"] and pay_when_live() and b.get("slug") not in paid_any
        if act in ("nudge_balance", "nudge_payment"):
            when = "nudge due now"
        elif act == "unpaid_notice":
            when = f"the unpaid notice is due now (release date {release_date()})"
        elif act == "release_due":
            when = f"release due now (the notice said {b['release_on']})"
        elif b["noticed_at"]:
            when = f"notice sent {b['noticed_at'][:10]} — leaves our hosting on {b['release_on']} if still unpaid"
        elif b["nipbiz_at"] and noticeable:
            when = (f"nipbiz {b['nipbiz_at'][:10]}; {notice_days - b['age_days']:.1f}d until the unpaid notice"
                    if b["age_days"] < notice_days else "unpaid notice ripe, held (reason above)")
        elif b["nipbiz_at"]:
            when = f"nipbiz {b['nipbiz_at'][:10]} — if it stays unpaid it is the owner's to collect, person to person"
        elif b["age_days"] < wait:
            when = f"{wait - b['age_days']:.1f}d until the nudge"
        elif in_business_hours() is not True:
            when = "ripe, waiting for weekday business hours"
        else:
            when = "held, reason above"
        what = "balance unpaid" if b["stage"] == "balance" else "unpaid since live"
        print(f"  OWED         {b.get('client', '?'):<32} ${float(b.get('amount') or 0):>8,.2f}  "
              f"{what} {b['age_days']:.1f}d — {when}")
    n, known = unpaid_live_count()
    if n or not known:
        cap = unpaid_cap()
        print(f"  unpaid live: {n if known else '?'} site(s) up on our hosting with nothing paid "
              f"(cap {cap}{' — reached: new yeses pay half first' if known and n >= cap else ''}) "
              f"— check_payments.py --unpaid-live")
    for e in paid[-10:]:
        print(f"  {e.get('ts', '')[:16]}  {e.get('client', '?'):<32} ${float(e.get('amount') or 0):>8,.2f}"
              f"{'/mo' if e.get('stage') == 'care' else '   '}  "
              f"{e.get('stage', 'full'):<8} {e.get('mode', '?'):<5} "
              f"{'PENDING' if e.get('link_id') in pend_ids else 'handled'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--count", action="store_true", help="number of LIVE payments awaiting delivery")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--void", metavar="LINK_OR_CLIENT", default="",
                    help="a prepared link that was never real money (a key test, a withdrawn quote): drop it from links out / nudges / polling")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--mark", nargs=2, metavar=("LINK_ID", "WHAT"), help="handled | nipbiz | noticed | released")
    ap.add_argument("--unpaid-live", action="store_true",
                    help="JSON list of clients whose site is up with nothing paid; with --count, one integer")
    a = ap.parse_args()
    if a.mark:
        return mark(a.mark[0], a.mark[1])
    if a.void:
        return mark(a.void, "void")
    if a.status:
        return status()
    if a.unpaid_live:
        if a.count:
            # one integer on stdout and nothing else: the mission's cap check (and maybe a gate) parses it
            n, known = unpaid_live_count()
            print(n)
            return 0 if known else 1
        try:
            print(json.dumps(unpaid_live(), ensure_ascii=False, indent=1))
        except Exception as e:
            print(f"cannot read the launch state ({type(e).__name__}: {e})", file=sys.stderr)
            return 1
        return 0
    if a.pending or a.count:
        if a.count:
            print(len(pending(live_only=True)) + len(owed()))
        else:
            for r in pending():
                # after_live: paid for a site already live on their domain (a thank-you, no build);
                # released / voided: paid on a link whose deal had ended — stop and report it
                print(json.dumps({"action": "deliver",
                                  **{k: r.get(k) for k in ("ts", "client", "slug", "stage", "amount", "description",
                                                           "link_id", "paid_at", "mode")},
                                  **{k: True for k in ("after_live", "released", "voided") if r.get(k)}},
                                 ensure_ascii=False))
            for r in owed():
                print(json.dumps(r, ensure_ascii=False))
        return 0
    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not key:
        print("STRIPE_SECRET_KEY not set — payments are not being watched (prepare_payment.py needs it too)")
        return 0
    new = poll(key, notify=not a.no_notify)
    print(f"PAYMENTS_NEW={len(new)} PAYMENTS_PENDING={len(pending(live_only=True))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
