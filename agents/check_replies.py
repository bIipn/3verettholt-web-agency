#!/usr/bin/env python3
"""Catch prospect replies via IMAP — powers the reply loop, opt-out suppression,
bounce/complaint intake, and the ramp's event-time cool-downs.

The connectors live in the app layer, not the gateway, so this reads the
outreach mailbox directly over IMAP (same creds as sending). Every message in
the inbox window is sorted into exactly one bucket, fail-safe order:

  1. REPLY      — a human wrote back to something we sent. Matched by the
                  sender being a prospect we emailed, OR by In-Reply-To /
                  References pointing at one of OUR Message-IDs (owners often
                  answer from a different mailbox than the one we wrote to).
                  Logged to state/replies.jsonl with the body so the selling
                  agent can answer with send_email.py --reply (threaded).
  2. AUTO-REPLY — out-of-office / vacation responders (RFC 3834 headers or an
                  OOO subject). Logged to state/autoreplies.jsonl, never
                  pending, never counted as a human reply.
  3. BOUNCE     — delivery-status notifications (RFC 3464 message/delivery-
                  status parsed per recipient; text fallback). kind=hard
                  (5.x / failed) or soft (4.x / delayed). Hard bounces suppress
                  follow-ups; both feed the ramp's gates. A reputation-shaped
                  diagnostic (5.7.x / 4.7.x / "spam" / "blocked") trips the
                  ramp cool-down at event time.
  4. COMPLAINT  — feedback-loop reports (ARF). state/complaints.jsonl + cool-down.
  5. PROVIDER   — Namecheap / Private Email abuse, lock or limit notices →
                  state/provider_notices.jsonl + a cap-0 hold that only a human
                  clears (`ramp.py --clear-cooldown`).

Opt-outs are judged on the UNQUOTED text only (quoted history and our own
"Reply STOP" footer are stripped first) with whole-word phrases. A bare
"stop"/"remove" inside a longer message is ambiguous: the address is HELD
(refused in every send mode) until the owner reads it and runs
`--clear-hold <addr>` (it wasn't an opt-out) or `--confirm-optout <addr>`.

IMAP for Namecheap Private Email: mail.privateemail.com:993 SSL, login with the
full mailbox address + password (override via IMAP_HOST / IMAP_PORT).

  python3 agents/check_replies.py            # scan inbox, log + print what changed
  python3 agents/check_replies.py --pending  # replies still awaiting OUR answer (JSON lines)
  python3 agents/check_replies.py --pending --count   # just the number (for shell gating)
  python3 agents/check_replies.py --held     # ambiguous opt-outs waiting on the owner
  python3 agents/check_replies.py --clear-hold a@b.com     # human: not an opt-out → answer it
  python3 agents/check_replies.py --confirm-optout a@b.com # human: it was an opt-out
"""
from __future__ import annotations
import argparse
import email
import email.policy
import email.utils
import hashlib
import html as htmllib
import imaplib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from lib.state import STATE_DIR, append_jsonl, now_iso
from lib import mailboxes as MBX

HERE = Path(__file__).resolve().parent
from lib.config import CFG
OUT = CFG.get("outreach", {}) or {}
SENT_LOG = STATE_DIR / "outreach_sent.jsonl"
REPLIES_LOG = STATE_DIR / "replies.jsonl"
BOUNCES_LOG = STATE_DIR / "bounces.jsonl"
AUTOREPLIES_LOG = STATE_DIR / "autoreplies.jsonl"
COMPLAINTS_LOG = STATE_DIR / "complaints.jsonl"
PROVIDER_LOG = STATE_DIR / "provider_notices.jsonl"
HOLDS_LOG = STATE_DIR / "holds.jsonl"          # {"ts","address","action": hold|clear|optout,"reason"}
INTENTS_LOG = STATE_DIR / "reply_intents.jsonl"   # {"ts","address","intent": positive|neutral|negative,"why"} — the reply
                                                  # mission's read of a reply, over the keyword guess logged with it
INTENTS = ("positive", "neutral", "negative")
BODY_KEEP = 3000  # chars of reply body stored for the agent to read
SENDER_DOMAIN = (OUT.get("sender", "") or "").split("@")[-1].lower()

# ── classifiers ──────────────────────────────────────────────────────────────
# DSN senders: match the LOCAL PART of the address (not a substring of the whole
# address — info@thepostmasterpub.com is a prospect, not a daemon).
DSN_LOCAL_RE = re.compile(r"^(mailer-daemon|postmaster|mail-?delivery(-?subsystem)?|"
                          r"maildelivery|mdaemon|bounce[s]?(-.*)?|no-?reply-dsn)$", re.I)
DSN_SUBJ_RE = re.compile(r"undeliver|delivery (status|failure|notification|has failed|problem)|"
                         r"mail delivery failed|returned mail|failure notice|could not be delivered|"
                         r"delivery has failed|delayed mail|delivery delayed|mail delivery (delayed|failure)", re.I)
SOFT_TEXT_RE = re.compile(r"\bdelay(ed)?\b|deferred|will (keep|continue) (trying|to try)|temporar|"
                          r"has not (yet )?been delivered|not delivered yet|\b4\.\d\.\d+\b|\b4[0-9]{2}[ -]", re.I)
HARD_TEXT_RE = re.compile(r"\b5\.\d\.\d+\b|\b5[0-9]{2}[ -]|permanent|user unknown|no such user|"
                          r"does not exist|unknown user|mailbox (unavailable|not found|full)|rejected", re.I)
AUTO_SUBJ_RE = re.compile(r"^\s*(re:\s*)?(auto(matic|mated)?[ -]?(reply|response|respuesta)|out of (the )?office|"
                          r"ooo\b|away from (my )?(desk|email|office)|on (vacation|leave|holiday)|"
                          r"thank you for (contacting|your (email|message|enquiry|inquiry))|"
                          r"we('ve| have) received your (email|message)|vacation (reply|notice))", re.I)
# Google is deliberately NOT here: its account mail (2-Step Verification turned
# on, App password created, new sign-in) comes from no-reply@accounts.google.com
# with "compromised" / "unusual activity" in the body, and read as a provider
# notice it zeroed every cold send until a human cleared it (2026-09-18). A
# real Google limit reaches us as an SMTP error or a bounce, which the
# reputation path already handles.
PROVIDER_DOMAINS = ("namecheap.com", "privateemail.com", "registrar-servers.com")
PROVIDER_RE = re.compile(r"\babuse\b|\bspam\b|suspend(ed|sion)?\b|\blocked\b|restrict(ed|ion)|"
                         r"(sending|hourly|daily|outbound|rate) limit|\bcomplaints?\b|unusual (activity|sending)|"
                         r"terms of service|\bviolation|blacklist|\bblocked\b|compromised|has been limited", re.I)
