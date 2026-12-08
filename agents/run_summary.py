#!/usr/bin/env python3
"""The Telegram run report every mission ends with — Your Name's template
(2026-10-28), the same six sections every time. The machine fills in the
numbers (the send ledger, Stripe state, the ramp); the mission supplies the
words (what shipped, who is on the line, the leads, the next steps).

  python3 agents/run_summary.py \\
      --update "Demo shipped + emailed: Juniper Ridge Farms — https://cuglohaj-rotje-farms.preview.youragency.com" \\
      --pending "Cojece Kernam — $800 quoted, no link yet" \\
      --opportunity "873 potential businesses identified (Made in Oklahoma)" \\
      --opportunity "Rawvup Cmirr + MC Lee ready for outreach" \\
      --step "Follow up with Chris for his page list" \\
      [--warn "..."] [--needs "what a human must do"] [--run "fallback headline"] [--title "web-design-agency"] [--preview]

  🤖 WEB DESIGN AGENCY — RUN REPORT
  📅 Oct 28, 2026

  ✅ Today's Results
  • 48 outreach emails sent today (every one with a demo · 40 cold · 8 follow-ups)
  • 12 sent in this run
  • 1 client paid — $800 collected
  • Revenue this week: $0
  • Demo shipped + emailed: Juniper Ridge Farms — https://…

  💼 Client Follow-up — 4 pending
  • Hillside Weaving Studio — waiting on them, our reply 2d ago
  • Lofwim Siepehe Company — replied today, waiting on us
  • Reyes Fencing — $600 balance link out 2d
  • Cojece Kernam — $800 quoted, no link yet

  📈 New Opportunities
  • 873 potential businesses identified (Made in Oklahoma)

  ⚠️ Needs Attention
  • 12 email sends remaining under today's limit of 60
  • 📞 Call Hillside Weaving Studio (812) 555-0142 — quoted, quiet 6d, 1 check-in sent
  • 1 email delivery system error today (Connection reset by peer)

  🎯 Next Steps
  • Follow up with Chris for his page list

  ✅ Overall: Outreach is running. No immediate manual intervention required.

Every list flag repeats. "sent in this run" is counted from the run marker
run_mission.sh writes (agents/state/current_run.json), with the mailboxes
when there are several; without one, --run is shown instead. The Client
Follow-up count is the clients the section names; a --pending that starts
with a client already listed (the name deals.py prints, or the contact on its
outreach.md "Prospect:" line) is folded into that row, and an --update that
is nothing but a send count the report computes is left out. No prospect address is ever printed — computed lines carry
none, and any address in the mission's words is masked. --preview prints and
sends nothing; without it the report goes to Telegram via notify.py and is
printed too, so the run log keeps a copy.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone

WEEK_DAYS = 7
STALE_LINK_DAYS = 21     # an unpaid link this old is probably a test or a withdrawn quote — say how to retire it
RUN_MARKER_HOURS = 8     # a run marker older than this belongs to an earlier run
MAX_UPDATES = 6
ADDR_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _one_line(s: str, limit: int = 400) -> str:
    s = ADDR_RE.sub("[address]", " ".join((s or "").split()))
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _lines(v) -> list[str]:
    if v is None:
        return []
    items = [v] if isinstance(v, str) else list(v)
    return [_one_line(x) for x in items if x and str(x).strip()]


# ── the mission's words beside the machine's numbers ──────────────────────────
NAME_SPLIT_RE = re.compile(r"\s+[—–-]\s+|:\s+")
SOFT_SPLIT_RE = re.compile(r"^(.*?)(?:,\s+|\s+\()(.+?)\)?$")      # "Cwvuw Gojzuj, waiting…" / "Cwvuw Gojzuj (waiting…)"
MONTHS = {"jan", "january", "feb", "february", "mar", "march", "apr", "april", "may", "jun", "june", "jul", "july", "aug",
          "august", "sep", "sept", "september", "oct", "october", "nov", "november", "dec", "december"}
STATUS_WORDS = {"waiting", "pending", "awaiting", "quote", "quoted", "follow", "followup", "check", "checkin", "hold",
                "update", "note", "todo", "still", "needs", "asked", "replied", "sent", "address"}


def _name_key(s: str) -> str:
    """'Tdu Bborpupr Farm — talking to his partner' → 'tdu bborpupr farm': the client a follow-up line is about.
    Accents fold ('Panadería' → 'panaderia'), a domain keeps its TLD apart ('embercoffee.com' → 'embercoffee com')."""
    import unicodedata
    head = NAME_SPLIT_RE.split(s or "", maxsplit=1)[0]
    head = "".join(c for c in unicodedata.normalize("NFKD", head) if not unicodedata.combining(c))
    head = re.sub(r"\.(com|net|org|us|biz|info|farm|shop|store)\b", r" \1", head.lower())
    k = re.sub(r"['’`.]", "", head).replace("&", " and ")
    k = " ".join(re.sub(r"[^a-z0-9]+", " ", k).split())
    return re.sub(r"^the ", "", k)


def _named(k: str) -> bool:
    """Does this key look like a client's name — not a status ('On hold — …', 'Waiting: …'), a date ('Nov 16: …'),
    a masked address or deals.py's 'a prospect' fallback? Only a name may fold one line into another."""
    w = k.split()
    if not w or w[0] in MONTHS or w[0] in STATUS_WORDS or k.startswith(("on hold", "a prospect")):
        return False
    if all(x.isdigit() for x in w):                    # "11-16: …", "14:00 — …"
        return False
    # "16 Nov: …" is a date; "218 Honey", "5th Stdeah Bar", "2d Acres", "007 Ranch" are clients
    return not (re.fullmatch(r"\d+(?:st|nd|rd|th)?", w[0]) and len(w) > 1 and w[1] in MONTHS)


