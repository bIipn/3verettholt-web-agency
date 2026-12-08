#!/usr/bin/env python3
"""Warm-up life cycle with a fake IMAP / SMTP / sender: who warms, one note per
tick, per-day cap, seed-only recipients, spam rescue + reply, and the ramp
holding a spam-landed mailbox at 0 until the clean streak."""
import contextlib, io, json, os, pathlib, sys, tempfile
from datetime import datetime, timedelta, timezone

sd = pathlib.Path(tempfile.mkdtemp(prefix="warmup-test-")); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
os.environ["SEED_INBOXES"] = "me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|apppw2"
for k in ("RAMP_NOW", "CLAWBOT_CONFIG"):
    os.environ.pop(k, None)
os.environ["SMTP_PASSWORD_T"] = "pw"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import warmup as WU, seed_probe as SP, ramp, send_email as SE  # noqa: E402
from lib import mailboxes as MBX  # noqa: E402

NOW = datetime.now(timezone.utc); TODAY = NOW.date()
def mkbox(i, age):
    return {"id": i, "address": f"{i}@youragency.com", "domain": "youragency.com", "from_name": "Your Name",
            "password_env": "SMTP_PASSWORD_T", "anchor_date": (TODAY - timedelta(days=age)).isoformat(),
            "enabled": True, "smtp_host": "", "imap_host": "", "orphan": False}
BOXES = [mkbox("hey", 30), mkbox("sales", 1), mkbox("webdesign", 1)]
MBX.mailboxes = lambda: BOXES
MBX.by_id = lambda i: next((b for b in BOXES if b["id"] == i), None)
MBX.password = lambda m: "pw"
MBX.primary = lambda: BOXES[0]
SP.SEED["enabled"] = True; WU.W["enabled"] = True   # the warm-up is the subject here; the live config has both OFF since 2026-10-04
SP.SEED["quick_check"] = False   # the ticks below resolve their notes by hand; the quick path has its own block at the end
WU.W["per_day"] = 2; WU.W["min_gap_minutes"] = 90   # the fixture below counts on two notes per mailbox per day
# hey@ is proven at EVERY seeded operator (inbox_streak clean at gmail and at yahoo) → established.
# One clean probe at one operator is not "established" any more: a mailbox is only proven where
# it has been proven (hey@ had one Yahoo verdict and stopped warming there, 2026-09-17).
_hey_rows = []
for i, seed in enumerate(["me@gmail.com", "me@gmail.com", "me2@yahoo.com", "me2@yahoo.com"]):
    t = (NOW - timedelta(days=2, hours=i)).isoformat()
    _hey_rows.append(json.dumps({"ts": t, "mailbox": "hey", "seed": seed, "token": f"seed-hey-ok{i}", "result": "inbox", "sent_ts": t}))
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")
SENDS = []
SE.send = lambda to, subj, body, do_send, **kw: SENDS.append({"to": to, "subject": subj, "body": body, "kw": kw}) or 0