PROVIDER_PROMO_RE = re.compile(r"% off|\bsale\b|\boffer\b|\bdeal\b|promo|newsletter|renew|invoice|receipt|"
                              r"expir|webinar|black friday|coupon|discount", re.I)
FREEMAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "aol.com",
            "live.com", "msn.com", "me.com", "protonmail.com", "proton.me", "comcast.net",
            "att.net", "sbcglobal.net", "verizon.net", "ymail.com", "mail.com", "gmx.com"}

# Our own footer + typical quote markers — everything from the first marker on
# is history, not what the prospect said now.
_SENDER_NAME = re.escape((OUT.get("from_name", "") or "Your Name").lower())
QUOTE_CUT_RE = re.compile(
    r"^\s*(on .{0,200}wrote:\s*$|on .{0,200}(" + re.escape(SENDER_DOMAIN or "@@") + "|" + _SENDER_NAME + r").*|"
    r"-{2,}\s*original message\s*-{2,}|-{2,}\s*forwarded message\s*-{2,}|"
    r"from:\s.*|sent from my .*|>.*|—\s*$|--\s*$|"
    r"you received this because.*|if you'd rather not hear from me.*|reply stop and i won'?t.*|"
    r"reply stop\b.*i won'?t.*)",
    re.I)


def strip_quoted(text: str) -> str:
    """The prospect's own words: cut at the first quote/footer marker, drop '>' lines."""
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            out.append("")
            continue
        if s.startswith(">"):
            continue
        if QUOTE_CUT_RE.match(s):
            break
        out.append(line)
    return "\n".join(out).strip()


def _phrase_re() -> re.Pattern:
    """Whole-word opt-out phrases: built-ins + multi-word entries from config."""
    built = [r"unsubscribe", r"remove me", r"take (me|us) off", r"opt[- ]?out", r"not interested",
             r"do not (contact|email|e-mail)( me| us)?", r"don'?t (contact|email|e-mail) (me|us)",
             r"stop (emailing|e-mailing|contacting|sending|messaging)( me| us)?",
             r"no (more|further) (emails?|messages?|contact)", r"leave (me|us) alone",
             r"please stop", r"not interested"]
    for w in OUT.get("hard_stop_words") or []:
        w = str(w).strip().lower()
        if " " in w:
            built.append(re.escape(w))
    return re.compile(r"\b(" + "|".join(sorted(set(built), key=len, reverse=True)) + r")\b", re.I)


PHRASE_RE = _phrase_re()
BARE_WORDS = {str(w).strip().lower() for w in (OUT.get("hard_stop_words") or []) if " " not in str(w)}
BARE_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(BARE_WORDS)) + r")\b", re.I) if BARE_WORDS else None
SHORT_BODY_WORDS = int(OUT.get("optout_short_body_words", 12))


def _ascii_quotes(t: str) -> str:
    """Mail clients (iOS/macOS Mail, Outlook) write ’ for ' — every contraction in the patterns below is spelled
    with the ASCII apostrophe, so the text is normalised first (2026-11-08 review: "we aren’t interested" read
    POSITIVE on the curly one)."""
    return (t or "").replace("’", "'").replace("‘", "'").replace("ʼ", "'")


def classify_optout(subject: str, unquoted_body: str) -> str:
    """'optout' (certain), 'review' (ambiguous → hold for the owner), or 'none'."""
    subject, unquoted_body = _ascii_quotes(subject), _ascii_quotes(unquoted_body)
    subj = re.sub(r"^\s*(re|fwd?|aw|sv):\s*", "", subject or "", flags=re.I).strip()
    body = (unquoted_body or "").strip()
    if PHRASE_RE.search(subj) or PHRASE_RE.search(body):
        return "optout"
    if BARE_RE:
        subj_words = re.findall(r"[a-z']+", subj.lower())
        body_words = re.findall(r"[a-z']+", body.lower())
        if BARE_RE.search(subj) and len(subj_words) <= 4:
            return "optout"            # subject "STOP" / "Remove" / "please stop"
        if BARE_RE.search(body):
            return "optout" if len(body_words) <= SHORT_BODY_WORDS else "review"
    return "none"


# what a reply means for the deal, from its words (the reply mission corrects it with --intent). the owner,
# 2026-11-08: every operator with real numbers judges positive replies per 100 prospects emailed, never raw
# replies — a third of ours are declines or "who is this". The bare one-word answers ("Yes." / "No.") are
# anchored to a whole line and sit OUTSIDE the \b group: a closing \b after the full stop never matches
POSITIVE_RE = re.compile(
    r"(?:\b(?:how much|what(?:'s| is| would| does)\b[^.?!\n]{0,30}\b(?:cost|price|charge|include)|interested|love (?:it|this|that|the page|the site)|"
    r"looks? (?:great|good|nice|amazing|awesome|wonderful|fantastic)|let'?s do it|let'?s talk|sounds (?:good|great)|send (?:me )?(?:the|a|that) link|"
    r"(?:sure|ok|okay|yes|yeah|yep),? send (?:it|that|the link|the page)|"
    r"yes,? please|call me|i'?m in|sign me up|go ahead|when can (?:you|we)|can we (?:talk|chat|call)|how do (?:i|we) (?:pay|start|proceed)|want (?:it|the link|to see)|"
    r"can you (?:change|add|make|put|use)|(?:could|would) you (?:change|add|make|put|use)|tell me more|more (?:info|information|details)|"
    r"what (?:do you|would you) need|does it work on|monthly fee|very nice|thank you so much|impressed)\b"
    r"|^\s*(?:yes|yeah|yep|sure|yes,? please|sure thing|absolutely)[.!]*\s*$)", re.I | re.M)
NEGATIVE_RE = re.compile(
    r"(?:\b(?:no,? thank|not interested|no interest|no thanks|not really|not (?:right )?now|not at this time|we(?:'re| are) (?:good|fine|all set|set|ok|okay)|"
    r"already have|have (?:a |our |my )?(?:web ?)?(?:designer|developer|guy|person|someone|nephew|son|daughter)|"
    r"(?:my|our) (?:nephew|son|daughter|cousin|brother|sister|wife|husband|kid|friend) (?:does|handles|takes care of|built)|"
    r"just (?:redid|redesigned|relaunched|launched|built|had .{0,20} (?:redone|rebuilt))|we use (?:squarespace|wix|godaddy|shopify|weebly)|"
    r"don'?t need|do not need|no need|please (?:stop|remove)|take me off|unsubscribe|wrong (?:business|person|email|address)|not us|out of business|"
    r"(?:we|i) (?:closed|retired|sold)|no budget|can'?t afford|too expensive|not for us|pass\b|not a fit|who (?:is this|are you)\?*|"
    r"(?:is this|this is|smells like|looks like) (?:spam|a scam)|how did you get|remove me)\b"
    r"|^\s*(?:no|nope|nah|no thanks|no thank you)[.!]*\s*$)", re.I | re.M)
