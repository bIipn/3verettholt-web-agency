#!/usr/bin/env python3
"""Warm-up — how a new (or spam-held) mailbox earns the inbox, without a human.

A brand-new address lands in Gmail's spam even when the domain's SPF, DKIM and
DMARC are perfect: the address itself has no history. What builds history is
ordinary mail that gets opened, answered and pulled out of spam. This does
exactly that, using only inboxes the owner owns (SEED_INBOXES in clawbot.env):

  --tick    (every reply-gate fire) for each mailbox that needs warming — younger
            than warmup.days, or whose latest placement verdict is spam, or with
            fewer than warmup.inbox_streak clean probes since its last spam —
            send ONE short, natural note to a seed inbox (at most one note per
            tick, up to warmup.per_day per mailbox per weekday, inside
            warmup.hours_utc, never two within min_gap_minutes). Each note is
            recorded as a placement probe, so `seed_probe.py --check` resolves
            where it landed and the ramp gets a verdict every day, not weekly.
            The note is read back about a minute after sending (Gmail files at
            delivery — that first look is Gmail's verdict, before any human can
            move it). Then TEND the seed inboxes: a note that landed in spam is
            moved to the inbox (Gmail reads that as "not spam"), every note is
            marked read, and every warmup.reply_every-th note gets a short reply
            sent FROM the seed inbox — the strongest signal a mailbox can earn.
            Nobody should touch these notes by hand: a "Not spam" tap before the
            read forges an inbox verdict (seed_probe.py --observed fixes one).
  --status  what is warming, notes sent, where they landed, streak (--brief = one line)

Sends go through send_email.py --seed, whose only legal recipients are the
seed inboxes, so a prospect can never receive a warm-up note. The ramp keeps a
mailbox's cold sends at ZERO after a spam verdict until warmup.inbox_streak
consecutive probes land in the inbox — then it starts at the bottom tier.
State: agents/state/placement.jsonl (probes, shared with seed_probe.py) and
agents/state/warmup.jsonl (what was rescued / replied). Never prints passwords.
"""
from __future__ import annotations
import argparse
import email
import imaplib
import json
import random
import smtplib
import string
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from lib.config import CFG
from lib.state import STATE_DIR, append_jsonl, now_iso
from lib import mailboxes as MBX
import seed_probe as SP
import ramp

OUT = CFG.get("outreach", {}) or {}
_DEF = {"enabled": True, "days": 21, "per_day": 2, "reply_every": 2, "hours_utc": [14, 23],
        "min_gap_minutes": 90, "inbox_streak": 2, "weekdays_only": True}
W = {**_DEF, **(OUT.get("warmup") or {})}
WARM_LOG = STATE_DIR / "warmup.jsonl"

# ordinary notes between two people who know each other — nothing salesy, no links
SUBJECTS = ["quick one", "photos from Saturday", "that recipe", "Thursday still good?", "the lake",
            "before I forget", "coffee next week?", "the numbers from Tuesday", "checking in", "one more thing"]
BODIES = [
    "Hey — just circling back on this. Let me know what works for you and I'll sort the rest.\n\n— Your Name",
    "Morning! Finally got around to those photos from the weekend. I'll bring the rest by when I'm up that way.\n\n— Your Name",
    "Hi — quick one: does Thursday afternoon still work? Happy to move it if not.\n\n— Your Name",
    "Hey, thanks again for the other day. Meant to say the road past the lake is open again if you're heading up.\n\n— Your Name",
    "Hi — the recipe you asked about: it's the one with the rosemary, I'll write it out properly and send it over.\n\n— Your Name",
    "Hey — no rush on this, just didn't want it to slip. Talk soon.\n\n— Your Name",
    "Morning — coffee next week? I'm around Tuesday and Wednesday.\n\n— Your Name",
    "Hi — here are the numbers from Tuesday, roughly what we guessed. More when I have it.\n\n— Your Name",
]
REPLIES = ["Sounds good, thanks!", "Got it — appreciate you sending this over.", "Perfect, that works for me.",
           "Thanks! Talk soon.", "Great, see you then.", "Thanks for the heads up."]


WARM_OFF = "warm-up off (outreach.warmup.enabled / outreach.seed.enabled: false) — nothing sent, nothing tended"