def _squash(k: str) -> str:
    """'the siamjubp cuvzes company' / 'thesiamjubpcuvzescompany' / 't s sugar cakes' → one spelling."""
    s = re.sub(r"\s+(?:com|net|org|us|biz|info)$", "", k).replace(" ", "")
    s = re.sub(r"^the", "", s)
    return re.sub(r"(?:company|co|inc|llc|ltd)$", "", s)


def _same_client(a: str, b: str) -> bool:
    """Two name keys are one client: equal; one starts the other word for word ('tdu bborpupr' / 'tdu bborpupr
    farm') — never on a single shared word ('hollis' is not 'dana hollis'); or the same letters once spaces,
    a leading 'the' and a Co/Company/LLC are gone ('Thesiamjubpcuvzescompany' is 'The Siamjubp Cuvzes Co.')."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a.split(), b.split()), key=len)
    if len(short) >= 2 and long_[:len(short)] == short:
        return True
    sa, sb = _squash(a), _squash(b)
    return min(len(sa), len(sb)) >= 6 and sa == sb


def _split_note(n: str) -> tuple[str, str, bool]:
    """(the name part, what the note says about it, whether a separator was found)."""
    parts = NAME_SPLIT_RE.split(n, maxsplit=1)
    if len(parts) > 1:
        return parts[0], parts[1].strip(), True
    m = SOFT_SPLIT_RE.match(n)
    if m and _named(_name_key(m.group(1))):
        return m.group(1), m.group(2).strip(), True
    return n, "", False


def _add_note(line: str, note: str) -> str:
    return f"{line} · {note}" if note and note.lower() not in line.lower() else line


def _what_to_add(n: str, k: str, tail: str, has_sep: bool, matched: str) -> str:
    """The note's words for the row it joins: what follows the name when the name part IS that client ('Tdu Bborpupr
    Farm — back Nov 16' → 'back Nov 16'); the whole line when the name part says more than the name ('Tdu Bborpupr Farm
    is talking to his partner, back Nov 16' — the words after the client's name are the note)."""
    if k == matched or _squash(k) == _squash(matched) or len(k.split()) < len(matched.split()):
        return tail if has_sep else ""
    return n.strip()


def fold_pending(rows: list[str], notes: list[str], aliases: list[set[str]] | None = None) -> tuple[list[str], list[str]]:
    """(the computed rows with each --pending note about a client already on them folded in, the notes about
    clients the state cannot see). The mission is told never to repeat a name just to list it (MISSION step 6);
    when it does (Tdu Bborpupr Farm twice; Cwvuw Gojzuj beside his own Hillside Weaving Studio, 2026-11-12) the
    list still shows one row per client. `aliases[i]` are more name keys for rows[i] (the contact's own name).
    Nothing the mission wrote is ever dropped: a note folds into a row only when it starts with a name, and
    otherwise stands as its own row."""
    rows = list(rows)
    keys = [{_name_key(r)} | set((aliases or [set()] * len(rows))[i] if aliases and i < len(aliases) else set())
            for i, r in enumerate(rows)]
    extra: list[str] = []
    ekeys: list[str] = []
    for n in notes:
        head, tail, has_sep = _split_note(n)
        k = _name_key(head) if has_sep else _name_key(n)
        if _named(k):
            hit = next(((j, a) for j, ks in enumerate(keys) for a in sorted(ks) if _same_client(k, a)), None)
            if hit is None and not has_sep:            # "Muwgpi wants the lunch menu…" beside the row "Muwgpi — …"
                hit = next(((j, a) for j, ks in enumerate(keys) for a in sorted(ks)
                            if len(a.split()) == 1 and len(a) >= 4 and _named(a) and k.split()[0] == a), None)
            if hit is not None:
                i, matched = hit
                rows[i] = _add_note(rows[i], _what_to_add(n, k, tail, has_sep, matched))
                continue
            j = next((j for j, ek in enumerate(ekeys) if ek and _same_client(k, ek)), None)
            if j is not None:
                extra[j] = _add_note(extra[j], _what_to_add(n, k, tail, has_sep, ekeys[j]))
                continue
        if any(" ".join(n.lower().split()) == " ".join(x.lower().split()) for x in extra):
            continue                                   # the very same line twice
        extra.append(n)
        ekeys.append(k if _named(k) else "")
    return rows, extra


def contact_aliases(slug: str) -> set[str]:
    """The contact's own name from the client folder's 'Prospect: <Name>, …' line — the mission writes 'Cwvuw Gojzuj'
    where deals.py lists 'Hillside Weaving Studio'. Two words or more, never an address."""
    try:
        import deals
        text = (deals.CLIENTS_DIR / slug / "outreach.md").read_text(errors="replace")[:4000]
    except Exception:
        return set()
    out = set()
    for m in re.finditer(r"(?im)^\W*prospect\W*:\W*([^,(\n<\[—–·;|]+)", text):
        name = ADDR_RE.sub("", m.group(1)).strip(" *_-")
        k = _name_key(name)
        if "@" not in name and len(k.split()) >= 2 and _named(k):
            out.add(k)
            if " and " in k:                           # "Pam and Sfidi Wunaseugt" — Pam, or Steve, written alone with the surname
                first, rest = k.split(" and ", 1)
                if len(rest.split()) >= 2:
                    out |= {f"{first} {rest.split()[-1]}", rest}
    return out


# an --update that is nothing but a send count the report computes ("20 demo emails sent from the queue (hey 7, …)")
RESTATED_RE = re.compile(
    r"^\s*(\d+)\s+(?:(?:cold|demo|outreach|follow-?up|new|more|queued|real)\s+){0,3}"
    r"(?:e-?mails?|sends?|nudges?|follow-?ups?|check-?ins?)\s+(?:sent|went out|delivered)"
    r"(?:\s+(?:from the queue|today|so far|(?:in )?this run))*"
    r"\s*(?:\(\s*[a-z][\w-]*@?\s+\d+(?:\s*[,·]\s*[a-z][\w-]*@?\s+\d+)*\s*\))?\s*\.?\s*$")   # only a mailbox split in brackets


def _restates(line: str, counts: set[int]) -> bool:
    """A line that is ONLY a count the report computes, beside '20 outreach emails sent today' and '20 sent in this
    run': the mission is told never to type one. A line with a name, a link or anything else after the count stays."""
    m = RESTATED_RE.match(line or "")
    return bool(m) and int(m.group(1)) in counts


def _money(v) -> str:
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        f = 0.0
    return f"${f:,.0f}" if abs(f - round(f)) < 0.005 else f"${f:,.2f}"


def _age(ts: str, now: datetime) -> str:
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        d = (now - t).total_seconds() / 86400
    except Exception:
        return ""
    return f"{int(d)}d" if d >= 1 else f"{int(d * 24)}h"


def _local(now: datetime) -> datetime:
    """the owner reads this in California."""
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo("America/Los_Angeles"))
    except Exception:
        return now