# "interested" with a negation in the clause before it — "not really interested", "no longer interested",
# "wouldn't be interested", "we aren't interested" — or a flat no right after it ("Interested? Not really") is a
# DECLINE. The first cut only excluded an adjacent "not "/"n't ", so the commonest declines read POSITIVE
# (2026-11-08 review). The clause window never crosses "but" ("not sure yet but interested" is interest).
# Matched first and taken out of the text before POSITIVE_RE looks at it
_NEG_WINDOW = r"(?:(?!\bbut\b)[^.?!\n]){0,24}?"
NEG_INTEREST_RE = re.compile(
    r"\b(?:not|no longer|never|isn'?t|aren'?t|wasn'?t|weren'?t|ain'?t|(?:wouldn'?t|won'?t|couldn'?t)(?: really| ever| be)?|"
    r"don'?t think (?:we|i)(?:'?re|'?m|'?d| are| am| would)?)\b" + _NEG_WINDOW + r"\binterested\b"
    r"|\binterested\s*[?\-–—:,.]*\s*(?:no|nope|nah|not really|not at all)\b"
    r"|\bno interest\b|\b(?:zero|little) interest\b", re.I)


def classify_intent(subject: str, unquoted_body: str) -> str:
    """'positive' (interest, a price question, a yes, a change request), 'negative' (a decline, already handled,
    wrong business, a trust challenge), else 'neutral'. A keyword guess — the reply mission reads the reply
    and corrects it (--intent <addr> positive|neutral|negative). Read from THEIR words: the body with our
    quoted email stripped; the subject (ours, under a Re:) only when the body is empty — an offer-arm
    subject with "want the link?" in it must not make every answer positive."""
    subject, unquoted_body = _ascii_quotes(subject), _ascii_quotes(unquoted_body)
    subj = re.sub(r"^\s*(re|fwd?|aw|sv):\s*", "", subject or "", flags=re.I)
    text = (unquoted_body or "").strip() or subj
    neg_interest = bool(NEG_INTEREST_RE.search(text))
    if neg_interest:
        text = NEG_INTEREST_RE.sub(" ", text)          # "not really interested" must not feed "interested" below
    pos, neg = bool(POSITIVE_RE.search(text)), (neg_interest or bool(NEGATIVE_RE.search(text)))
    if neg and not pos:
        return "negative"
    if pos and not neg:
        return "positive"
    if pos and neg:
        return "neutral"                 # "we have a designer but how much?" — a human reads it
    return "neutral"


def intent_overrides() -> dict:
    """{address: intent} — the latest --intent mark per address."""
    out: dict = {}
    for r in _records(INTENTS_LOG):
        a = (r.get("address") or "").lower()
        if a and r.get("intent") in INTENTS:
            out[a] = r["intent"]
    return out


def intent_of(rec: dict, overrides: dict | None = None) -> str:
    """The intent of a logged reply: an opt-out is negative whatever was said before (the mark is per address and
    an earlier "how much?" must not make a later STOP read positive — 2026-11-08 review); else the mission's mark
    for its address if any, else what was logged, else a fresh keyword read of the stored text (records from
    before 2026-11-08 carry none)."""
    if rec.get("opted_out"):
        return "negative"
    ov = intent_overrides() if overrides is None else overrides
    for k in ("prospect", "from"):
        a = (rec.get(k) or "").lower()
        if a and a in ov:
            return ov[a]
    if rec.get("intent") in INTENTS:
        return rec["intent"]
    return classify_intent(rec.get("subject", ""), rec.get("unquoted") or rec.get("body") or "")


def mark_intent(addr: str, intent: str, why: str = "") -> dict:
    a = (addr or "").strip().lower()
    if intent not in INTENTS:
        raise SystemExit(f"--intent takes one of {', '.join(INTENTS)}, got {intent!r}")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", a, re.I):
        raise SystemExit(f"not an email address: {addr!r}")
    rec = {"ts": now_iso(), "address": a, "intent": intent, "why": " ".join((why or "").split())[:160]}
    append_jsonl(INTENTS_LOG, rec)
    return rec


# ── state readers ────────────────────────────────────────────────────────────
def _records(path: Path) -> list[dict]:
    out = []
    if not path.exists():
        return out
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


def _sent() -> list[dict]:
    return [r for r in _records(SENT_LOG) if r.get("sent")]


def prospect_addresses() -> set:
    """Everyone we sent outreach to — seed probes (our own inboxes) excluded."""
    return {(r.get("to") or "").lower() for r in _sent() if r.get("to") and r.get("mode") != "seed"}


def our_message_ids() -> dict:
    """Message-ID → the address we sent it to (cold, follow-up and reply; never
    seed probes — a reply threaded on a seed is the owner answering himself)."""
    out = {}
    for r in _sent():
        mid = (r.get("message_id") or "").strip()
        if mid and r.get("to") and r.get("mode") != "seed":
            out[mid] = r["to"].lower()
    return out


def seed_inbox_addresses() -> set:
    """Inboxes the owner owns (env SEED_INBOXES) — never prospects, never replies."""
    out = set()
    for entry in os.getenv("SEED_INBOXES", "").split(";"):
        addr = entry.split("|")[0].strip().lower()
        if "@" in addr:
            out.add(addr)
    return out


def _hold_actions() -> dict:
    last = {}
    for r in _records(HOLDS_LOG):
        a = (r.get("address") or "").lower()
        if a:
            last[a] = r.get("action", "")
    return last


def held_addresses() -> set:
    """Ambiguous opt-outs waiting on a human — refused in EVERY send mode."""
    return {a for a, act in _hold_actions().items() if act == "hold"}


def replied_addresses() -> set:
    """Humans who wrote back (sender AND the prospect address they answered for)."""
    out = set()
    for r in _records(REPLIES_LOG):
        for k in ("from", "prospect"):
            v = (r.get(k) or "").lower()
            if v:
                out.add(v)
    return out


def opted_out_addresses() -> set:
    """Permanent hard refusals: certain opt-outs + human-confirmed ones."""
    out = set()
    for r in _records(REPLIES_LOG):
        if r.get("opted_out"):
            for k in ("from", "prospect"):
                v = (r.get(k) or "").lower()
                if v:
                    out.add(v)
    out |= {a for a, act in _hold_actions().items() if act == "optout"}
    return out


def bounced_addresses(kind: str = "hard") -> set:
    """Addresses a DSN named as undeliverable (hard by default)."""
    return {(r.get("address") or "").lower() for r in _records(BOUNCES_LOG)
            if r.get("address") and (kind is None or r.get("kind", "hard") == kind)}