def warming_on() -> bool:
    """Both flags must be on: the warm-up mails the seed inboxes, so the seed
    probe being off (no more test mail, 2026-10-04) switches it off too."""
    return bool(W.get("enabled", True)) and bool(SP.SEED.get("enabled", True))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _rows() -> list[dict]:
    if not WARM_LOG.exists():
        return []
    out = []
    for line in WARM_LOG.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def warm_sends(mb_id: str) -> list[dict]:
    """Every warm-up note this mailbox sent (pending or resolved), oldest first."""
    seen, out = set(), []
    for r in SP.records():
        if r.get("warm") and r.get("mailbox") == mb_id and r.get("token") and r["token"] not in seen \
                and r.get("result") != "send_failed":
            seen.add(r["token"])
            out.append(r)
    return out


def verdicts(mb_id: str) -> list[dict]:
    """Resolved placement verdicts (inbox / spam) for a mailbox, oldest first,
    across every seed inbox and both weekly probes and warm-up notes."""
    by_tok = {}
    for r in SP.records():
        if r.get("mailbox") == mb_id and r.get("result") in ("inbox", "spam") and r.get("token"):
            by_tok[r["token"]] = r
    return sorted(by_tok.values(), key=lambda r: r.get("sent_ts") or r.get("ts", ""))


def placement_state(mb_id: str) -> dict:
    v = verdicts(mb_id)
    last_spam = max((i for i, r in enumerate(v) if r["result"] == "spam"), default=-1)
    return {"latest": v[-1]["result"] if v else "", "spam_ever": last_spam >= 0,
            "streak": len(v) - last_spam - 1 if last_spam >= 0 else len(v), "verdicts": len(v)}


def seed_provider(seed: dict | str) -> str:
    return ramp.seed_operator(seed["address"] if isinstance(seed, dict) else seed)


DEAD_HOURS = 24        # a seed the server refused twice is retried after this long
UNPROVABLE_DAYS = 7    # an operator with notes nobody can read for this long stops counting


def _seed_dead(seed: dict, recs: list[dict]) -> bool:
    """A seed whose last two sends (from anyone) failed AT THE SERVER — AT&T
    refusing at SMTP, rc 4 — wastes a mailbox's turn every time it comes round.
    A send our own rails refused (rc 2: hourly cap, no password) says nothing
    about the seed and must not retire it. Two of our own SMTP-side failures
    in one busy hour (a Namecheap greeting timeout is rc 4 too) must not
    retire it for good either: the flag expires after DEAD_HOURS and the seed
    gets another try (review 2026-09-18)."""
    rows = [r for r in recs if r.get("seed") == seed["address"]
            and r.get("result") in ("pending", "inbox", "spam", "missing", "send_failed")]
    last = rows[-2:]
    if len(last) != 2 or not all(r.get("result") == "send_failed" and r.get("rc") == 4 for r in last):
        return False
    try:
        newest = datetime.fromisoformat(last[-1].get("ts", ""))
        if newest.tzinfo is None:
            newest = newest.replace(tzinfo=timezone.utc)
        return _now() - newest < timedelta(hours=DEAD_HOURS)
    except Exception:
        return True


def unprovable_operators(seeds: list[dict] | None = None, recs: list[dict] | None = None) -> dict:
    """{operator: why} — operators whose verdicts are not arriving from anyone:
    notes pending there longer than seed.give_up_after_hours (a login that
    fails leaves them pending forever) or repeated MISSING verdicts, and no
    verdict at all — machine or human — at that operator in UNPROVABLE_DAYS.
    Warming against such an operator can never settle, so every mailbox,
    the established primary included, would warm forever (review 2026-09-18).
    A human --observed --at verdict inside the window keeps it provable: an
    inbox read by hand is still an inbox read."""
    seeds = seeds if seeds is not None else SP.seed_inboxes()
    recs = recs if recs is not None else SP.records()
    give_up = timedelta(hours=int(SP.SEED.get("give_up_after_hours", 48)))
    now = _now()
    recent = now - timedelta(days=UNPROVABLE_DAYS)
    out = {}
    for sd in seeds:
        prov = seed_provider(sd)
        if prov in out:
            continue
        if _seed_dead(sd, recs):
            out[prov] = f"{prov}: the server refuses mail to its seed (retried after {DEAD_HOURS}h)"
            continue
        verdicts_recent = any((r.get("provider") or (seed_provider(r.get("seed", "")) if r.get("seed") else "")) == prov
                              and r.get("result") in ("inbox", "spam") and r.get("ts", "") >= recent.isoformat()
                              for r in recs)
        if verdicts_recent:
            continue
        by_tok = {}
        for r in recs:
            if r.get("seed") == sd["address"] and r.get("token"):
                by_tok[r["token"]] = r
        stale_pending = [r for r in by_tok.values() if r.get("result") == "pending"
                         and r.get("ts", "") < (now - give_up).isoformat()]
        missing = [r for r in by_tok.values() if r.get("result") == "missing" and r.get("ts", "") >= recent.isoformat()]
        if stale_pending or len(missing) >= 2:
            out[prov] = (f"{prov}: {len(stale_pending) + len(missing)} note(s) nobody has read in {UNPROVABLE_DAYS}d — "
                         f"add its seed password (seed_probe.py --check-seeds) or record what you see: "
                         f"seed_probe.py --observed <mailbox> inbox|spam --at {prov}")
    return out