def _when(iso: str) -> str:
    try:
        t = _local(datetime.fromisoformat(str(iso).replace("Z", "+00:00")))
        return f"{t:%b} {t.day} {t:%-I:%M %p}".replace(":00 ", " ")
    except Exception:
        return str(iso)[:16]


def header(title: str) -> str:
    t = (title or "web-design-agency").strip()
    kind = ("REPLY REPORT" if re.search(r"repl", t, re.I) else "PROSPECTING REPORT" if re.search(r"prospect", t, re.I)
            else "RUN REPORT")
    base = re.sub(r"\b(replies?|prospecting|prospects?)\b", "", t, flags=re.I).replace("-", " ").replace("_", " ")
    base = " ".join(base.split()).upper() or "WEB DESIGN AGENCY"
    return f"{base} — {kind}"


# ── money: what Stripe has seen and what is out there ─────────────────────────
def money_lines(now: datetime | None = None) -> tuple[dict, list[str]]:
    """({collected, clients, week, mrr, out, error}, the customer entries the state knows about)."""
    now = now or _now()
    try:
        import check_payments as cp
        ev = cp.events()
        prepared = cp.prepared()
    except Exception as e:
        return {"error": type(e).__name__}, []
    paid = [e for e in ev if e.get("event") == "paid" and e.get("mode") == "LIVE"]
    gone = {e.get("link_id") for e in ev if e.get("event") in ("paid", "unwatchable", "void", "released")}
    handled = {e.get("link_id") for e in ev if e.get("event") == "handled"}
    cutoff = (now - timedelta(days=WEEK_DAYS)).isoformat()
    unpaid = [p for p in prepared if p.get("link_id") and p.get("link_id") not in gone and p.get("mode") == "LIVE"]
    m = {"collected": sum(float(e.get("amount") or 0) for e in paid),
         "clients": len({(e.get("slug") or e.get("client") or "").lower() for e in paid if (e.get("slug") or e.get("client"))}),
         "week": sum(float(e.get("amount") or 0) for e in paid if (e.get("paid_at") or e.get("ts") or "") >= cutoff),
         "mrr": sum(float(e.get("amount") or 0) for e in paid if e.get("stage") == "care"),
         "out": sum(float(p.get("amount") or 0) for p in unpaid if (p.get("stage") or "full") != "care"),
         "links": len(unpaid)}
    customers = []
    # pay when live (the owner, 2026-11-18): sites up on our hosting with nothing paid — the after-live link's notice
    # and release date ride on its line; a site with no link yet gets a line of its own
    try:
        up_unpaid = cp.unpaid_live()
    except Exception:
        up_unpaid = []
    by_link = {r["link_id"]: r for r in up_unpaid if r.get("link_id")}
    for p in unpaid:
        stage = p.get("stage") or "full"
        what = {"first": "first-half link out", "balance": "balance link out", "care": "care-plan link out",
                "full": "payment link out"}.get(stage, f"{stage} link out")
        age = _age(p.get("ts", ""), now)
        old = age.endswith("d") and int(age[:-1]) >= STALE_LINK_DAYS
        r = by_link.get(p.get("link_id"))
        live_note = ""
        if r:
            live_note = (f", site live — unpaid notice sent, released {r['release_on']} unless paid" if r.get("noticed")
                         and r.get("release_on") else ", site live, unpaid")
        customers.append(f"{p.get('client') or p.get('slug') or 'client'} — {_money(p.get('amount'))}"
                         + ("/mo " if stage == "care" else " ") + what + (f" {age}" if age else "") + live_note
                         + (" (check_payments.py --void if never real)" if old and not r else ""))
    for r in up_unpaid:
        if r.get("link_id"):
            continue
        dep = _age(r.get("deployed_at") or "", now)
        customers.append(f"{r.get('client') or r.get('slug')} — site up on our hosting, nothing paid, no link yet"
                         + (f" ({dep} since deploy)" if dep else "")
                         + " — the you're-live note carries it (prepare_payment.py --after-live)")
    for e in paid:
        if e.get("link_id") in handled or e.get("stage") == "care":
            continue
        customers.append(f"{e.get('client') or e.get('slug') or 'client'} — paid {_money(e.get('amount'))}"
                         + (" on a VOIDED link — look at it" if e.get("voided")
                            else " on a RELEASED link — nothing delivered until the owner decides" if e.get("released")
                            else ", delivering"))
    return m, customers