def latest_inbound(addr: str):
    """Newest logged reply record from this address (for threading headers)."""
    addr = (addr or "").lower()
    recs = [r for r in _records(REPLIES_LOG) if (r.get("from") or "").lower() == addr]
    return recs[-1] if recs else None


def pending_replies() -> list[dict]:
    """Replies still awaiting OUR answer: latest inbound per sender with no
    sent reply-mode email after it. Opt-outs and held (ambiguous) addresses
    are excluded — held ones are the owner's to read first."""
    opted = opted_out_addresses()
    held = held_addresses()
    latest: dict[str, dict] = {}
    for r in _records(REPLIES_LOG):
        frm = (r.get("from") or "").lower()
        if not frm or r.get("opted_out") or frm in opted or frm in held:
            continue
        if (r.get("prospect") or "").lower() in opted:
            continue
        latest[frm] = r  # log is append-only chronological; last wins
    sent = _records(SENT_LOG)
    last_answer: dict[str, str] = {}
    for s in sent:
        if s.get("sent") and s.get("mode") == "reply":
            to = (s.get("to") or "").lower()
            last_answer[to] = max(last_answer.get(to, ""), s.get("ts") or "")
    out = []
    for frm, r in latest.items():
        if last_answer.get(frm, "") >= (r.get("ts") or ""):
            continue  # answered
        # a screenshot sent in an earlier, still-unanswered email must not vanish
        # behind their "did that come through?" follow-up
        atts, unreadable = [], 0
        for rr in _records(REPLIES_LOG):
            if (rr.get("from") or "").lower() == frm and (rr.get("ts") or "") > last_answer.get(frm, ""):
                atts += [a for a in (rr.get("attachments") or []) if a not in atts]
                unreadable += int(rr.get("unreadable_attachments") or 0)
        r = dict(r)
        r["attachments"] = atts
        if unreadable:
            r["unreadable_attachments"] = unreadable
        out.append(r)
    out.sort(key=lambda r: r.get("ts", ""))
    return out


def held_records() -> list[dict]:
    """One entry per held address: its latest reply record, or a stub when the
    hold came from elsewhere (a complaint, a manual hold)."""
    held = held_addresses()
    latest = {a: {"ts": "", "from": a, "prospect": a, "subject": "(no reply record)", "unquoted": ""} for a in held}
    for r in _records(REPLIES_LOG):
        frm = (r.get("from") or "").lower()
        if frm in held:
            latest[frm] = r
    return sorted(latest.values(), key=lambda r: r.get("ts", ""))


# ── message helpers ──────────────────────────────────────────────────────────
def _hdr(msg, name: str) -> str:
    try:
        v = msg.get(name, "")
        return str(v or "")
    except Exception:
        return ""


def _decoded(part) -> str:
    try:
        raw = part.get_payload(decode=True)
        if raw is None:
            return ""
        cs = part.get_content_charset() or "utf-8"
        try:
            return raw.decode(cs, errors="replace")
        except Exception:
            return raw.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    return htmllib.unescape(h)


def _body_text(msg) -> str:
    """Best-effort text of a message: first non-empty text/plain, else HTML → text."""
    plain, html_ = [], []
    try:
        parts = msg.walk() if msg.is_multipart() else [msg]
        for part in parts:
            ct = part.get_content_type()
            if ct == "text/plain":
                t = _decoded(part)
                if t.strip():
                    plain.append(t)
            elif ct == "text/html":
                t = _decoded(part)
                if t.strip():
                    html_.append(_html_to_text(t))
    except Exception:
        return ""
    return plain[0] if plain else (html_[0] if html_ else "")


def _all_text(msg) -> str:
    """Every text-bearing part concatenated (for address/diagnostic scans)."""
    out = []
    try:
        parts = msg.walk() if msg.is_multipart() else [msg]
        for part in parts:
            ct = part.get_content_type()
            if ct == "text/plain":
                out.append(_decoded(part))
            elif ct == "text/html":
                out.append(_html_to_text(_decoded(part)))
            elif ct in ("message/delivery-status", "message/feedback-report"):
                out.append(_ds_raw(part))
    except Exception:
        pass
    return "\n".join(out)


def _ds_raw(part) -> str:
    """Raw text of a message/delivery-status (or feedback-report) part."""
    try:
        pl = part.get_payload()
        if isinstance(pl, list):
            chunks = []
            for p in pl:
                try:
                    chunks.append(p.as_string())
                except Exception:
                    pass
            return "\n".join(chunks)
        if isinstance(pl, str):
            return pl
        return _decoded(part)
    except Exception:
        return ""


def _msg_date_iso(msg) -> str:
    """UTC ISO of the message's own Date header (bounce/complaint timestamps
    must be the EVENT time, not the scan time, or a backfill trips the gates)."""
    try:
        d = email.utils.parsedate_to_datetime(_hdr(msg, "Date"))
        if d is None:
            raise ValueError
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat()
    except Exception:
        return now_iso()


def _dedup_key(frm: str, msg, text: str) -> str:
    mid = _hdr(msg, "Message-ID").strip()
    if mid:
        return f"{frm}|{mid}"
    h = hashlib.sha1((_hdr(msg, "Date") + "|" + _hdr(msg, "Subject") + "|" + text[:500]).encode("utf-8", "replace")).hexdigest()[:16]
    return f"{frm}|nomid-{h}"


# image attachments (a screenshot of their registrar's DNS page, a photo for the
# site) are saved under the gitignored state dir so the mission can LOOK at them
ATTACH_DIR = STATE_DIR / "attachments"
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/pjpeg": ".jpg", "image/png": ".png",
               "image/x-png": ".png", "image/gif": ".gif", "image/webp": ".webp"}
UNREADABLE_TYPES = {"image/heic", "image/heif"}        # iPhone originals nothing here can open
INLINE_MIN_BYTES = 15 * 1024          # inline images below this are signature logos / tracking pixels
ATTACH_MAX_BYTES = 8 * 1024 * 1024
ATTACH_MAX_COUNT = 6


def _image_ext(part):
    """Extension for an image part, by content type or (octet-stream) by name."""
    ct = (part.get_content_type() or "").lower()
    if ct in IMAGE_TYPES:
        return IMAGE_TYPES[ct]
    name = (part.get_filename() or "").lower()
    if ct == "application/octet-stream" and name:
        for ext, out in ((".jpeg", ".jpg"), (".jpg", ".jpg"), (".png", ".png"), (".gif", ".gif"), (".webp", ".webp")):
            if name.endswith(ext):
                return out
    return None


def _is_unreadable_image(part) -> bool:
    ct = (part.get_content_type() or "").lower()
    name = (part.get_filename() or "").lower()
    return ct in UNREADABLE_TYPES or (ct == "application/octet-stream" and name.endswith((".heic", ".heif")))