def provable_seeds(seeds: list[dict] | None = None, recs: list[dict] | None = None) -> list[dict]:
    """The seeds a warm-up note can actually be judged at (or read by hand)."""
    seeds = seeds if seeds is not None else SP.seed_inboxes()
    recs = recs if recs is not None else SP.records()
    bad = unprovable_operators(seeds, recs)
    return [s for s in seeds if seed_provider(s) not in bad]


def unproven_operators(mb_id: str, seeds: list[dict] | None = None) -> list[tuple[str, str]]:
    """[(operator, why)] — every seeded operator where this mailbox has not yet
    landed inbox_streak times in a row. Placement is per operator (Gmail files
    us in the inbox while Yahoo files the same note in spam), so a mailbox is
    only proven at the operators it has been proven at — hey@ was 'established'
    by age with one Yahoo verdict to its name, and stopped warming there
    (2026-09-17)."""
    need = int(W["inbox_streak"])
    pp = ramp.provider_placement(mb_id)
    out, seen = [], set()
    for sd in provable_seeds(seeds):
        prov = seed_provider(sd)
        if prov in seen:
            continue
        seen.add(prov)
        v = pp.get(prov)
        if v is None:
            out.append((prov, f"never probed at {prov}"))
        elif v["blocked"] or v["clean_since"] < need:
            out.append((prov, f"{v['clean_since']}/{need} clean at {prov}"))
    return out


def needs_warming(mb: dict, today=None) -> tuple[bool, str]:
    st = placement_state(mb["id"])
    need = int(W["inbox_streak"])
    if st["latest"] == "spam":
        return True, "latest probe landed in spam"
    if st["spam_ever"] and st["streak"] < need:
        return True, f"{st['streak']}/{need} clean probes since the last spam"
    unproven = unproven_operators(mb["id"])
    if unproven:
        return True, "; ".join(why for _, why in unproven)
    age = ramp.domain_age_days(today, mb)
    if age < int(W["days"]):
        return True, f"mailbox is {age}d old (warms until {W['days']}d)"
    return False, "established"


def pick_seed(mb_id: str, seeds: list[dict]) -> dict | None:
    """Where this mailbox's next note should go: an operator it is not yet
    proven at — one it is BLOCKED at (latest verdict spam) before one never
    probed, and among those the one with the fewest notes since its last
    verdict there, so a block is worked off first and a lifetime of old notes
    never starves a newer operator (review 2026-09-18) — else plain rotation.
    A seed that cannot receive mail, or whose operator nobody can read, is
    skipped while it stays that way."""
    recs = SP.records()
    live = provable_seeds(seeds, recs)
    if not live:
        return None            # every seed is dead or unreadable: a note nobody can judge is a note not worth sending
    needed = {prov for prov, _ in unproven_operators(mb_id, live)}
    pool = [s for s in live if seed_provider(s) in needed] or live
    pp = ramp.provider_placement(mb_id)

    def last_verdict_ts(prov):
        return max((r.get("ts", "") for r in recs if r.get("mailbox") == mb_id and r.get("result") in ("inbox", "spam")
                    and (r.get("provider") or (seed_provider(r.get("seed", "")) if r.get("seed") else "")) == prov), default="")

    def key(s):
        prov = seed_provider(s)
        since = last_verdict_ts(prov)
        notes = sum(1 for r in recs if r.get("warm") and r.get("mailbox") == mb_id and r.get("seed") == s["address"]
                    and r.get("result") != "send_failed" and r.get("ts", "") > since)
        blocked = bool((pp.get(prov) or {}).get("blocked"))
        return (0 if blocked else 1, notes, live.index(s))
    return min(pool, key=key)


