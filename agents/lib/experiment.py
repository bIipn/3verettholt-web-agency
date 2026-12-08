"""The link-in-email-1 split test (the owner, 2026-11-08 — the Reddit research,
agents/research/2026-11-08-reddit-cold-email.md §3).

Every cold email has carried the demo link since 2026-10-28. The evidence
against is real but not ours: Overloop's controlled test cut replies 9.4% →
5.1% with a URL in email 1; two high-volume operators send no link in email 1;
the web-design posts that converted offered the page and sent it on reply. So
half the addresses get the standing §0b email with the link ("link" arm) and
half get the §0c email that describes the page and asks "want the link?"
("offer" arm) — the link then goes in the reply or in the nudge. Both arms need
a built, checked demo: a demo for every pitch holds; where the link appears is
what changes.

A NEW address is assigned by a hash of it: deterministic, so the night mission
knows the arm when it drafts (send_queue.py --arm) and the sender enforces it.
From then on the arm is a RECORD, never recomputed: the queue entry carries the
arm it was drafted under (`arm` in ready.json; an entry queued before `since`
is the link arm it was written for) and the sender's ledger row carries the arm
the email actually went out in (`variant`). arm_for_send reads them in that
order of truth — ledger, queue entry, hash — so a share_offer/since edit never
re-arms a drafted entry, and a thread emailed before the test (no `variant`)
reads as the link arm it was, not as whatever the hash says (2026-11-08 review:
half of ~600 pre-queue threads read "offer" although their email carried the
link). The read-out (agents/experiment.py --link-test) buckets by `variant`.
"""
from __future__ import annotations

import hashlib
import re

from lib.config import CFG

EXP = (((CFG.get("outreach") or {}).get("experiments") or {}).get("link_in_first") or {})

# the offer line: the email says the page exists and asks whether to send it. Broad on purpose — every
# plausible phrasing of the ask (2026-11-08 review: 16 of 30 natural offers missed the first cut, each a
# refusal cycle for the night mission) — but the "I'll send" shapes must name the thing sent (it / the
# link / the page), or a §0b close like "reply and I'll send over what that takes" passes as an offer
_SENT_THING = r"(?:it|that|the link|the page|you the link|you the page|the link over|it over)"
OFFER_RE = re.compile(
    r"\b(?:"
    r"want (?:the|a|that) (?:link|page)|want to (?:see|have a look at|take a look at) it|want (?:to (?:take|have) )?a look"
    r"|want me to send " + _SENT_THING + r"(?: over)?"
    r"|would you like (?:the|a) link|would you like to see it|would you like me to send " + _SENT_THING +
    r"|(?:shall|should|can|may) I send " + _SENT_THING + r"(?: over)?|send " + _SENT_THING + r"\?"
    r"|say (?:the word|so|yes) and I'?ll send " + _SENT_THING +
    r"|let me know and I'?ll send " + _SENT_THING +
    r"|reply(?: with)?[^.?!\n]{0,40}?\bI'?ll send " + _SENT_THING +
    r"|I'?ll send " + _SENT_THING + r"[^.?!\n]{0,30}?\b(?:reply|say|word|ask)"
    r"|happy to send " + _SENT_THING + r"|(?:can|could) send " + _SENT_THING + r"(?: over)? if you(?:'d| would)? (?:like|want)"
    r"|interested in seeing it|ask and I'?ll send " + _SENT_THING +
    r")", re.I)

# a demo host named WITHOUT its scheme ("it's at blue-oak.preview.youragency.com") — mail clients linkify
# it, so an offer-arm email that names the host carries the link in all but spelling
DEMO_HOST_RE = re.compile(r"\b[\w-]+\.(?:preview\.[\w.-]+|vercel\.app)\b", re.I)


def enabled() -> bool:
    return bool(EXP.get("enabled", False))


def arm(addr: str) -> str:
    """'link' | 'offer' for a NEW address (the hash), '' when the test is off."""
    if not enabled():
        return ""
    share = float(EXP.get("share_offer", 0.5) or 0)
    h = hashlib.sha256((addr or "").strip().lower().encode()).digest()[0] / 256.0
    return "offer" if h < share else "link"


def arm_for_entry(addr: str, queued_at: str = "") -> str:
    """The arm of a queue entry that recorded none: one queued before `since` is the link arm it was written for."""
    a = arm(addr)
    if not a:
        return ""
    since = str(EXP.get("since") or "")
    if since and queued_at and str(queued_at)[:10] < since:
        return "link"
    return a


def arm_on_record(addr: str) -> str:
    """The arm the address's cold email actually WENT OUT in, from the sender's ledger: the newest successful
    cold row's `variant`; 'link' when that row has none (sent before the test — every cold email carried the
    link); '' when no cold email to the address is on record."""
    a = (addr or "").strip().lower()
    if not a:
        return ""
    try:
        import ramp
        recs = ramp.sent_records()
    except Exception:
        return ""
    for r in reversed(recs):
        if r.get("sent") and r.get("mode") in (None, "cold") and (r.get("to") or "").strip().lower() == a:
            return str(r.get("variant") or "link")
    return ""


def arm_with_source(addr: str) -> tuple[str, str]:
    """(arm, where it comes from): ('', 'off') when the test is off; else the ledger ('sent'), the queue
    entry's recorded arm ('queued'), an entry older than the test ('queued-before-test'), or the hash ('new')."""
    if not enabled():
        return "", "off"
    a = (addr or "").strip().lower()
    rec = arm_on_record(a)
    if rec:
        return rec, "sent"
    try:
        import send_queue
        e = send_queue.entry_for(a)
    except Exception:
        e = None
    if e:
        if e.get("arm"):
            return str(e["arm"]), "queued"
        return arm_for_entry(a, e.get("queued_at", "")), "queued-before-test"
    return arm(a), "new"


def arm_for_send(addr: str) -> str:
    """The arm the sender, the queue and the reply mission agree on: what was sent, else what was drafted,
    else the hash for a new address. '' when the test is off."""
    return arm_with_source(addr)[0]


def offers_link(body: str) -> bool:
    return bool(OFFER_RE.search(body or ""))


def names_demo_host(body: str) -> bool:
    """True when the body names a demo host even without https:// (the offer arm must not)."""
    return bool(DEMO_HOST_RE.search(body or ""))