def out(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()

checks = {}
# ── who warms ────────────────────────────────────────────────────────────────
checks["hey established: 2 clean at every seeded operator"] = WU.needs_warming(MBX.by_id("hey"), TODAY) == (False, "established")
# take one operator away and hey warms again — at that operator
(sd / "placement.jsonl").write_text("\n".join(_hey_rows[:2]) + "\n")
n, why = WU.needs_warming(MBX.by_id("hey"), TODAY)
checks["hey with no yahoo verdict warms, and says where"] = n and why == "never probed at yahoo"
checks["…and its next note goes to the yahoo seed, not round-robin"] = WU.pick_seed("hey", SP.seed_inboxes())["address"] == "me2@yahoo.com"
(sd / "placement.jsonl").write_text("\n".join(_hey_rows[:3]) + "\n")
checks["one clean at yahoo → 1/2, still warming there"] = WU.needs_warming(MBX.by_id("hey"), TODAY)[1] == "1/2 clean at yahoo"
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")
# seed choice spreads across unproven operators: one note already at gmail → the next goes to yahoo
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me@gmail.com", "token": "sn1", "result": "pending", "warm": True}) + "\n")
checks["one note already at gmail → the next note goes to yahoo"] = WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me2@yahoo.com"
# two sends OUR rails refused (rc 2 — hourly cap) say nothing about the seed: still yahoo
(sd / "placement.jsonl").open("a").write("\n".join(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me2@yahoo.com", "token": f"rail{i}", "result": "send_failed", "rc": 2}) for i in range(2)) + "\n")
checks["two sends OUR rails refused (rc 2) do not retire the seed"] = WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me2@yahoo.com"
# two sends the SERVER refused (rc 4 — AT&T at SMTP) retire it: back to gmail despite the spread
(sd / "placement.jsonl").open("a").write("\n".join(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me2@yahoo.com", "token": f"dead{i}", "result": "send_failed", "rc": 4}) for i in range(2)) + "\n")
checks["two sends the SERVER refused (rc 4) skip the seed"] = WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me@gmail.com"
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")
n, why = WU.needs_warming(MBX.by_id("sales"), TODAY)
checks["new mailbox warms — and says which operators it has never been seen at"] = n and why == "never probed at google; never probed at yahoo"

# ── review 2026-09-18: a retired seed comes back, a block is worked off first, an unreadable operator stops counting ──
# two server refusals (rc 4) a day old no longer retire the seed: yahoo is tried again
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me@gmail.com", "token": "sn1b", "result": "pending", "warm": True}) + "\n")
(sd / "placement.jsonl").open("a").write("\n".join(json.dumps({"ts": (NOW - timedelta(hours=30)).isoformat(), "mailbox": "sales", "seed": "me2@yahoo.com", "token": f"olddead{i}", "result": "send_failed", "rc": 4}) for i in range(2)) + "\n")
checks["two rc-4 refusals older than a day do not keep the seed retired"] = (
    not WU._seed_dead(SP.seed_inboxes()[1], SP.records()) and WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me2@yahoo.com")
# a BLOCKED operator (latest verdict spam) is worked off before a never-probed one, whatever the lifetime note counts
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")
for i in range(3):
    t = (NOW - timedelta(days=1, hours=i)).isoformat()
    (sd / "placement.jsonl").open("a").write(json.dumps({"ts": t, "mailbox": "sales", "seed": "me2@yahoo.com", "token": f"sy{i}", "result": "inbox" if i else "spam", "sent_ts": t, "warm": True}) + "\n")
checks["blocked at yahoo (latest spam, 3 notes there) beats never-probed google (0 notes)"] = (
    ramp.blocked_providers("sales") == ["yahoo"] and WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me2@yahoo.com")
# an operator whose notes nobody reads: 2 notes pending at yahoo for 3 days, no verdict there in 7d → not counted;
# hey (proven at google, 30d old) settles instead of warming forever, and the status names it
(sd / "placement.jsonl").write_text("\n".join(_hey_rows[:2]) + "\n")
for i in range(2):
    (sd / "placement.jsonl").open("a").write(json.dumps({"ts": (NOW - timedelta(days=3, hours=i)).isoformat(), "mailbox": "hey", "seed": "me2@yahoo.com", "token": f"void{i}", "result": "pending", "warm": True}) + "\n")
bad = WU.unprovable_operators()
rc_s, o_s = out(WU.status, brief=True)
checks["unreadable operator: named with the remedy, hey is established, the brief says UNREADABLE"] = (
    list(bad) == ["yahoo"] and "nobody has read" in bad["yahoo"] and "--at yahoo" in bad["yahoo"]
    and WU.needs_warming(MBX.by_id("hey"), TODAY) == (False, "established") and "UNREADABLE yahoo" in o_s)
checks["unreadable operator: no note is routed there"] = WU.pick_seed("sales", SP.seed_inboxes())["address"] == "me@gmail.com"
# every seed unreadable → no note at all, and the tick says why instead of sending into a void
for i in range(2):
    (sd / "placement.jsonl").open("a").write(json.dumps({"ts": (NOW - timedelta(days=3, hours=i)).isoformat(), "mailbox": "hey", "seed": "me@gmail.com", "token": f"voidg{i}", "result": "pending", "warm": True}) + "\n")
_old_g = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
(sd / "placement.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _old_g if not (r.get("result") == "inbox" and r.get("mailbox") == "hey")))
checks["no provable seed at all → pick_seed is None"] = WU.pick_seed("sales", SP.seed_inboxes()) is None
_n = len(SENDS)
rc_t, o_t = out(WU.tick, force=True, only="sales")
checks["tick with no readable seed sends nothing and names the reason"] = len(SENDS) == _n and "no readable seed to warm at" in o_t
(sd / "placement.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _old_g))
# one human --at verdict inside the window makes it readable again: hey warms at yahoo (1/2)
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": (NOW - timedelta(days=1)).isoformat(), "mailbox": "hey", "seed": "", "provider": "yahoo", "token": "seen-hey-yahoo", "result": "inbox", "sent_ts": NOW.isoformat(), "source": "human"}) + "\n")
checks["a human verdict at yahoo in the last 7d keeps it provable: hey warms there again"] = (
    WU.unprovable_operators() == {} and WU.needs_warming(MBX.by_id("hey"), TODAY) == (True, "1/2 clean at yahoo"))
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")

# ── ticks: one note per fire, per-day cap, seed-only, rotation ───────────────
for _ in range(5):
    out(WU.tick, force=True)
sent_boxes = [s["kw"]["mailbox"] for s in SENDS]
# fewest-notes-first: they alternate, so no mailbox can starve behind another
checks["one note per tick, starved mailbox first: alternating, then nothing"] = sent_boxes == ["sales", "webdesign", "sales", "webdesign"]
checks["only seed inboxes ever receive a note, seed mode, rotating per mailbox"] = all(s["kw"].get("seed") is True for s in SENDS) and [s["to"] for s in SENDS] == ["me@gmail.com", "me@gmail.com", "me2@yahoo.com", "me2@yahoo.com"]
checks["note carries the ref token and nothing salesy"] = all("ref: warm-" in s["body"] and "http" not in s["body"] for s in SENDS)
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
warm = [r for r in recs if r.get("warm")]
checks["four pending warm probes recorded"] = len(warm) == 4 and all(r["result"] == "pending" for r in warm)

# a mailbox whose sends are refused must never block the others
FAIL = {"on": True}
_ok_send = SE.send
SE.send = lambda to, subj, body, ds, **kw: 1 if (FAIL["on"] and kw.get("mailbox") == "sales") else _ok_send(to, subj, body, ds, **kw)
SENDS.clear()
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n")   # fresh day; hey stays proven
rc, o = out(WU.tick, force=True)
checks["a refused mailbox falls through to the next, never blocks it"] = "[sales]" in o and "REFUSED" in o and [s["kw"]["mailbox"] for s in SENDS] == ["webdesign"]
checks["a refused send is not counted as a note"] = WU.warm_sends("sales") == []
FAIL["on"] = False; SE.send = _ok_send
SENDS.clear()
rc, o = out(WU.tick, force=True, only="sales")
checks["--only targets one mailbox"] = [s["kw"]["mailbox"] for s in SENDS] == ["sales"]
# rebuild the four-note fixture the rest of the test walks through
(sd / "placement.jsonl").write_text("\n".join(_hey_rows) + "\n"); SENDS.clear()
for _ in range(4):
    out(WU.tick, force=True)

# ── resolve them with a fake IMAP: sales #1 lands in spam, the rest in the inbox ─
toks = {(r["mailbox"], r["seed"]): r["token"] for r in warm}
BOX = {"me@gmail.com": {"INBOX": [toks[("webdesign", "me@gmail.com")]], "[Gmail]/Spam": [toks[("sales", "me@gmail.com")]]},
       "me2@yahoo.com": {"INBOX": [toks[("sales", "me2@yahoo.com")], toks[("webdesign", "me2@yahoo.com")]], "Bulk Mail": []}}
SEEN, DELETED = set(), {}
# the seed inbox is a mailbox the owner actually reads: model a message HE deleted
# and has not emptied yet, so a blanket EXPUNGE would destroy it
BOX["me@gmail.com"]["[Gmail]/Spam"].append("owners-own-deleted-mail")
DELETED[("me@gmail.com", "[Gmail]/Spam")] = {"owners-own-deleted-mail"}
SUPPORTS_MOVE = {"yes": False}

class FakeIMAP:
    def __init__(self, h, p=993, timeout=None): self.user = None; self.cur = None
    def login(self, u, p): self.user = u
    def select(self, folder, readonly=False):
        f = folder.strip('"'); self.cur = f
        return ("OK" if f in BOX[self.user] else "NO"), [b""]
    def _msgs(self): return BOX[self.user].get(self.cur, [])
    def _uid_of(self, tok):
        return str(self._msgs().index(tok) + 1) if tok in self._msgs() else None
    def _tok(self, uid):
        i = int(uid) - 1
        m = self._msgs()
        return m[i] if 0 <= i < len(m) else None
    # legacy sequence-number API — present so a regression back to it is visible
    def search(self, cs, *crit): raise AssertionError("must use UID SEARCH, not sequence numbers")
    def store(self, *a): raise AssertionError("must use UID STORE")
    def copy(self, *a): raise AssertionError("must use UID COPY")
    def expunge(self): raise AssertionError("blanket EXPUNGE destroys the owner's mail")
    def fetch(self, *a): raise AssertionError("must use UID FETCH")
    def uid(self, cmd, *args):
        cmd = cmd.upper()
        if cmd == "SEARCH":
            tok = args[-1].strip('"')
            return "OK", [b" ".join(str(i + 1).encode() for i, t in enumerate(self._msgs()) if t == tok)]
        if cmd == "MOVE":
            if not SUPPORTS_MOVE["yes"]:
                return "NO", [b"unsupported"]
            tok = self._tok(args[0])
            BOX[self.user].setdefault("INBOX", []).append(tok)
            BOX[self.user][self.cur] = [t for t in self._msgs() if t != tok]
            return "OK", [b""]
        if cmd == "COPY":
            tok = self._tok(args[0])
            if tok is None: return "NO", [b""]
            BOX[self.user].setdefault(args[1], []).append(tok)
            return "OK", [b""]
        if cmd == "STORE":
            tok = self._tok(args[0]); flag = args[2]
            if "Deleted" in flag: DELETED.setdefault((self.user, self.cur), set()).add(tok)
            if "Seen" in flag: SEEN.add(tok)
            return "OK", [b""]
        if cmd == "EXPUNGE":                      # RFC 4315: ONLY the given uid
            tok = self._tok(args[0])
            if tok in DELETED.get((self.user, self.cur), set()):
                DELETED[(self.user, self.cur)].discard(tok)
                BOX[self.user][self.cur] = [t for t in self._msgs() if t != tok]
            return "OK", [b""]
        if cmd == "FETCH":
            tok = self._tok(args[0])
            return "OK", [(b"1 (BODY[HEADER] {x}", f"Message-ID: <{tok}@youragency.com>\r\nSubject: quick one\r\nFrom: x@youragency.com\r\n\r\n".encode()), b")"]
        return "NO", [b""]
    def logout(self): pass
SP.imaplib.IMAP4_SSL = FakeIMAP
SMTP_SENT = []
class FakeSMTP:
    def __init__(self, host, port, timeout=30): self.host = host
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self, u, p): self.user = u
    def send_message(self, msg): SMTP_SENT.append({"host": self.host, "from": msg["From"], "to": msg["To"], "subject": msg["Subject"], "irt": msg["In-Reply-To"]})
WU.smtplib.SMTP_SSL = FakeSMTP
# backdate the pending rows past check_after_minutes
lines = []
for r in recs:
    if r.get("warm"):
        r["ts"] = (NOW - timedelta(minutes=30)).isoformat()
    lines.append(json.dumps(r))
(sd / "placement.jsonl").write_text("\n".join(lines) + "\n")
out(SP.do_check)
st_s, st_w = WU.placement_state("sales"), WU.placement_state("webdesign")
checks["sales: spam then inbox → streak 1 after the spam"] = st_s["spam_ever"] and st_s["streak"] == 1 and st_s["verdicts"] == 2
checks["webdesign: two clean verdicts, no spam"] = not st_w["spam_ever"] and st_w["streak"] == 2

# ── tending: rescue the spam landing, mark read, reply to every 2nd ──────────
rc, o = out(WU.tend)
sales_spam_tok = toks[("sales", "me@gmail.com")]
checks["spam-landed note moved into the inbox (not spam)"] = sales_spam_tok in BOX["me@gmail.com"]["INBOX"] and sales_spam_tok not in BOX["me@gmail.com"]["[Gmail]/Spam"]
checks["the owner's OWN deleted mail is never destroyed"] = "owners-own-deleted-mail" in BOX["me@gmail.com"]["[Gmail]/Spam"]
# and again on a server that supports UID MOVE (Gmail does)
BOX["me@gmail.com"]["[Gmail]/Spam"].append("second-spam-note")
BOX["me@gmail.com"]["[Gmail]/Spam"].append("owner-deleted-two")
DELETED[("me@gmail.com", "[Gmail]/Spam")] = {"owner-deleted-two"}
SUPPORTS_MOVE["yes"] = True
_M = FakeIMAP("h"); _M.login("me@gmail.com", "p")
checks["UID MOVE path rescues the note"] = WU._rescue(_M, "second-spam-note") and "second-spam-note" in BOX["me@gmail.com"]["INBOX"]
checks["UID MOVE path also spares the owner's deleted mail"] = "owner-deleted-two" in BOX["me@gmail.com"]["[Gmail]/Spam"]
checks["a copy that fails never gets flagged deleted"] = WU._rescue(_M, "no-such-token") is False
SUPPORTS_MOVE["yes"] = False
checks["every tended note marked read"] = set(toks.values()) <= SEEN
checks["replies from the seed inbox, threaded, to the warming mailbox, right SMTP host"] = (
    len(SMTP_SENT) == 2 and {m["to"] for m in SMTP_SENT} == {"sales@youragency.com", "webdesign@youragency.com"}
    and all(m["irt"] and m["subject"].startswith("Re: ") for m in SMTP_SENT)
    and {m["host"] for m in SMTP_SENT} <= {"smtp.gmail.com", "smtp.mail.yahoo.com"})
wl = [json.loads(l) for l in (sd / "warmup.jsonl").read_text().splitlines()]
checks["warm log: 4 tended, 1 moved, 2 replied"] = len(wl) == 4 and sum(1 for x in wl if x["moved"]) == 1 and sum(1 for x in wl if x["replied"]) == 2
rc, o = out(WU.tend)
checks["tend is idempotent"] = rc == 0 and len([json.loads(l) for l in (sd / "warmup.jsonl").read_text().splitlines()]) == 4
rc, o = out(WU.status, True)
checks["status --brief names the warming mailboxes only"] = o.startswith("2 warming") and "sales:" in o and "webdesign:" in o and "hey" not in o

# ── the ramp: spam → 0 until the streak; clean young mailbox → bottom tier ────
def cap_of(mid):
    ec = ramp.effective_cap(TODAY, MBX.by_id(mid))
    return ec["cap"], ec["followups_suspended"], [g["status"] for g in ec["gate_rows"] if g["gate"] == "placement"]
c, fu, st = cap_of("sales")
# sales landed in gmail's SPAM and yahoo's inbox: block gmail, keep sending to yahoo
checks["sales: spam at gmail, inbox at yahoo → PARTIAL, gmail blocked, budget kept"] = (
    c > 0 and st == ["PARTIAL"] and ramp.blocked_providers("sales") == ["google"])
c, fu, st = cap_of("webdesign")
checks["webdesign: clean → cap > 0, placement ok"] = c > 0 and st == ["ok"]
c, fu, st = cap_of("hey")
checks["hey untouched"] = c > 0 and st == ["ok"]
# one more clean probe for sales → open
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me@gmail.com", "token": "warm-sales-3", "result": "inbox", "sent_ts": NOW.isoformat(), "warm": True}) + "\n")
c, fu, st = cap_of("sales")
# gmail: spam → inbox (1/2), yahoo: inbox — PARTIAL: budget open, gmail prospects still refused, warming continues AT GMAIL
checks["sales: one clean at gmail after its spam → PARTIAL, budget open, still warming at google"] = (
    c > 0 and st == ["PARTIAL"] and ramp.blocked_providers("sales") == ["google"]
    and WU.needs_warming(MBX.by_id("sales"), TODAY)[1] == "1/2 clean at google; 1/2 clean at yahoo")
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me@gmail.com", "token": "warm-sales-3b", "result": "inbox", "sent_ts": (NOW + timedelta(seconds=1)).isoformat(), "warm": True}) + "\n")
c, fu, st = cap_of("sales")
checks["sales: second clean at gmail → placement ok, nothing blocked, still proving yahoo"] = (
    c > 0 and st == ["ok"] and ramp.blocked_providers("sales") == [] and WU.needs_warming(MBX.by_id("sales"), TODAY)[1] == "1/2 clean at yahoo")
# a fresh spam verdict slams it back to 0
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me2@yahoo.com", "token": "warm-sales-4", "result": "spam", "sent_ts": (NOW + timedelta(seconds=1)).isoformat(), "warm": True}) + "\n")
c, fu, st = cap_of("sales")
# google is 2/2 clean, so a yahoo spam blocks yahoo only — the budget survives
checks["a fresh spam at yahoo → PARTIAL, yahoo blocked, budget kept"] = (
    c > 0 and st == ["PARTIAL"] and ramp.blocked_providers("sales") == ["yahoo"]
    and WU.needs_warming(MBX.by_id("sales"), TODAY) == (True, "latest probe landed in spam"))
# …and spam at google as well → in spam everywhere → cap 0
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "sales", "seed": "me@gmail.com", "token": "warm-sales-5", "result": "spam", "sent_ts": (NOW + timedelta(seconds=3)).isoformat(), "warm": True}) + "\n")
c, fu, st = cap_of("sales")
checks["spam at EVERY seeded operator → cap 0, follow-ups off"] = (
    c == 0 and fu and st in (["SPAM"], ["WARMING"]) and sorted(ramp.blocked_providers("sales")) == ["google", "yahoo"])
# weekend / hours gate: no send, tending still runs
WU.W["hours_utc"] = [0, 0]
rc, o = out(WU.tick, force=False)
checks["outside hours: tends only, no note"] = "WARMUP_SENT=0" in o and len(SENDS) == 4

# ── quick check: Gmail's verdict is read seconds after the send, before a human
#    can move the note, and a spam landing is rescued in the SAME tick ─────────
SP.SEED["quick_check"] = True; SP.SEED["quick_check_seconds"] = 0
WU.W["per_day"] = 3
def _gmail_files_it_in_spam(to, subj, body, do_send, **kw):
    tok = body.rsplit("ref: ", 1)[-1].strip()
    BOX[to].setdefault("[Gmail]/Spam" if to == "me@gmail.com" else "Bulk Mail", []).append(tok)
    return 0
SE.send = _gmail_files_it_in_spam
n_before = len([json.loads(l) for l in (sd / "warmup.jsonl").read_text().splitlines()])
rc, o = out(WU.tick, force=True, only="webdesign")
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
new_tok = [r for r in recs if r.get("warm") and r["mailbox"] == "webdesign" and r["result"] == "pending"][-1]["token"]
wl = [json.loads(l) for l in (sd / "warmup.jsonl").read_text().splitlines()]
mine = [x for x in wl if x.get("token") == new_tok]
checks["quick check: spam verdict recorded in the same tick as the send"] = [r["result"] for r in recs if r["token"] == new_tok] == ["pending", "spam"]
checks["quick check: the spam landing is rescued in the same tick, after the verdict"] = (
    len(wl) == n_before + 1 and mine and mine[0]["moved"] and mine[0]["landed"] == "spam"
    and new_tok in BOX["me@gmail.com"]["INBOX"] and new_tok not in BOX["me@gmail.com"]["[Gmail]/Spam"] and "→ moved to inbox" in o)
checks["quick check: the ramp reads Gmail's verdict, not the folder the note was rescued into"] = (
    "google" in ramp.blocked_providers("webdesign") and cap_of("webdesign")[2] in (["SPAM"], ["WARMING"], ["PARTIAL"]))

# ── OFF (the live config since 2026-10-04): the seed probe's flag alone silences the warm-up ──
SENDS.clear(); SE.send = lambda to, subj, body, do_send, **kw: SENDS.append({"to": to}) or 0
SP.SEED["enabled"] = False
rc, o = out(WU.tick, force=True)
checks["seed probe off → warm-up off whatever its own flag says: nothing sent, nothing tended, says so"] = (
    rc == 0 and not WU.warming_on() and SENDS == [] and o.strip() == WU.WARM_OFF)
rc, o = out(WU.status, brief=True)
checks["…and --status --brief says 'warm-up off' (the health row reads it)"] = rc == 0 and o.startswith("warm-up off")
n, o = out(WU.tend)
checks["…and tend() touches no inbox either"] = n == 0 and o.strip() == WU.WARM_OFF
checks["…and the ramp blocks no operator on the old spam verdicts"] = (
    ramp.blocked_providers("webdesign") == [] and cap_of("webdesign")[2] == ["ok"] and cap_of("sales")[0] > 0)
SP.SEED["enabled"] = True

ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
sys.exit(0 if ok else 1)