def _token(mb_id: str) -> str:
    rnd = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(5))
    return f"warm-{mb_id}-{_now().strftime('%Y%m%d')}-{rnd}"


def _note(token: str) -> tuple[str, str]:
    return random.choice(SUBJECTS), random.choice(BODIES) + f"\n\nref: {token}"


# ── sending ───────────────────────────────────────────────────────────────────
def tick(force: bool = False, only: str | None = None) -> int:
    """One gate fire: at most one warm-up note (pacing sleeps inside send_email),
    then tend the seed inboxes. The mailbox that has sent the FEWEST notes today
    goes first — in registry order the first warming mailbox starved every one
    after it (webdesign sat at zero notes while sales sent, 2026-09-14)."""
    if not warming_on():
        # the owner's call 2026-10-04: no more test mail to his own inboxes — nothing
        # sent, nothing tended (a rescue is a touch in his inbox too)
        print(WARM_OFF)
        return 0
    seeds = SP.seed_inboxes()
    if not seeds:
        print("warm-up: no seed inboxes — set SEED_INBOXES in clawbot.env")
        return 0
    now = _now()
    today = now.date()
    in_hours = True
    if not force:
        h0, h1 = (list(W.get("hours_utc") or [14, 23]) + [23])[:2]
        if W.get("weekdays_only", True) and now.weekday() >= 5:
            in_hours = False
        elif not (int(h0) <= now.hour < int(h1)):
            in_hours = False
    sent = 0
    if in_hours:
        import send_email
        cands = []
        for mb in MBX.mailboxes():
            if not MBX.password(mb) or (only and mb["id"] != only):
                continue
            need, why = needs_warming(mb, today)
            if not need:
                continue
            mine = warm_sends(mb["id"])
            n_today = len([r for r in mine if r.get("ts", "")[:10] == today.isoformat()])
            if n_today >= int(W["per_day"]):
                continue
            last = max((r.get("ts", "") for r in mine), default="")
            if last and not force:
                try:
                    if now - datetime.fromisoformat(last) < timedelta(minutes=int(W["min_gap_minutes"])):
                        continue
                except Exception:
                    pass
            cands.append((n_today, last, mb, why, len(mine)))
        cands.sort(key=lambda c: (c[0], c[1]))     # fewest notes today, then longest untouched
        for n_today, last, mb, why, n_all in cands:
            seed = pick_seed(mb["id"], seeds)
            if seed is None:
                bad = unprovable_operators(seeds)
                print(f"[{mb['id']}] no readable seed to warm at — " + ("; ".join(bad.values()) if bad else "every seed refused mail")
                      + " — nothing sent")
                continue
            token = _token(mb["id"])
            subject, body = _note(token)
            rc = send_email.send(seed["address"], subject, body, True, mailbox=mb["id"], seed=True)
            append_jsonl(SP.PLACEMENT_LOG, {"ts": now_iso(), "mailbox": mb["id"], "seed": seed["address"], "token": token,
                                            "result": "pending" if rc == 0 else "send_failed", "rc": rc,
                                            "warm": True, "why": why})
            print(f"[{mb['id']}] warm-up note → {seed['address'].split('@')[-1]} ({why}): "
                  f"{'sent' if rc == 0 else 'REFUSED rc=' + str(rc) + ' — the refusal reason is printed above'}")
            if rc == 0:
                sent += 1
                SP.quick_check({token})   # Gmail's verdict, read before a human can move the note; tend() below rescues a spam landing
                break          # one note per tick keeps the gate quick; the next fire takes the next mailbox
            # a refused mailbox must never block the others: fall through and try the next
    else:
        print("warm-up: outside the sending hours — tending only")
    tended = tend(seeds)
    print(f"WARMUP_SENT={sent} WARMUP_TENDED={tended}")
    return 0