def replies_waiting() -> int:
    try:
        import check_replies as cr
        return len(cr.pending_replies())
    except Exception:
        return 0


# ── the ledger: what actually went out ────────────────────────────────────────
def _ledger() -> list[dict]:
    try:
        from lib.state import STATE_DIR
        p = STATE_DIR / "outreach_sent.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text().splitlines():
            try:
                r = json.loads(line)
                if isinstance(r, dict):
                    out.append(r)
            except Exception:
                continue
        return out
    except Exception:
        return []


def run_started(now: datetime) -> str:
    """ISO start of the run in progress (run_mission.sh's marker), or ''."""
    try:
        from lib.state import STATE_DIR
        d = json.loads((STATE_DIR / "current_run.json").read_text())
        t = datetime.fromisoformat(str(d.get("started", "")).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t.isoformat() if timedelta(0) <= now - t <= timedelta(hours=RUN_MARKER_HOURS) else ""
    except Exception:
        return ""


def _local_day(ts: str) -> str:
    try:
        return _local(datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).date().isoformat()
    except Exception:
        return ""


def sends(now: datetime, since: str = "") -> dict:
    """Today's real sends by kind, failures, and this run's count. "Today" is
    the owner's Pacific day, the one the date line shows (the ramp's budget day is
    UTC; every daily run falls inside both)."""
    today = _local(now).date().isoformat()
    c = {"cold": 0, "followup": 0, "demo": 0, "reply": 0, "failed": 0, "run": 0, "run_replies": 0, "last_error": "", "ops": {}, "run_mb": {}, "offer": 0}
    try:
        import ramp
        mx = ramp.read_json(ramp.MX_CACHE, {}) or {}
        def who(a):                       # the real send looked the operator up and cached it — no lookups here
            return ramp.provider_of(a, mx)
    except Exception:
        def who(a):
            return "unresolved (no MX lookup yet)"
    for r in _ledger():
        mode = r.get("mode") or "cold"
        if mode not in ("cold", "followup", "reply") or _local_day(r.get("ts", "")) != today:
            continue                      # seeds and anything else are not outreach
        if not r.get("sent"):
            c["failed"] += 1
            c["last_error"] = str(r.get("error") or "")
            continue
        if mode == "reply":
            c["reply"] += 1
        else:
            c["cold" if mode == "cold" else "followup"] += 1
            # the sender logs demo: true/false on every row since 2026-10-30; older rows carry it only as the cold tier
            # (the 8 demo-carrying nudges of 2026-10-29 read as "follow-ups" with no demo)
            if (r.get("demo") if "demo" in r else r.get("tier") == "demo"):
                c["demo"] += 1
            elif r.get("variant") == "offer":
                c["offer"] += 1       # the link test's OFFER arm: the demo is built and offered, the link goes in the reply
            op = who((r.get("to") or "").lower())
            c["ops"][op] = c["ops"].get(op, 0) + 1
        if since and str(r.get("ts", "")) >= since:
            c["run"] += 1
            c["run_replies"] += mode == "reply"
            mb = str(r.get("mailbox") or "?")
            c["run_mb"][mb] = c["run_mb"].get(mb, 0) + 1
    return c


def _plain_error(err: str) -> str:
    """The human part of an SMTP error: '[Errno 104] Connection reset by peer' →
    'Connection reset by peer', "(454, b'4.7.0 Account is …')" → '4.7.0 Account is …'."""
    e = ADDR_RE.sub("[address]", err or "")
    m = re.search(r"\]\s*(.+)$", e) or re.search(r"b?'([^']+)'", e)
    return _one_line((m.group(1) if m else e).rstrip("')\" "), 60)


def _allowed() -> list[str]:
    try:
        import ramp
        return ramp.targeting_operators()
    except Exception:
        return []


def pending_clients(now: datetime) -> tuple[list[dict], str]:
    """(deals.pending_clients, '' or the error) — who replied and is neither closed nor paid."""
    try:
        import deals
        return deals.pending_clients(now), ""
    except Exception as e:
        return [], type(e).__name__


# ── who to call ───────────────────────────────────────────────────────────────
QUOTE_RE = re.compile(r"\$\s?(?:[5-9]\d{2}|[1-9],?\d{3})\b")     # a price from the tiers ($500 and up), as our reply wrote it
CALL_LOOKBACK_DAYS = 120
MAX_CALLS = 8
PHONE_RE = re.compile(r"(?<![\d.])\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b")     # a US number as a listing prints it


def call_list(now: datetime) -> list[dict]:
    """Deals a call from the owner moves and another email from the machine will not: a price is on the table
    (their thread.md carries it), the next word is theirs, and they did not ask us to wait. Email closed 1 of 11
    quotes by 2026-11-17 and the report said "nothing needs you" through all of them. Each row:
    {name, phone, why} — the phone is the business's own public number from its demo spec, never an address."""
    try:
        import deals
        rows = deals.pending_clients(now, stale_days=CALL_LOOKBACK_DAYS)
    except Exception:
        return []
    out = []
    for x in rows:
        slug = x.get("slug") or ""
        if not slug or x.get("waiting_on") != "them" or x.get("revisit_on") or x.get("revisit_due"):
            continue                       # ours to answer, or "we have a designer": not a call
        hold = str(x.get("hold_on") or "")
        if hold and hold > _local(now).date().isoformat():
            continue                       # they asked us to wait until a date: a promise is a promise
        folder = deals.CLIENTS_DIR / slug
        try:
            thread = (folder / "thread.md").read_text(errors="replace")[:400_000]
        except OSError:
            continue
        if not QUOTE_RE.search(thread):
            continue
        phone = ""
        try:
            spec = json.loads((folder / "demo.json").read_text())
            phone = next((str(sec.get("phone") or "") for sec in spec.get("sections") or []
                          if isinstance(sec, dict) and sec.get("type") == "visit"), "")
        except Exception:
            pass
        if not phone:                      # an older folder with no spec: the number our own notes recorded
            try:
                m = PHONE_RE.search((folder / "outreach.md").read_text(errors="replace")[:200_000])
                phone = m.group(0) if m else ""
            except OSError:
                pass
        n, days = int(x.get("check_ins") or 0), int(x.get("days") or 0)
        # first the quote nobody ever followed up (the warmest lead of autumn 2026 sat 62 days), then the ones a
        # call can still reach before the machine's last note, then the ones the machine has stopped writing to
        if n >= deals.MAX_CHECK_INS:
            rank, why = 2, f"both check-ins sent, quiet {days}d — the machine will not write again"
        elif days > deals.STALE_DAYS:
            rank, why = 0, f"quiet {days}d and never followed up"
        else:
            rank, why = 1, f"quiet {days}d" + (f", {n} check-in sent" if n else "")
        out.append({"name": x["name"], "phone": " ".join(phone.split()), "why": why, "days": days, "rank": rank})
    out.sort(key=lambda c: (c["rank"], c["days"]))
    return out


def call_lines(calls: list[dict]) -> list[str]:
    lines = [f"📞 Call {c['name']}" + (f" {c['phone']}" if c["phone"] else "") + f" — quoted, {c['why']}" for c in calls[:MAX_CALLS]]
    if len(calls) > MAX_CALLS:
        lines.append(f"📞 +{len(calls) - MAX_CALLS} more quoted and quiet: python3 agents/run_summary.py --calls")
    return lines


def reply_lines(now: datetime) -> list[str]:
    """Positive replies per 100 prospects emailed over the last seven days (the owner, 2026-11-08: the number every
    operator with real results judges by — "per 100 sends" in the trade means per 100 prospects in the sequence,
    and a prospect who got the cold email and a nudge is one, not two), and the link test's two arms while it
    runs. Never an address."""
    out = []
    try:
        import experiment as EX
        ps = EX.positives(now, days=7)["all"]
        if ps["sends"]:
            opt = f", {ps['opted_out']} opted out" if ps["opted_out"] else ""
            out.append(f"Replies this week: {ps['replied']} of {ps['sends']} prospects emailed ({ps['reply_pct']}%) — {ps['positive']} positive "
                       f"({ps['positive_per_100']} per 100){opt}")
        lt = EX.link_test()
        if lt.get("enabled") and any(v["sends"] for v in lt["arms"].values()):
            a, b = lt["arms"]["link"], lt["arms"]["offer"]
            out.append(f"Link test: link arm {a['sends']} sent · {a['replied']} replied · {a['positive']} positive | offer arm "
                       f"{b['sends']} sent · {b['replied']} replied · {b['positive']} positive — {lt['verdict']}")
    except Exception as e:
        out.append(f"Reply stats unreadable ({e})")
    return out


def queue_count() -> tuple[int | None, int]:
    """(demos built, checked and queued for the day's runs, the target) — None when unreadable."""
    try:
        import send_queue
        import ramp
        return len(send_queue.ready()), int((ramp.OUT.get("prospecting") or {}).get("queue_target", 60) or 60)
    except Exception:
        return None, 60


def _sending_day(now: datetime) -> bool:
    """Is the report's Pacific day one the window sends on (outreach.send_window_utc.weekdays)? A Friday or a
    weekend report must not promise 'N sends remaining' that cron never makes."""
    try:
        import ramp
        days = [int(d) for d in ((ramp.OUT.get("send_window_utc") or {}).get("weekdays") or [0, 1, 2, 3, 4])]
        return _local(now).date().weekday() in days
    except Exception:
        return True


def _day_closed(now: datetime, since: str = "") -> bool:
    """The day's budget is spent for good: this is the day's LAST run (its marker
    started at or after the last cron hour — an 18:00 run that ends after 21:00
    hands its leftover to the queued 21:00 run, so it is not closed) on a sending
    weekday, judged on the report's Pacific day (the last run can end after
    midnight UTC). With no marker, the hour alone decides."""
    try:
        import ramp
        hours = [int(h) for h in (ramp.RAMP.get("run_hours_utc") or [])]
        days = [int(d) for d in ((ramp.OUT.get("send_window_utc") or {}).get("weekdays") or [0, 1, 2, 3, 4])]
        if not hours:
            return False
        day = _local(now).date()
        last = datetime(day.year, day.month, day.day, max(hours), tzinfo=timezone.utc)
        if day.weekday() not in days or now < last:
            return False
        if since:
            start = datetime.fromisoformat(since)
            return start >= last
        return True
    except Exception:
        return False


# ── the ramp, in plain words ──────────────────────────────────────────────────
def _count(detail: str) -> int:
    m = re.search(r"\d+", detail or "")
    return int(m.group(0)) if m else 0


def _cooldown_why(reason: str) -> str:
    r = (reason or "").strip()
    if r.lower().startswith("spam complaint"):
        return "a spam complaint"
    if r.startswith(("SMTP:", "DSN reputation")) or re.search(r"spam|reputation|5\.7\.", r, re.I):
        return "a mail server rejected an email as likely spam"
    return _one_line(r, 60)


def gate_line(gate: str, st: str, d: str, mb: str = "") -> tuple[str, str]:
    """(one plain-English line for a gate that is not ok, why the volume is down or '')."""
    n = _count(d)
    s = "" if n == 1 else "s"
    cut = "halved" if st == "STEP-DOWN" else "held, not growing"
    if gate == "cooldown":
        if "PROVIDER HOLD" in d:
            return "Sending stopped — the mail host sent a notice (see Overall)", "a provider hold"
        m = re.search(r"cap (\d+) until (\S+)", d)
        why = _cooldown_why(d.split(" — ", 1)[1]) if " — " in d else ""
        return (f"Sending slowed to {m.group(1)} per mailbox until {_when(m.group(2))} PT" if m
                else "Sending slowed by a cool-down") + (f" ({why})" if why else ""), "a cool-down"
    if gate == "relay":
        return (f"The {mb}@ mailbox is resting a few hours — its mail host said 'temporarily unavailable'; "
                f"the other mailboxes carry the day"), ""
    if gate == "infra":
        return f"The {mb}@ mailbox could not send in the last 24h — its volume holds until a send goes through", ""
    if gate == "bounces":
        return f"{n} hard bounce{'' if n == 1 else 's'} this week — volume {cut}", "bounces"
    if gate == "soft_bounces":
        return f"{n} email{s} deferred by receiving servers recently — volume {cut}", "deferrals"
    if gate == "opt_outs":
        return f"{n} opt-out{s} this week — volume {cut}, follow-ups paused", "opt-outs"
    if gate == "complaints":
        return (f"{n} spam complaints in 14 days — sending at the floor, follow-ups paused" if st == "STOP"
                else "A spam complaint this week — volume halved, follow-ups paused"), "a spam complaint"
    if gate == "reply_floor":
        m = re.search(r"last (\d+)", d)
        k = m.group(1) if m else "100"
        if st == "HOLD":
            return f"No replies to the last {k} emails — volume held until the copy or targeting changes", "no replies"
        return f"No replies to the last {k} emails yet — the copy or targeting needs a look", ""
    if gate == "rejections":
        return "A receiver rejected an email as spam — logged, no slowdown", ""
    if gate == "smtp_failures":
        m = re.search(r"(\d+)/(\d+)", d)
        return (f"{m.group(1)} of {m.group(2)} sends failed at the mail host this week" if m
                else "Many sends failing at the mail host") + " — volume held", "send failures"
    return _one_line(f"{gate} {st}: {d}", 140), ""


def attention(s: dict | None) -> tuple[list[str], list[str]]:
    """(the Needs Attention lines the ramp itself raises, every reason the volume is down)."""
    if s is None:
        return ["Could not read today's sending budget — check the run log"], []
    out, reduced = [], []
    rows = [dict(g, mailbox="") for g in (s.get("gate_rows") or [])]
    for m in s.get("mailboxes") or []:
        rows += [dict(g, mailbox=m.get("id", "")) for g in (m.get("gate_rows") or [])]
    for g in rows:
        gate, st = g.get("gate"), str(g.get("status", "")).upper()
        if st in ("OK", "", "INFO", "CLAMP") or gate == "placement":
            continue              # placement is said once below, grouped by operator
        line, why = gate_line(gate, st, str(g.get("detail") or ""), g.get("mailbox", ""))
        if line not in out:       # the cool-down rides on every mailbox — say it once
            out.append(line)
        if why and why not in reduced:
            reduced.append(why)
    by_block: dict[tuple, list] = {}
    for m in s.get("mailboxes") or []:
        bp = tuple(sorted(m.get("blocked_providers") or []))
        if bp:
            by_block.setdefault(bp, []).append(m.get("id"))
    for bp, ids in sorted(by_block.items()):
        out.append(" ".join(f"{i}@" for i in ids) + f" in spam at {', '.join(bp)} — those prospects are skipped")
    return out, reduced


def zero_reply_buckets() -> list[str]:
    """Operators we still write to that have never answered (30+ sends)."""
    try:
        import ramp
        allowed = set(ramp.targeting_operators())
        out = []
        for name, r in sorted(ramp.by_provider().items(), key=lambda kv: -kv[1]["sent"]):
            if r["sent"] >= 30 and r["replied"] == 0 and not name.startswith("unresolved") and (not allowed or name in allowed):
                out.append(f"{name.title()}: {r['sent']} emails sent — no replies yet")
        return out[:2]
    except Exception:
        return []


# ── the message ───────────────────────────────────────────────────────────────
def ramp_status(now: datetime | None = None) -> dict | None:
    """The ramp's view of the REPORT day (Pacific, the day the sends line counts):
    the budget day is a UTC date, and a run that ends after midnight UTC would
    otherwise read tomorrow's untouched budget as today's."""
    try:
        import ramp
        return ramp.status(_local(now or _now()).date())
    except Exception:
        return None


def compose(run: str = "", updates=(), nxt=(), pending=(), warn=(), needs: str = "",
            title: str = "web-design-agency", now: datetime | None = None, steps=()) -> str:
    """The report body (the 🤖 header line is added by notify.send / main)."""
    now = now or _now()
    reply_run = bool(re.search(r"repl", title or "", re.I))
    status = ramp_status(now)
    m, customers = money_lines(now)
    since = run_started(now)
    c = sends(now, since)
    closed = status is not None and _day_closed(now, since)
    cap = int((status or {}).get("cap", 0) or 0)
    rem = int((status or {}).get("remaining", 0) or 0)
    used = int((status or {}).get("used_today", cap - rem) or 0)

    ln = _local(now)
    out = [f"📅 {ln:%b} {ln.day}, {ln.year}", "", "✅ Today's Results"]
    total = c["cold"] + c["followup"]
    if total:
        without = total - c["demo"] - c["offer"]
        if not without and not c["offer"]:
            how = "with a demo" if total == 1 else "every one with a demo"
        else:   # "38 with a demo, 2 offering it in the link test" — an offer-arm email is not one sent without a demo
            how = ", ".join(x for x in (f"{c['demo']} with a demo" if c["demo"] else "",
                                        f"{c['offer']} offering it in the link test" if c["offer"] else "",
                                        (f"{without} without" + ("" if c["demo"] else " a demo")) if without else "") if x)
        parts = [how,
                 f"{c['cold']} cold" if c["cold"] else "", f"{c['followup']} follow-up{'s' if c['followup'] != 1 else ''}" if c["followup"] else ""]
        out.append(f"• {total} outreach email{'s' if total != 1 else ''} sent today ({' · '.join(p for p in parts if p)})")
    else:
        out.append("• No outreach emails sent today yet")
    # Google only (the owner, 2026-10-28): who ran the mail of every inbox written to today
    allowed = _allowed()
    ops = c["ops"]
    outside = {k: v for k, v in ops.items() if allowed and k not in allowed and not k.startswith("unresolved")}
    unconfirmed = sum(v for k, v in ops.items() if k.startswith("unresolved"))
    if total and allowed and not outside and not unconfirmed:
        out.append(f"• All {total} went to Google-run inboxes" if set(ops) == {"google"} else
                   f"• All {total} went to inboxes on the targeting list ({', '.join(f'{k} {v}' for k, v in sorted(ops.items()))})")
    if closed and cap and used >= cap:
        out.append(f"• Today's full budget used: {used} of {cap} sends")
    if c["reply"]:
        out.append(f"• {c['reply']} repl{'y' if c['reply'] == 1 else 'ies'} to prospects sent today")
    out += [f"• {x}" for x in reply_lines(now)]
    if since:
        if reply_run:
            out.append(f"• {c['run_replies']} repl{'y' if c['run_replies'] == 1 else 'ies'} sent in this run")
        else:
            mbs = sorted(c["run_mb"].items(), key=lambda kv: (-kv[1], kv[0]))
            split = f" ({', '.join(f'{k} {v}' for k, v in mbs)})" if len(mbs) > 1 and "?" not in c["run_mb"] else ""
            out.append(f"• {c['run']} sent in this run{split}")
    elif run:
        out.append(f"• {_one_line(run)}")
    if m.get("error"):
        out.append(f"• Stripe numbers unreadable ({m['error']})")
    else:
        out.append(f"• {m['clients']} client{'s' if m['clients'] != 1 else ''} paid — {_money(m['collected'])} collected"
                   if m["collected"] else "• No payments yet")
        out.append(f"• Revenue this week: {_money(m['week'])}")
        if m["mrr"]:
            out.append(f"• Recurring: {_money(m['mrr'])}/mo")
        if m["out"]:
            out.append(f"• {_money(m['out'])} in payment links out")
        elif m["links"]:
            out.append(f"• {m['links']} payment link{'s' if m['links'] != 1 else ''} out")
    computed = {n for n in (total, c["cold"], c["followup"], c["demo"], c["run"]) if n}
    ups = [u for u in _lines(updates) if not _restates(u, computed)]
    out += [f"• {u}" for u in ups[:MAX_UPDATES]]
    if len(ups) > MAX_UPDATES:
        out.append(f"• +{len(ups) - MAX_UPDATES} more in the pickup file")

    # who is pending (the owner, 2026-10-30): open conversations from deals.py + unpaid links from the money
    # the count is the clients the section names (the owner read "10 pending" over 13 rows, 2026-11-12): open
    # conversations, links out and deliveries from state, and the mission's --pending for anyone the state cannot
    # see (a --pending about a client already listed is folded into that row). "N more replies waiting" is the reply
    # mission's backlog, not a client — a closed deal's last reply sits there until it is answered — so it is not counted
    pend, pend_err = pending_clients(now)
    waiting = max(0, replies_waiting() - sum(1 for x in pend if x["waiting_on"] == "us"))
    rows, extra = fold_pending([f"{x['name']} — {x['status']}" for x in pend] + customers, _lines(pending),
                               [contact_aliases(x.get("slug", "")) if x.get("slug") else set() for x in pend])
    n_pending = len(rows) + len(extra)
    out += ["", f"💼 Client Follow-up — {n_pending} pending" if n_pending else "💼 Client Follow-up"]
    follow = rows
    if waiting:
        follow.append(f"{waiting} {'more ' if pend else ''}repl{'y' if waiting == 1 else 'ies'} waiting on an answer")
    follow += extra
    out += [f"• {_one_line(x)}" for x in follow] or ["• No client conversations open right now"]   # every line masked, not only the mission's

    out += ["", "📈 New Opportunities"]
    q, target = queue_count()
    if q is not None:
        out.append(f"• Queue: {q} demo{'s' if q != 1 else ''} built, checked and ready to send"
                   + (f" (target {target} — full)" if q >= target else f" (target {target} — {target - q} short)"))
    out += [f"• {x}" for x in _lines(nxt)] or ([] if q is not None else ["• None logged this run"])

    out += ["", "⚠️ Needs Attention"]
    att, reduced = attention(status)
    lines = []
    if status is not None:
        if closed and used < cap:
            lines.append(f"Day closed at {used} of today's {cap} sends — {cap - used} unused")
        elif not closed and _sending_day(now):
            lines.append(f"{rem} email sends remaining under today's limit of {cap}")
    if outside:
        n = sum(outside.values())
        lines.append(f"{n} of today's {total} sends went to inbox{'es' if n != 1 else ''} outside the targeting list "
                     f"({', '.join(f'{k} {v}' for k, v in sorted(outside.items()))}) — the rail should have refused them; read the run log")
    if unconfirmed:
        lines.append(f"{unconfirmed} of today's {total} sends went to inbox{'es' if unconfirmed != 1 else ''} whose mail host was never "
                     f"confirmed — the rail refuses these since 2026-10-29; read the run log")
    if pend_err:
        lines.append(f"Could not read the client list ({pend_err}) — the pending count above is short")
    if c["failed"]:
        err = _plain_error(c["last_error"])
        lines.append(f"{c['failed']} email delivery system error{'s' if c['failed'] != 1 else ''} today" + (f" ({err})" if err else ""))
    calls = call_list(now)
    lines += call_lines(calls) + att + zero_reply_buckets() + _lines(warn)
    out += [f"• {x}" for x in lines] or ["• Nothing — all systems normal"]

    out += ["", "🎯 Next Steps"]
    out += [f"• {x}" for x in _lines(steps)] or ["• Continue contacting qualified business leads"]

    out.append("")
    k = len(calls)
    quiet = "No immediate manual intervention required."
    if k:      # a quote waiting on a call is the one thing the machine cannot do: never "nothing needs you" beside it
        quiet = f"{k} quoted deal{'s' if k != 1 else ''} need{'' if k != 1 else 's'} a call from you — email has done what it can."
    if needs and needs.strip():
        out.append(f"🔥 Overall: Needs you — {_one_line(needs)}")
    elif "a provider hold" in reduced:
        out.append("🔥 Overall: Sending is stopped until you read the mail host's notice, then run "
                   "python3 agents/ramp.py --clear-cooldown")
    elif status is None:
        out.append("⚠️ Overall: The sending budget could not be read — check the run log.")
    elif closed and used < cap:
        out.append(f"⚠️ Overall: Outreach ran under today's target — {used} of {cap} sent"
                   + (f" ({', '.join(reduced)})" if reduced else "") + f". {quiet}")
    elif reduced:
        out.append(f"⚠️ Overall: Outreach is running at reduced volume ({', '.join(reduced)}). {quiet}")
    else:
        out.append(f"{'📞' if k else '✅'} Overall: Outreach is running. {quiet}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="append", default=[], help="what shipped or moved, with its link (repeatable)")
    ap.add_argument("--pending", action="append", default=[], help="a client on the line the state cannot see yet (repeatable)")
    ap.add_argument("--opportunity", "--next", dest="opportunity", action="append", default=[],
                    help="a lead / vein / count of businesses found (repeatable)")
    ap.add_argument("--warn", action="append", default=[], help="anything that failed or needs watching (repeatable)")
    ap.add_argument("--step", action="append", default=[], help="a next step (repeatable)")
    ap.add_argument("--needs", default="", help="what a human must physically do; empty = 'No immediate manual intervention required.'")
    ap.add_argument("--run", default="", help="one line about this run, shown only when the run marker is missing")
    ap.add_argument("--title", default="web-design-agency")
    ap.add_argument("--preview", action="store_true", help="print only, send nothing")
    ap.add_argument("--calls", action="store_true", help="print who to call (quoted, quiet, not on hold) and exit — "
                    "the lines for the top of NEEDS-OWNER.md; sends nothing")
    a = ap.parse_args()
    if a.calls:
        calls = call_list(_now())
        for c in calls:
            print(f"📞 Call {c['name']}" + (f" {c['phone']}" if c["phone"] else "") + f" — quoted, {c['why']}")
        print(f"CALLS={len(calls)}" + ("" if calls else " — no quoted deal is waiting on a call"))
        return 0
    text = compose(a.run, a.update, a.opportunity, a.pending, a.warn, a.needs, title=a.title, steps=a.step)
    head = header(a.title)
    print(f"🤖 {head}\n{text}")
    if a.preview:
        return 0
    try:
        from notify import send
        ok = send(head, text)
    except Exception as e:
        print(f"[notify] FAILED: {type(e).__name__}")
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
