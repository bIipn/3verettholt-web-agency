#!/usr/bin/env python3
"""Read-outs for what the operation is testing (the owner, 2026-11-08 — the Reddit research).

    python3 agents/experiment.py --link-test      # the demo link in email 1 (link arm) vs offered (offer arm)
    python3 agents/experiment.py --nudges         # replies, positives and opt-outs by step: the cold email, nudge 1, nudge 2
    python3 agents/experiment.py --positives      # positive replies per 100 prospects emailed, last 7 / 28 days, by mailbox
    python3 agents/experiment.py --json           # all of it, for the report

Every number is from the ledgers (agents/state): sends from outreach_sent.jsonl, replies from
replies.jsonl (the reply mission's --intent marks over the keyword guess), paid from the Stripe
events. Judge an arm on ~500 sends and on positives AND paid, never raw replies (the research note:
~1,000 sends per paying customer at average performance). No prospect address is printed."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ramp                                   # ledger readers (sent_records, reply_records)
import check_replies as cr                    # intent_of, overrides


def _ts(s: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _paid_slugs() -> set:
    """Slugs with a LIVE paid event — the same test every other reader applies (run_summary, check_payments:
    mode == "LIVE"; a legacy row without a mode is not money)."""
    try:
        import check_payments as cp
        return {str(e.get("slug") or "").lower() for e in cp.events()
                if e.get("event") == "paid" and e.get("mode") == "LIVE" and not e.get("voided")}
    except Exception:
        return set()


def _replies_by_address() -> dict:
    """{address: [reply records]} — genuine replies (auto-replies are logged elsewhere), keyed by the prospect
    address they answer for and by the sender."""
    out: dict = {}
    for r in ramp.reply_records():
        for a in {(r.get(k) or "").lower() for k in ("prospect", "from")} - {""}:   # once per address, even when both name it
            out.setdefault(a, []).append(r)
    return out


def _slug_index() -> dict:
    try:
        import deals
        return deals.name_index()
    except Exception:
        return {}


def _bucket(sends: list, replies: dict, ov: dict, paid: set, idx: dict) -> dict:
    """Counts for a set of cold-like send records: distinct PROSPECTS written to (an address, however many emails
    it got — "sends" in the output means that), those that replied after the send, positive among them, opted
    out, and paid (whether or not they replied by email — some pay off the link)."""
    addrs = {}
    for r in sends:
        a = (r.get("to") or "").lower()
        if a and a not in addrs:
            addrs[a] = r
    replied = positive = negative = opted = paid_n = 0
    for a, r in addrs.items():
        slug = (r.get("slug") or idx.get(a) or "").lower()
        if slug and slug in paid:
            paid_n += 1
        t0 = _ts(r.get("ts", ""))
        rs = [x for x in replies.get(a, []) if (_ts(x.get("ts", "")) or t0) >= (t0 or datetime.min.replace(tzinfo=timezone.utc))]
        if not rs:
            continue
        replied += 1
        intents = {cr.intent_of(x, ov) for x in rs}
        if any(x.get("opted_out") for x in rs):
            opted += 1
        if "positive" in intents:
            positive += 1
        elif intents == {"negative"}:
            negative += 1
    n = len(addrs)
    return {"sends": n, "replied": replied, "reply_pct": round(100 * replied / n, 1) if n else 0.0,
            "positive": positive, "positive_per_100": round(100 * positive / n, 1) if n else 0.0,
            "negative": negative, "opted_out": opted, "paid": paid_n}


def link_test() -> dict:
    """Per arm of the link-in-email-1 test: cold sends carrying a `variant`, and what came back."""
    try:
        from lib import experiment as EXPT
        on = EXPT.enabled()
    except Exception:
        on = False
    recs = [r for r in ramp.sent_records() if r.get("sent") and r.get("mode") in (None, "cold") and r.get("variant")]
    replies, ov, paid, idx = _replies_by_address(), cr.intent_overrides(), _paid_slugs(), _slug_index()
    arms = {}
    for arm in ("link", "offer"):
        arms[arm] = _bucket([r for r in recs if r.get("variant") == arm], replies, ov, paid, idx)
    return {"enabled": on, "arms": arms, "verdict": _link_verdict(arms)}


def _link_verdict(arms: dict) -> str:
    a, b = arms.get("link", {}), arms.get("offer", {})
    n = min(a.get("sends", 0), b.get("sends", 0))
    if n == 0:
        return "no sends in one of the arms yet"
    if n < 500:
        return f"too early — {n} sends in the smaller arm; judge at ~500 each, on positives and paid"
    pa, pb = a.get("positive_per_100", 0), b.get("positive_per_100", 0)
    if abs(pa - pb) < 0.3:
        return "no difference worth acting on so far (positives per 100 within 0.3 of each other)"
    return f"the {'offer' if pb > pa else 'link'} arm leads on positives per 100 ({max(pa, pb)} vs {min(pa, pb)}) — read paid before deciding"


def nudges() -> dict:
    """Replies by step: the cold email, nudge 1, nudge 2 — which touch the reply followed. One prospect counts
    once per touch (a conversation is several reply rows: three answers after one nudge are ONE reply to it,
    not a 300% rate — 2026-11-08 review), positive when any of that touch's replies is, opted out when the
    address opted out after that touch (the reply row's flag or a human-confirmed opt-out). The opt-out column
    is what decides whether the second nudge stays on (CLOSING_PLAYBOOK §4)."""
    recs = [r for r in ramp.sent_records() if r.get("sent") and r.get("mode") in (None, "cold", "followup")]
    by_addr: dict = {}
    for r in recs:
        a = (r.get("to") or "").lower()
        if a:
            by_addr.setdefault(a, []).append(r)
    replies, ov = _replies_by_address(), cr.intent_overrides()
    try:
        opted_all = {str(x).lower() for x in ramp.opted_out_addresses()}
    except Exception:
        opted_all = set()
    steps = {k: {"sends": 0, "replied": 0, "positive": 0, "opted_out": 0} for k in ("cold", "nudge1", "nudge2")}
    for a, rs in by_addr.items():
        rs.sort(key=lambda r: r.get("ts", ""))
        touches = []
        n_fu = 0
        for r in rs:
            if r.get("mode") == "followup":
                n_fu += 1
                touches.append((f"nudge{min(n_fu, 2)}", _ts(r.get("ts", ""))))
            else:
                touches.append(("cold", _ts(r.get("ts", ""))))
        for name, _ in touches:
            steps[name]["sends"] += 1
        # every reply is credited to the last touch before it; then one prospect counts once per touch
        per_touch: dict = {}
        last_touch, last_t = None, None
        for x in replies.get(a, []):
            t = _ts(x.get("ts", ""))
            before = [(n, tt) for n, tt in touches if tt and t and tt <= t]
            if not before:
                continue
            per_touch.setdefault(before[-1][0], []).append(x)
            if last_t is None or t >= last_t:
                last_touch, last_t = before[-1][0], t
        for name, xs in per_touch.items():
            steps[name]["replied"] += 1
            if "positive" in {cr.intent_of(x, ov) for x in xs}:
                steps[name]["positive"] += 1
        # ONE opt-out per prospect: under the touch of the flagged reply row, else (a human-confirmed opt-out in
        # holds.jsonl with no flag on any row) under the touch they last answered
        opt_touch = next((n for n, xs in per_touch.items() if any(x.get("opted_out") for x in xs)),
                         last_touch if a in opted_all else None)
        if opt_touch:
            steps[opt_touch]["opted_out"] += 1
    for v in steps.values():
        v["reply_pct"] = round(100 * v["replied"] / v["sends"], 1) if v["sends"] else 0.0
    return steps


def positives(now: datetime | None = None, days: int = 7) -> dict:
    """Positive replies per 100 cold-like sends in the last `days` days, overall and by mailbox."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    recs = [r for r in ramp.sent_records() if r.get("sent") and r.get("mode") in (None, "cold", "followup")
            and (_ts(r.get("ts", "")) or now) >= cutoff]
    replies, ov, paid, idx = _replies_by_address(), cr.intent_overrides(), _paid_slugs(), _slug_index()
    out = {"days": days, "all": _bucket(recs, replies, ov, paid, idx), "by_mailbox": {}}
    for mb in sorted({ramp._mb_id(r) for r in recs}):
        out["by_mailbox"][mb] = _bucket([r for r in recs if ramp._mb_id(r) == mb], replies, ov, paid, idx)
    return out