# ── tending the seed inboxes ─────────────────────────────────────────────────
def _search(M, folder: str, token: str):
    """(uids, ok) — UIDs carrying the token in folder (writable select), via the
    same index-proof lookup the probe checker uses (seed_probe.find_uids)."""
    return SP.find_uids(M, folder, token, readonly=False)


def _rescue(M, token: str) -> bool:
    """Move OUR spam-landed note to the inbox — what Gmail records as 'not spam'.

    This runs inside a mailbox the owner actually reads, so it must only ever
    touch the one message it put there. It never calls plain EXPUNGE: EXPUNGE
    destroys EVERY \\Deleted message in the folder, including mail the owner
    deleted themselves and has not emptied yet. UID MOVE where the server has
    it, otherwise UID COPY and flag ours alone — an un-expunged copy is
    harmless, and destroying someone's mail is not."""
    for f in SP.SPAM_FOLDERS:
        uids, ok = _search(M, f, token)
        if not uids:
            continue
        moved = False
        for u in uids:
            try:
                typ, _ = M.uid("MOVE", u, "INBOX")
                if typ == "OK":
                    moved = True
                    continue
            except imaplib.IMAP4.abort:
                raise                 # the connection died: tend() skips the row and retries next fire
            except Exception:
                pass
            try:
                typ, _ = M.uid("COPY", u, "INBOX")
                if typ != "OK":
                    continue          # the copy failed: leave it alone, never flag it deleted
                M.uid("STORE", u, "+FLAGS", "(\\Deleted)")
                try:
                    M.uid("EXPUNGE", u)      # RFC 4315: ours only. Absent? leave it flagged.
                except imaplib.IMAP4.abort:
                    raise
                except Exception:
                    pass
                moved = True
            except imaplib.IMAP4.abort:
                raise
            except Exception:
                continue
        return moved
    return False


def _mark_read(M, token: str):
    """Mark the note read in the inbox; return its headers for a reply, or None."""
    uids, ok = _search(M, "INBOX", token)
    if not uids:
        return None
    try:
        n = uids[-1]
        M.uid("STORE", n, "+FLAGS", "(\\Seen)")
        typ, data = M.uid("FETCH", n, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT FROM)])")
        raw = b""
        for item in data or []:
            if isinstance(item, tuple) and len(item) > 1:
                raw += item[1]
        h = email.message_from_bytes(raw)
        return {"message_id": str(h.get("Message-ID", "")).strip(), "subject": str(h.get("Subject", "")).strip(),
                "from": str(h.get("From", "")).strip()}
    except imaplib.IMAP4.abort:
        raise
    except Exception:
        return None


def _smtp_host(imap_host: str) -> str:
    h = (imap_host or "").lower()
    if "gmail" in h:
        return "smtp.gmail.com"
    if h.startswith("imap."):
        return "smtp." + h[5:]
    return h