def _leaf_parts(msg):
    """Every leaf part of THIS message — never descending into a forwarded
    message (message/rfc822), whose images are someone else's."""
    if (msg.get_content_type() or "").lower() == "message/rfc822":
        return
    if msg.is_multipart():
        pl = msg.get_payload()
        for p in (pl if isinstance(pl, list) else []):
            yield from _leaf_parts(p)
    else:
        yield msg


def save_attachments(msg, key: str) -> tuple[list[str], int]:
    """Save the message's image attachments; returns (paths, unreadable_count).
    Real attachments (Content-Disposition: attachment / a filename) are saved
    whatever their size; inline images only above INLINE_MIN_BYTES. Never
    raises — a bad part just isn't saved."""
    out: list[str] = []
    unreadable = 0
    try:
        frm = (key or "x").split("|")[0]
        stem = (re.sub(r"[^a-z0-9]+", "-", frm.lower()).strip("-")[:32] or "x") + "-" +             hashlib.sha1((key or "x").encode("utf-8", "replace")).hexdigest()[:10]
        explicit, inline = [], []
        for part in _leaf_parts(msg):
            if _is_unreadable_image(part):
                unreadable += 1
                continue
            ext = _image_ext(part)
            if not ext:
                continue
            disp = (part.get_content_disposition() or "").lower()
            if disp == "attachment" or (part.get_filename() and disp != "inline"):
                explicit.append((part, ext))
            else:
                inline.append((part, ext))
        for part, ext in explicit + inline:
            if len(out) >= ATTACH_MAX_COUNT:
                break
            try:
                raw = part.get_payload(decode=True)
            except Exception:
                continue
            if not raw or len(raw) > ATTACH_MAX_BYTES:
                continue
            if (part, ext) in inline and len(raw) < INLINE_MIN_BYTES:
                continue
            ATTACH_DIR.mkdir(parents=True, exist_ok=True)
            path = ATTACH_DIR / f"{stem}-{len(out) + 1}{ext}"
            path.write_bytes(raw)
            out.append(str(path))
    except Exception:
        pass
    return out, unreadable


def is_autoreply(msg, subject: str) -> bool:
    auto = _hdr(msg, "Auto-Submitted").strip().lower()
    if auto and auto != "no":
        return True
    prec = _hdr(msg, "Precedence").strip().lower()
    if prec in ("bulk", "junk", "auto_reply", "list"):
        return True
    for h in ("X-Auto-Response-Suppress", "X-Autoreply", "X-Autorespond", "X-Autoresponder"):
        if _hdr(msg, h):
            return True
    return bool(AUTO_SUBJ_RE.match(subject or ""))


def _is_dsn(msg, frm: str, subject: str) -> bool:
    ct = (msg.get_content_type() or "").lower()
    rt = str(msg.get_param("report-type", "") or "").lower()
    if ct == "multipart/report" and rt == "delivery-status":
        return True
    try:
        if msg.is_multipart() and any(p.get_content_type() == "message/delivery-status" for p in msg.walk()):
            return True
    except Exception:
        pass
    local = frm.split("@")[0] if "@" in frm else frm
    if DSN_LOCAL_RE.match(local):
        return True
    return bool(DSN_SUBJ_RE.search(subject or "")) and not frm.endswith("@" + SENDER_DOMAIN)


def _is_complaint(msg) -> bool:
    ct = (msg.get_content_type() or "").lower()
    rt = str(msg.get_param("report-type", "") or "").lower()
    if ct == "multipart/report" and rt == "feedback-report":
        return True
    try:
        return msg.is_multipart() and any(p.get_content_type() == "message/feedback-report" for p in msg.walk())
    except Exception:
        return False


def _is_provider_notice(frm: str, subject: str, text: str) -> bool:
    dom = frm.split("@")[-1] if "@" in frm else ""
    if not any(dom == d or dom.endswith("." + d) for d in PROVIDER_DOMAINS):
        return False
    local = frm.split("@")[0]
    if DSN_LOCAL_RE.match(local):
        return False
    if PROVIDER_PROMO_RE.search(subject or ""):
        return False   # a marketing mail from the registrar is not an abuse notice
    if PROVIDER_RE.search(subject or ""):
        return True
    return local in ("abuse", "support", "security", "legal", "compliance", "noreply", "no-reply",
                     "alerts", "notifications", "postmaster") and bool(PROVIDER_RE.search((text or "")[:3000]))