def _row(name: str, b: dict) -> str:
    return (f"  {name:<10} {b['sends']:>5} sends · {b['replied']:>3} replied ({b['reply_pct']}%) · {b['positive']:>3} positive "
            f"({b['positive_per_100']} per 100) · {b['negative']} negative · {b['opted_out']} opted out · {b['paid']} paid")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--link-test", action="store_true")
    ap.add_argument("--nudges", action="store_true")
    ap.add_argument("--positives", action="store_true")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.json:
        print(json.dumps({"link_test": link_test(), "nudges": nudges(), "positives_7d": positives(days=7),
                          "positives_28d": positives(days=28)}, indent=2))
        return 0
    shown = False
    if a.link_test or not (a.nudges or a.positives):
        lt = link_test(); shown = True
        print(f"LINK TEST — the demo link in email 1 (link) vs offered, sent on reply (offer) · {'on' if lt['enabled'] else 'OFF'}")
        for arm in ("link", "offer"):
            print(_row(arm, lt["arms"][arm]))
        print(f"  verdict: {lt['verdict']}")
    if a.nudges or not (a.link_test or a.positives):
        st = nudges(); shown = True
        print("REPLIES BY STEP — which touch the reply followed")
        for k, label in (("cold", "cold email"), ("nudge1", "nudge 1"), ("nudge2", "nudge 2")):
            v = st[k]
            print(f"  {label:<10} {v['sends']:>5} sends · {v['replied']:>3} replied ({v['reply_pct']}%) · {v['positive']:>3} positive "
                  f"· {v['opted_out']} opted out")
    if a.positives or not (a.link_test or a.nudges):
        for d in (a.days, 28) if a.days != 28 else (28,):
            ps = positives(days=d); shown = True
            print(f"POSITIVE REPLIES PER 100 PROSPECTS EMAILED — last {d} days ('sends' = prospects written to, however many emails each)")
            print(_row("all", ps["all"]))
            for mb, b in ps["by_mailbox"].items():
                print(_row(mb, b))
    return 0 if shown else 1


if __name__ == "__main__":
    sys.exit(main())