def _reply(seed: dict, hdr: dict, mb: dict) -> bool:
    """A short reply from the seed inbox back to the warming mailbox (threaded)."""
    try:
        msg = EmailMessage()
        msg["From"] = seed["address"]
        msg["To"] = mb["address"]
        subj = hdr.get("subject") or "hi"
        msg["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
        if hdr.get("message_id"):
            msg["In-Reply-To"] = hdr["message_id"]
            msg["References"] = hdr["message_id"]
        msg.set_content(random.choice(REPLIES) + "\n")
        with smtplib.SMTP_SSL(_smtp_host(seed["imap_host"]), 465, timeout=30) as s:
            s.login(seed["address"], seed["password"])
            s.send_message(msg)
        return True
    except Exception as e:
        print(f"[{mb['id']}] reply from {seed['address'].split('@')[-1]} failed: {type(e).__name__}")
        return False


def tend(seeds: list[dict] | None = None) -> int:
    if not warming_on():
        print(WARM_OFF)       # a rescue or a mark-read is a touch inside the owner's inbox too
        return 0
    seeds = seeds if seeds is not None else SP.seed_inboxes()
    by_addr = {s["address"]: s for s in seeds}
    done = {r.get("token") for r in _rows() if r.get("action") == "tended"}
    # seed_probe.py --check writes the verdict row without the warm flag, so
    # find warm-up tokens from the send rows and take each token's newest verdict
    recs = SP.records()
    warm_toks = {r["token"] for r in recs if r.get("warm") and r.get("token")}
    by_tok = {}
    for r in recs:
        if r.get("token") in warm_toks and r.get("result") in ("inbox", "spam"):
            by_tok[r["token"]] = r
    n = 0
    for tok, r in sorted(by_tok.items(), key=lambda kv: kv[1].get("ts", "")):
        if tok in done:
            continue
        sd = by_addr.get(r.get("seed"))
        mb = MBX.by_id(r.get("mailbox"))
        if not sd or not mb:
            continue
        moved, hdr = False, None
        try:
            M = imaplib.IMAP4_SSL(sd["imap_host"], sd["imap_port"], timeout=60)
            M.login(sd["address"], sd["password"])
            if r["result"] == "spam":
                moved = _rescue(M, tok)
            hdr = _mark_read(M, tok)
            try:
                M.logout()
            except Exception:
                pass
        except Exception as e:
            print(f"[{r.get('mailbox')}] seed inbox IMAP error: {type(e).__name__} — the note is tended next fire")
            continue
        idx = len([x for x in _rows() if x.get("action") == "tended" and x.get("mailbox") == r["mailbox"]])
        replied = bool(hdr) and int(W["reply_every"]) > 0 and idx % int(W["reply_every"]) == 0 and _reply(sd, hdr, mb)
        append_jsonl(WARM_LOG, {"ts": now_iso(), "action": "tended", "token": tok, "mailbox": r["mailbox"],
                                "seed": r["seed"], "landed": r["result"], "moved": moved, "replied": replied})
        print(f"[{r['mailbox']}] note landed in {r['result'].upper()}"
              + (" → moved to inbox" if moved else "") + (" · replied" if replied else ""))
        n += 1
    return n


# ── status ───────────────────────────────────────────────────────────────────
def status(brief: bool = False) -> int:
    today = _now().date()
    if not warming_on():
        print(WARM_OFF + "; every mailbox sends at its ramp cap (a young one starts at the bottom tier)")
        if brief:
            return 0
    parts, lines = [], []
    for mb in MBX.mailboxes():
        need, why = needs_warming(mb, today)
        st = placement_state(mb["id"])
        mine = warm_sends(mb["id"])
        newest = {}
        for r in SP.records():
            if r.get("token"):
                newest[r["token"]] = r.get("result")
        in_flight = sum(1 for r in mine if newest.get(r.get("token")) == "pending")   # abandoned / judged notes are not in flight
        tended = [x for x in _rows() if x.get("action") == "tended" and x.get("mailbox") == mb["id"]]
        line = (f"{mb['id']:<10} {'WARMING' if need else 'ready':<8} {why:<44} notes={len(mine)} "
                f"in_flight={in_flight} landed={st['latest'] or '-'} streak={st['streak']}/{W['inbox_streak']} "
                f"rescued={sum(1 for x in tended if x.get('moved'))} replied={sum(1 for x in tended if x.get('replied'))}")
        lines.append(line)
        if need:
            parts.append(f"{mb['id']}: {len(mine)} notes ({in_flight} in flight), "
                         f"{st['latest'] or 'no verdict'}, streak {st['streak']}/{W['inbox_streak']}")
    bad = unprovable_operators()
    if brief:
        print(f"{len(parts)} warming" + (" — " + "; ".join(parts) if parts else " — every mailbox is established")
              + (" · UNREADABLE " + "; ".join(bad.values()) if bad else ""))
        return 0
    print("\n".join(lines) if lines else "no mailboxes")
    for why in bad.values():
        print(f"⚠️  not counted — {why}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tick", action="store_true", help="send at most one warm-up note, then tend the seed inboxes")
    ap.add_argument("--force", action="store_true", help="with --tick: ignore hours / weekday / gap")
    ap.add_argument("--only", metavar="MAILBOX", help="with --tick: this mailbox only (diagnosing one that never sends)")
    ap.add_argument("--tend", action="store_true", help="only rescue / mark read / reply")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--brief", action="store_true")
    a = ap.parse_args()
    if a.tick:
        return tick(force=a.force, only=a.only)
    if a.tend:
        n = tend()
        print(f"WARMUP_TENDED={n}")
        return 0
    return status(brief=a.brief)


if __name__ == "__main__":
    sys.exit(main())