def parse_dsn(msg, prospects: set) -> list[dict]:
    """RFC 3464: one entry per recipient in message/delivery-status parts;
    otherwise a text fallback. Each: {address, kind, status, action, diagnostic}."""
    entries = []
    subject = _hdr(msg, "Subject")
    try:
        parts = list(msg.walk()) if msg.is_multipart() else [msg]
    except Exception:
        parts = [msg]
    for part in parts:
        if part.get_content_type() != "message/delivery-status":
            continue
        blocks = part.get_payload()
        if not isinstance(blocks, list):
            blocks = [email.message_from_string(str(blocks), policy=email.policy.default)]
        for blk in blocks:
            fin = _hdr(blk, "Final-Recipient") or _hdr(blk, "Original-Recipient")
            addr = fin.split(";", 1)[-1].strip().lower().strip("<>") if fin else ""
            orig = _hdr(blk, "Original-Recipient").split(";", 1)[-1].strip().lower().strip("<>")
            action = _hdr(blk, "Action").strip().lower()
            status = _hdr(blk, "Status").strip()
            diag = _hdr(blk, "Diagnostic-Code").strip()
            if not addr and not status and not action:
                continue  # the per-message block (Reporting-MTA etc.)
            if action in ("delivered", "relayed", "expanded"):
                continue
            kind = "soft" if (action == "delayed" or status.startswith("4")) else "hard"
            if not addr and orig:
                addr = orig
            if addr not in prospects and orig in prospects:
                addr = orig
            entries.append({"address": addr if addr in prospects else (addr or ""),
                            "attributed": addr in prospects, "kind": kind, "status": status,
                            "action": action, "diagnostic": diag[:300]})
    if entries:
        return entries
    # ── fallback: no delivery-status part (Namecheap/Postfix plain-text bounces)
    text = _all_text(msg)
    low = text.lower()
    hits = sorted(p for p in prospects if p in low or p in subject.lower())
    if not hits:
        # the attached original's To: header, if the bounce carried it
        for part in parts:
            if part.get_content_type() == "message/rfc822":
                try:
                    inner = part.get_payload()[0]
                    to = email.utils.parseaddr(_hdr(inner, "To"))[1].lower()
                    if to in prospects:
                        hits = [to]
                except Exception:
                    pass
        if not hits:
            m = re.search(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", text)
            hits = [m.group(0).lower()] if m else []
    # an enhanced status never sits inside a dotted quad: "host mx[64.4.5.100] said: 550 5.7.1 …"
    # used to read as status 4.5.100 (a deferral) and lose the 5.7.1 after it
    status_m = re.search(r"(?<![\d.])([245]\.\d\.\d{1,3})(?![\d.])", text)
    status = status_m.group(1) if status_m else ""
    soft = bool(re.search(r"delay|deferred", subject, re.I)) or (status.startswith("4")) or \
        (bool(SOFT_TEXT_RE.search(text)) and not (status.startswith("5") or HARD_TEXT_RE.search(text)))
    diag_m = re.search(r"(?im)^.*\b(5\.\d\.\d+|4\.\d\.\d+|\b5[0-9]{2}\b).*$", text)
    diag = (diag_m.group(0).strip() if diag_m else "")[:300]
    for addr in hits or [""]:
        entries.append({"address": addr if addr in prospects else "", "attributed": addr in prospects,
                        "kind": "soft" if soft else "hard", "status": status, "action": "delayed" if soft else "failed",
                        "diagnostic": diag})
    return entries


def _reputation_text(entries: list[dict], text: str) -> str:
    """The reputation-shaped diagnostic in a DSN, or '' — scoped like ramp.REPUTATION_RE."""
    try:
        import ramp
        rx = ramp.REPUTATION_RE
    except Exception:
        return ""
    for e in entries:
        blob = f"{e.get('status', '')} {e.get('diagnostic', '')}"
        if rx.search(blob):
            return blob.strip()[:160]
    m = rx.search(text or "")
    if m:
        s = max(0, m.start() - 60)
        return re.sub(r"\s+", " ", text[s:m.end() + 100]).strip()[:160]
    return ""


def _trip(reason: str, **kw):
    try:
        import ramp
        return ramp.trip_cooldown(reason, **kw)
    except Exception as e:
        print(f"  (could not write ramp cool-down: {e})", file=sys.stderr)
        return None


def _rejection_trips(address: str, hint: str = "") -> tuple[bool, str]:
    """Does a reputation-shaped DSN (already logged to bounces.jsonl) cool the
    ramp? ramp.rejection_should_trip: a gatekeeper's rejection at once (the MX
    cache, a one-domain lookup, or the remote's own words in `hint`), a small
    receiver's only once rejection_trip_receivers distinct receivers have said
    so inside the window (one cPanel box restarted every mailbox from the floor,
    2026-09-29). Fails CLOSED: if the rule itself errors, it trips as before."""
    try:
        import ramp
        return ramp.rejection_should_trip(address, hint=hint)
    except Exception as e:
        return True, f"could not evaluate the rejection rule ({type(e).__name__}) — tripping to be safe"


def match_prospect(msg, frm: str, subject: str, prospects: set, mids: dict, sent_subjects: dict) -> str:
    """Which prospect address this inbound belongs to ('' = not ours)."""
    if frm in prospects:
        return frm
    refs = (_hdr(msg, "In-Reply-To") + " " + _hdr(msg, "References"))
    for tok in re.findall(r"<[^>]+>", refs):
        if tok in mids:
            return mids[tok]
    # same non-freemail domain + "Re: <our subject to that domain>"
    dom = frm.split("@")[-1] if "@" in frm else ""
    if dom and dom not in FREEMAIL and re.match(r"^\s*re:", subject or "", re.I):
        base = re.sub(r"^\s*(re|fwd?):\s*", "", subject, flags=re.I).strip().lower()
        for p, subs in sent_subjects.items():
            if p.endswith("@" + dom) and base in subs:
                return p
    return ""


# ── the scan ─────────────────────────────────────────────────────────────────
SCAN_STATE = STATE_DIR / "imap_scan.json"     # {mailbox id: {"ok", "rc", "ts"}} — the last gate fire's login per mailbox


def _record_scan(mb_id: str, rc: int) -> None:
    """What the health check reads: a mailbox whose IMAP login failed on the
    last gate fire is one whose replies nobody is seeing (the Google three
    joined on 2026-09-18; their inboxes now hold every reply to the old
    addresses, so a silent login failure there would hide Carole's yes)."""
    try:
        from lib.state import read_json, write_json
        cur = read_json(SCAN_STATE, {}) or {}
        cur[mb_id] = {"ok": rc == 0, "rc": rc, "ts": now_iso()}
        write_json(SCAN_STATE, cur)
    except Exception:
        pass


def scan() -> int:
    """Scan every configured mailbox's INBOX. One mailbox failing to log in is
    reported and skipped; rc 3 only if none could be scanned."""
    prospects = prospect_addresses()
    if not prospects:
        print("No sent outreach yet — nothing to match replies against.")
        return 0
    ok = failed = 0
    for mb in MBX.mailboxes():
        pw = MBX.password(mb)
        if not pw:
            print(f"[{mb['id']}] skipped — no password in clawbot.env ({mb['password_env']})")
            failed += 1
            continue
        host, port, user = MBX.imap_settings(mb)
        rc = scan_mailbox(mb, host, port, user, pw, prospects)
        _record_scan(mb["id"], rc)
        if rc == 0:
            ok += 1
        else:
            failed += 1
    if ok == 0 and failed:
        print("REFUSED — no mailbox could be scanned (passwords / IMAP).")
        return 3 if any(MBX.password(m) for m in MBX.mailboxes()) else 2
    return 0


def scan_mailbox(mb: dict, host: str, port: int, user: str, pw: str, prospects: set) -> int:
    mids = our_message_ids()
    sent_subjects: dict[str, set] = {}
    for r in _sent():
        if r.get("mode") == "seed":
            continue
        sent_subjects.setdefault((r.get("to") or "").lower(), set()).add(
            re.sub(r"^\s*(re|fwd?):\s*", "", r.get("subject", "") or "", flags=re.I).strip().lower())
    seen = {r.get("key", "") for r in _records(REPLIES_LOG)}
    seen |= {r.get("key", "") for r in _records(BOUNCES_LOG)}
    seen |= {r.get("key", "") for r in _records(AUTOREPLIES_LOG)}
    seen |= {r.get("key", "") for r in _records(COMPLAINTS_LOG)}
    seen |= {r.get("key", "") for r in _records(PROVIDER_LOG)}
    now_dt = datetime.now(timezone.utc)
    new_replies, opt_outs, held, bounces, autos, complaints, notices, errors = [], [], [], [], [], [], [], 0

    try:
        M = imaplib.IMAP4_SSL(host, port, timeout=60)      # a hung server must not stall the 30-minute gate
        M.login(user, pw)
        M.select("INBOX")
        since = (now_dt - timedelta(days=21)).strftime("%d-%b-%Y")
        typ, data = M.search(None, f'(SINCE {since})')
        nums = data[0].split() if data and data[0] else []
    except Exception as e:
        print(f"[{mb['id']}] IMAP error: {e}")
        return 3
    own = MBX.own_addresses() | seed_inbox_addresses()

    for num in nums:
        try:
            typ, md = M.fetch(num, "(RFC822)")
            if not md or not md[0] or not isinstance(md[0], tuple):
                continue
            msg = email.message_from_bytes(md[0][1], policy=email.policy.default)
            frm = email.utils.parseaddr(_hdr(msg, "From"))[1].lower()
            subject = _hdr(msg, "Subject")
            if frm in own:
                continue  # our own sent copies / self-tests (any of our mailboxes)
            prospect = match_prospect(msg, frm, subject, prospects, mids, sent_subjects)

            # 1. a prospect (or their other mailbox) wrote back — replies beat every
            #    other bucket so a "Re: your delivery page" or a postmaster@ owner
            #    is never mistaken for a bounce.
            if prospect and not (DSN_LOCAL_RE.match(frm.split("@")[0]) and frm not in prospects):
                text = _body_text(msg)
                key = _dedup_key(frm, msg, text)
                if key in seen:
                    continue
                seen.add(key)
                if is_autoreply(msg, subject):
                    rec = {"ts": now_iso(), "key": key, "from": frm, "prospect": prospect, "mailbox": mb["id"],
                           "subject": subject, "date": _hdr(msg, "Date"), "snippet": strip_quoted(text)[:300]}
                    append_jsonl(AUTOREPLIES_LOG, rec)
                    autos.append(rec)
                    continue
                unq = strip_quoted(text)
                verdict = classify_optout(subject, unq)
                rec = {"ts": now_iso(), "key": key, "from": frm, "prospect": prospect, "mailbox": mb["id"],
                       "subject": subject, "opted_out": verdict == "optout",
                       "needs_review": verdict == "review",
                       "intent": "negative" if verdict == "optout" else classify_intent(subject, unq),
                       "message_id": _hdr(msg, "Message-ID"), "date": _hdr(msg, "Date"),
                       "body": text[:BODY_KEEP], "unquoted": unq[:1000]}
                atts, unreadable = ([], 0) if verdict == "optout" else save_attachments(msg, key)
                rec["attachments"] = atts
                if unreadable:
                    rec["unreadable_attachments"] = unreadable   # HEIC etc. — ask for a screenshot/JPG
                append_jsonl(REPLIES_LOG, rec)
                if verdict == "review":
                    append_jsonl(HOLDS_LOG, {"ts": now_iso(), "address": frm, "action": "hold",
                                             "reason": f"bare stop-word in a longer reply: {subject[:80]}"})
                    if prospect != frm:
                        append_jsonl(HOLDS_LOG, {"ts": now_iso(), "address": prospect, "action": "hold",
                                                 "reason": f"held via {frm}"})
                    held.append(rec)
                elif verdict == "optout":
                    opt_outs.append(rec)
                else:
                    new_replies.append(rec)
                continue

            # 2. complaints (feedback loop) — the signal that actually kills a domain
            if _is_complaint(msg):
                text = _all_text(msg)
                key = _dedup_key(frm, msg, text)
                if key in seen:
                    continue
                seen.add(key)
                low = text.lower()
                hits = sorted(p for p in prospects if p in low)
                m = re.search(r"(?im)^original-rcpt-to:\s*(\S+)", text)
                if not hits and m:
                    hits = [m.group(1).strip("<>").lower()]
                for addr in hits or [""]:
                    rec = {"ts": _msg_date_iso(msg), "key": key, "address": addr if addr in prospects else "",
                           "reporter": frm, "subject": subject, "snippet": text[:600], "mailbox": mb["id"]}
                    append_jsonl(COMPLAINTS_LOG, rec)
                    complaints.append(rec)
                    if addr:
                        append_jsonl(HOLDS_LOG, {"ts": now_iso(), "address": addr, "action": "optout",
                                                 "reason": "spam complaint (feedback loop)"})
                _trip(f"spam complaint via feedback loop from {frm}", mailbox=mb["id"])
                continue

            # 3. provider abuse / lock / limit notices → cap 0 until a human clears
            text_p = _body_text(msg)
            if _is_provider_notice(frm, subject, text_p):
                key = _dedup_key(frm, msg, text_p)
                if key in seen:
                    continue
                seen.add(key)
                rec = {"ts": _msg_date_iso(msg), "key": key, "from": frm, "subject": subject,
                       "snippet": text_p[:800], "mailbox": mb["id"]}
                append_jsonl(PROVIDER_LOG, rec)
                notices.append(rec)
                _trip(f"provider notice from {frm}: {subject[:100]}", cap=0, human_clear=True, mailbox=mb["id"])
                continue

            # 4. bounces / delivery-status notifications
            if _is_dsn(msg, frm, subject):
                text = _all_text(msg)
                key = _dedup_key(frm, msg, text)
                if key in seen:
                    continue
                seen.add(key)
                entries = parse_dsn(msg, prospects)
                ts = _msg_date_iso(msg)
                rep = _reputation_text(entries, text)
                for e in entries:
                    # `reporter` (the host that sent the notice) and `reputation` (the text
                    # the cool-down rule tripped on) ride on the record so ramp.reputation_rejections
                    # counts exactly what this scanner judged — hard or deferred alike
                    rec = {"ts": ts, "key": key, "address": e["address"], "attributed": e["attributed"],
                           "kind": e["kind"], "status": e["status"], "action": e["action"],
                           "diagnostic": e["diagnostic"], "subject": subject, "mailbox": mb["id"],
                           "reporter": frm, "reputation": rep,
                           "snippet": re.sub(r"\s+", " ", text)[:1200]}
                    append_jsonl(BOUNCES_LOG, rec)
                    bounces.append(rec)
                if rep:
                    try:
                        age_h = (now_dt - datetime.fromisoformat(ts)).total_seconds() / 3600
                    except Exception:
                        age_h = 0
                    if age_h <= 48:   # a backfilled week-old DSN is history, not an event
                        who = next((e.get("address") for e in entries if e.get("address")), "")
                        trips, why = _rejection_trips(who, rep)
                        if trips:
                            _trip(f"DSN reputation signal: {rep}", mailbox=mb["id"])
                        else:
                            print(f"  ⚠️  a receiver rejected us as spam — {why}: {rep[:100]}")
                continue
            # anything else (newsletters, DMARC aggregate reports, spam) is ignored
        except Exception as e:
            errors += 1
            print(f"  (skipped one message: {type(e).__name__}: {str(e)[:120]})", file=sys.stderr)
            continue
    try:
        M.logout()
    except Exception:
        pass

    # ── report ──
    print(f"[{mb['id']}] scanned {len(nums)} message(s) in {mb['address']}")
    if bounces:
        hard = sorted({b["address"] for b in bounces if b.get("address") and b.get("kind") == "hard"})
        soft = sorted({b["address"] for b in bounces if b.get("address") and b.get("kind") == "soft"})
        un = sum(1 for b in bounces if not b.get("address"))
        print(f"{len(bounces)} delivery notice(s) logged — hard: {len(hard)}"
              + (f" ({', '.join(hard)})" if hard else "") + f" · soft/delayed: {len(soft)}"
              + (f" · unattributed: {un}" if un else "")
              + ". Hard bounces are excluded from follow-ups; all feed the ramp's gates.")
    if complaints:
        print(f"🚨 {len(complaints)} SPAM COMPLAINT(s) via feedback loop — addresses suppressed, ramp cool-down tripped.")
    if notices:
        print(f"🚨 {len(notices)} PROVIDER NOTICE(s) from the mailbox host — cold sending is HELD at cap 0 "
              "until the owner reads it and runs `python3 agents/ramp.py --clear-cooldown`:")
        for n in notices:
            print(f"  ⛔ {n['from']} — {n['subject']}")
    if autos:
        print(f"{len(autos)} auto-reply/out-of-office notice(s) logged (not replies, not pending).")
    if opt_outs:
        print(f"{len(opt_outs)} OPT-OUT(s) — permanently suppressed, never contact again:")
        for r in opt_outs:
            print(f"  ✋ {r['from']}" + (f" (for {r['prospect']})" if r['prospect'] != r['from'] else "") + f" — {r['subject']}")
    if held:
        print(f"{len(held)} AMBIGUOUS repl{'y' if len(held) == 1 else 'ies'} HELD for the owner (a bare stop-word in a longer "
              "message). Refused in every send mode until he runs --clear-hold or --confirm-optout:")
        for r in held:
            print(f"  🟡 {r['from']} — {r['subject']}")
    if new_replies:
        n = len(new_replies)
        print(f"{n} new prospect repl{'y' if n == 1 else 'ies'} — HOT LEADS:")
        for r in new_replies:
            print(f"  ★ {r['from']}" + (f" (answering for {r['prospect']})" if r['prospect'] != r['from'] else "") + f" — {r['subject']}")
        print("Answer each one: `python3 agents/check_replies.py --pending` for the "
              "full bodies, then respond per agents/CLOSING_PLAYBOOK.md using "
              "`python3 agents/send_email.py --reply ...`. Money follows the "
              "closing gate in config.yaml.")
    if not any((bounces, complaints, notices, autos, opt_outs, held, new_replies)):
        print("No new prospect replies.")
    if errors:
        print(f"({errors} message(s) could not be parsed and were skipped — see stderr)")
    return 0


def show_pending(count_only: bool = False) -> int:
    pend = pending_replies()
    if count_only:
        print(len(pend))
        return 0
    if not pend:
        print("0 pending — every logged reply has been answered.")
        return 0
    print(f"{len(pend)} repl{'y' if len(pend) == 1 else 'ies'} awaiting our answer "
          "(oldest first, one JSON per line; `intent` is a keyword guess — set it after reading: "
          "python3 agents/check_replies.py --intent <addr> positive|neutral|negative):")
    ov = intent_overrides()
    for r in pend:
        r = dict(r)
        r["intent"] = intent_of(r, ov)
        try:
            from lib import experiment as EXPT
            # the arm their cold email actually WENT OUT in (the ledger's `variant`; a pre-test send is the link arm),
            # else the queue entry's — never a fresh hash for a thread that already exists (2026-11-08 review: half
            # of the pre-queue threads read "offer" although their email carried the link)
            a, src = EXPT.arm_with_source((r.get("prospect") or r.get("from") or "").lower())
            if a:
                r["link_test_arm"] = a      # "offer": their cold email had no link — the answer leads with it (REPLY_MISSION 4c0)
                r["link_test_arm_from"] = src   # sent | queued | queued-before-test | new
        except Exception:
            pass
        print(json.dumps(r, ensure_ascii=False))
    return 0


def show_held(count_only: bool = False) -> int:
    recs = held_records()
    if count_only:
        print(len(recs))
        return 0
    if not recs:
        print("0 held — no ambiguous opt-outs waiting on the owner.")
        return 0
    print(f"{len(recs)} HELD (the owner decides: --clear-hold <addr> = answer it · --confirm-optout <addr> = never again):")
    for r in recs:
        print(json.dumps({k: r.get(k) for k in ("ts", "from", "prospect", "subject", "unquoted", "attachments")}, ensure_ascii=False))
    return 0


def human_hold_action(addr: str, action: str) -> int:
    a = (addr or "").strip().lower()
    if not a or "@" not in a:
        print("need a valid address")
        return 1
    if a not in held_addresses() and action == "clear":
        print(f"{a} is not held.")
        return 1
    append_jsonl(HOLDS_LOG, {"ts": now_iso(), "address": a, "action": action, "reason": "human decision"})
    print(f"{a}: {'hold cleared — it will show as pending and can be answered' if action == 'clear' else 'confirmed OPT-OUT — permanently suppressed'}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pending", action="store_true",
                    help="list logged replies not yet answered (no IMAP; reads state)")
    ap.add_argument("--held", action="store_true", help="ambiguous opt-outs waiting on the owner")
    ap.add_argument("--count", action="store_true", help="with --pending/--held: print just the number")
    ap.add_argument("--clear-hold", metavar="ADDR", help="human: the held reply was NOT an opt-out")
    ap.add_argument("--confirm-optout", metavar="ADDR", help="human: the held reply WAS an opt-out")
    ap.add_argument("--intent", nargs=2, metavar=("ADDR", "INTENT"),
                    help="the reply mission's read of a reply after reading it: positive (interest, a price question, a yes, a "
                         "change ask) | neutral | negative (a decline, already handled, wrong business) — the report counts "
                         "positives per 100 prospects emailed")
    ap.add_argument("--why", default="", help="with --intent: their words, one line")
    args = ap.parse_args()
    if args.intent:
        rec = mark_intent(args.intent[0], args.intent[1], args.why)
        # the run log keeps the mark; the echo masks the address (two characters, no domain — deals.py prints a folder name)
        print(f"intent {rec['intent']}: {rec['address'][:2]}…" + (f" — {rec['why']}" if rec["why"] else ""))
        sys.exit(0)
    if args.clear_hold:
        sys.exit(human_hold_action(args.clear_hold, "clear"))
    if args.confirm_optout:
        sys.exit(human_hold_action(args.confirm_optout, "optout"))
    if args.held:
        sys.exit(show_held(count_only=args.count))
    if args.pending:
        sys.exit(show_pending(count_only=args.count))
    sys.exit(scan())
