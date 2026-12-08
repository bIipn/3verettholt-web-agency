#!/usr/bin/env python3
"""Seed placement probe life cycle with a fake IMAP — and the ramp's reaction."""
import json, os, pathlib, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
os.environ["SEED_INBOXES"] = "me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|apppw2"
import yaml as _yaml
_root = pathlib.Path(__file__).resolve().parent.parent
_c = _yaml.safe_load((_root / "config.yaml").read_text())
_c["outreach"]["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name",
                                "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"}]   # one mailbox, as these fixtures assume
# the probe and the placement gate are the subject here; the live config has both OFF since 2026-10-04
_c["outreach"]["seed"]["enabled"] = True; _c["outreach"]["warmup"]["enabled"] = True
(sd / "config.yaml").write_text(_yaml.safe_dump(_c)); os.environ["CLAWBOT_CONFIG"] = str(sd / "config.yaml")
os.environ.pop("RAMP_NOW", None)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import seed_probe as sp
import ramp
NOW = datetime.now(timezone.utc)
old = (NOW - timedelta(minutes=30)).isoformat()
# three pending probes: one landed in INBOX, one in Spam, one nowhere (too young to give up)
for seed, tok in (("me@gmail.com", "seed-hey-inbox"), ("me2@yahoo.com", "seed-hey-spam")):
    (sd / "placement.jsonl").open("a").write(json.dumps({"ts": old, "mailbox": "hey", "seed": seed, "token": tok, "result": "pending"}) + "\n")
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "hey", "seed": "me@gmail.com", "token": "seed-hey-young", "result": "pending"}) + "\n")

class FakeIMAP:
    boxes = {"me@gmail.com": {"INBOX": ["seed-hey-inbox"], "[Gmail]/Spam": []},
             "me2@yahoo.com": {"INBOX": [], "Bulk Mail": ["seed-hey-spam"]}}
    def __init__(self, h, p, timeout=None): self.user = None; self.cur = None
    def login(self, u, p): self.user = u
    def select(self, folder, readonly=False):
        f = folder.strip('"'); self.cur = f
        return ("OK" if f in self.boxes[self.user] else "NO"), [b""]
    def search(self, cs, *crit): raise AssertionError("must use UID SEARCH")
    GMAIL_AR = (b"Authentication-Results: mx.google.com;\r\n"
                b"       dkim=pass header.i=@youragency.com header.s=privateemail header.b=abc123;\r\n"
                b"       spf=pass (google.com: domain of hey@youragency.com designates 198.54.122.1 as permitted sender) smtp.mailfrom=hey@youragency.com;\r\n"
                b"       dmarc=pass (p=NONE sp=NONE dis=NONE) header.from=youragency.com\r\n\r\n")
    def uid(self, cmd, *crit):
        if cmd.upper() == "FETCH":        # the header read after a hit (Gmail's own verdict on SPF / DKIM / DMARC)
            return "OK", [(b"1 (BODY[HEADER.FIELDS (AUTHENTICATION-RESULTS)] {n}", self.GMAIL_AR), b")"]
        assert cmd.upper() == "SEARCH"
        tok = crit[-1].strip('"')
        hits = [b"1"] if tok in self.boxes[self.user].get(self.cur, []) else []
        return "OK", [b" ".join(hits)]
    def logout(self): pass
sp.imaplib.IMAP4_SSL = FakeIMAP
import contextlib, io
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    sp.do_check()
_out = _buf.getvalue()
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
latest = sp.latest()
checks = {
  "inbox resolved": latest[("hey", "me@gmail.com")]["result"] == "inbox",
  "spam resolved (Yahoo Bulk Mail)": latest[("hey", "me2@yahoo.com")]["result"] == "spam",
  "in-flight probe reported, never as 'nothing pending'": "no pending seed probes to resolve" not in _out,
  "young probe left pending": any(r["token"] == "seed-hey-young" and r["result"] == "pending" for r in recs) and not any(r["token"] == "seed-hey-young" and r["result"] != "pending" for r in recs),
}
ec = ramp.effective_cap()
# gmail INBOX + yahoo SPAM: placement is per operator, so the budget survives and
# yahoo is what gets refused — halting the channel that works would cost clients
checks["ramp: spam at ONE operator blocks that operator, not the whole mailbox"] = (
    ec["cap"] > 0 and ec["blocked_providers"] == ["yahoo"]
    and any(g["gate"] == "placement" and g["status"] == "PARTIAL" and "IN SPAM at yahoo" in g["detail"]
            for g in ec["gate_rows"]))
checks["ramp: the working operator is named as still good"] = any(
    g["gate"] == "placement" and "inbox at google" in g["detail"] for g in ec["gate_rows"])
# and when every seeded operator bins us, that IS the domain: cold sends stop
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "sent_ts": NOW.isoformat(), "mailbox": "hey",
                                                     "seed": "me@gmail.com", "token": "seed-hey-2", "result": "spam"}) + "\n")
ec2 = ramp.effective_cap()
checks["ramp: in spam everywhere → cold sends 0 + follow-ups off"] = (
    ec2["cap"] == 0 and ec2["followups_suspended"]
    and sorted(ec2["blocked_providers"]) == ["google", "yahoo"]
    and any(g["gate"] == "placement" and g["status"] in ("SPAM", "WARMING") and "every seeded operator" in g["detail"]
            for g in ec2["gate_rows"]))
# seeds never count as cold-like
(sd / "outreach_sent.jsonl").write_text(json.dumps({"ts": NOW.isoformat(), "epoch": 1.0, "to": "me@gmail.com", "subject": "seed", "mode": "seed", "mailbox": "hey", "sent": True}) + "\n")
checks["seed send not counted in used_today"] = ramp.used_today()[0] == 0
# ── quick check right after a send: no wait, only the named token ───────────
sp.SEED["quick_check_seconds"] = 0
FakeIMAP.boxes["me@gmail.com"]["INBOX"].append("seed-hey-young")
with contextlib.redirect_stdout(io.StringIO()):
    sp.quick_check({"seed-hey-young"})
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["quick_check resolves a seconds-old probe (no check_after_minutes wait)"] = [r["result"] for r in recs if r["token"] == "seed-hey-young"] == ["pending", "inbox"]
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "mailbox": "hey", "seed": "me@gmail.com", "token": "seed-hey-late", "result": "pending"}) + "\n")
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    sp.quick_check({"seed-hey-late"})
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["quick_check leaves an undelivered note pending, says so"] = [r["result"] for r in recs if r["token"] == "seed-hey-late"] == ["pending"] and "not in the seed inbox yet" in _buf.getvalue()
sp.SEED["quick_check"] = False
FakeIMAP.boxes["me@gmail.com"]["INBOX"].append("seed-hey-late")
with contextlib.redirect_stdout(io.StringIO()):
    sp.quick_check({"seed-hey-late"})
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["quick_check off → no-op"] = [r["result"] for r in recs if r["token"] == "seed-hey-late"] == ["pending"]
sp.SEED["quick_check"] = True

# ── a human saw where a probe REALLY sat: append-only correction ─────────────
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    rc1 = sp.do_observed("hey", "spam", seed="me@gmail.com", note="found in Spam, tapped Not spam before the check")
    rc2 = sp.do_observed("hey", "spam", seed="me@gmail.com")      # already spam → nothing appended
    rc3 = sp.do_observed("nope", "spam")
    rc4 = sp.do_observed("hey", "junk")
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
corr = [r for r in recs if r.get("source") == "human"]
lat = sp.latest()[("hey", "me@gmail.com")]
checks["--observed appends ONE human row keeping the probe's token + sent time"] = (
    rc1 == 0 and len(corr) == 1 and corr[0]["token"] == "seed-hey-young" and corr[0]["sent_ts"] == NOW.isoformat()
    and corr[0]["supersedes"] == "inbox" and corr[0]["result"] == "spam" and "tapped Not spam" in corr[0]["note"])
checks["--observed becomes the latest verdict for that mailbox/seed"] = lat["result"] == "spam" and lat.get("source") == "human"
checks["--observed: same verdict again, unknown mailbox, bad result → no rows"] = rc2 == 0 and rc3 == 2 and rc4 == 2 and "already recorded as SPAM" in _buf.getvalue()
checks["--observed spam says what the ramp does next"] = "holds hey's cold sends at 0" in _buf.getvalue()

# ── --at: a verdict for an operator the machine cannot log in to ─────────────
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    rc_at = sp.do_observed("hey", "spam", at="yahoo", note="both notes in Bulk Mail")
    rc_addr = sp.do_observed("hey", "inbox", at="me@gmail.com")
    rc_amb = sp.do_observed("hey", "spam")            # verdicts at two operators now — must refuse
o = _buf.getvalue()
rows = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
at_rows = [r for r in rows if r.get("provider")]
checks["--at records a verdict with no probe and no seed login"] = (
    rc_at == 0 and any(r["provider"] == "yahoo" and r["result"] == "spam" and r["source"] == "human"
                       and r["mailbox"] == "hey" for r in at_rows) and "SPAM at yahoo" in o)
checks["--at takes a seed ADDRESS too and maps it to the operator"] = (
    rc_addr == 0 and any(r["provider"] == "google" and r["result"] == "inbox" for r in at_rows))
checks["--observed REFUSES when the mailbox has verdicts at two operators"] = (
    rc_amb == 2 and "say which one you saw" in o and "--at google" in o)
checks["--at spam names the blast radius: that operator only"] = (
    "recipients are refused" in o and "Every other operator is unaffected" in o)
# a nickname is not an operator: refused, and an old row recorded under one is ignored by placement
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_nick = sp.do_observed("hey", "spam", at="seedinbox")
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "sent_ts": NOW.isoformat(), "mailbox": "hey", "seed": "",
                                                     "provider": "seedinbox", "token": "seen-hey-seedinbox-x", "result": "spam", "source": "human"}) + "\n")
checks["--at with a nickname is REFUSED naming the real operators; a legacy nickname row is ignored, not a block"] = (
    rc_nick == 2 and "not an operator" in _b.getvalue() and "google" in _b.getvalue()
    and "seedinbox" not in ramp.provider_placement("hey") and "seedinbox" not in ramp.blocked_providers("hey")
    and ramp.unknown_operator_rows("hey") == {"seedinbox": 1})
pp = ramp.provider_placement("hey")
# google's history in this file is inbox → spam (the correction above) → inbox (--at),
# so it is 1/2 of the way back; yahoo has one spam and nothing since
checks["the ramp reads a human --at verdict per operator"] = (
    pp["yahoo"]["result"] == "spam" and pp["yahoo"]["blocked"]
    and pp["google"]["result"] == "inbox" and pp["google"]["clean_since"] == 1
    and sorted(ramp.blocked_providers("hey")) == ["google", "yahoo"])
n_rows = len((sd / "placement.jsonl").read_text().splitlines())
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_again = sp.do_observed("hey", "spam", at="yahoo", note="same paste run twice")
    rc_flip = sp.do_observed("hey", "inbox", at="yahoo", note="a real change is still recorded")
rows_after = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["--at: the same verdict pasted twice in a day is recorded ONCE (no fake two-probe streak); a changed one still lands"] = (
    rc_again == 0 and "already recorded today" in _b.getvalue() and rc_flip == 0
    and len(rows_after) == n_rows + 1 and rows_after[-1]["result"] == "inbox" and rows_after[-1]["provider"] == "yahoo")

# a bare consumer domain names the operator that runs it; the same sighting typed in both forms is one verdict
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_att = sp.do_observed("hey", "spam", at="att.net", note="Bulk Mail")
rows = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["--at att.net records the verdict under yahoo (Yahoo runs AT&T mail), never a new key"] = (
    rc_att == 0 and rows[-1]["provider"] == "yahoo" and "att.net" not in ramp.provider_placement("hey"))
# a probe landed in the inbox; the owner saw it in SPAM and typed that in BOTH forms — one look, one verdict
_later = (NOW + timedelta(seconds=5)).isoformat()
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": _later, "mailbox": "hey", "seed": "me@gmail.com", "token": "seed-hey-both",
                                                     "result": "inbox", "sent_ts": _later}) + "\n")
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_f1 = sp.do_observed("hey", "spam", seed="me@gmail.com", note="it was in Spam")        # correction form
    _n1 = len((sd / "placement.jsonl").read_text().splitlines())
    rc_f2 = sp.do_observed("hey", "spam", at="google", note="same look, other form")         # --at form, same day
    _n2 = len((sd / "placement.jsonl").read_text().splitlines())
o = _b.getvalue()
pp_g = ramp.provider_placement("hey")["google"]
_rows = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["one look typed in both --observed forms is ONE verdict: the first lands, the second is refused and writes nothing"] = (
    rc_f1 == 0 and rc_f2 == 0 and "already recorded today" in o and _n2 == _n1
    and _rows[_n1 - 1].get("token") == "seed-hey-both" and _rows[_n1 - 1].get("source") == "human" and _rows[_n1 - 1].get("result") == "spam")
checks["a human correction REPLACES the probe's verdict (one row per token): the token counts once, as spam"] = (
    sum(1 for r in _rows if r.get("token") == "seed-hey-both") == 2 and pp_g["result"] == "spam" and pp_g["blocked"]
    and pp_g["verdicts"] == len({r["token"] for r in _rows if r.get("mailbox") == "hey" and r.get("result") in ("inbox", "spam")
                                 and (r.get("provider") or sp._provider_of(r.get("seed", ""))) == "google"}))

# ── --send --only-seed: a seed you just added, probed from every mailbox, nothing else touched ──
import types
sp.SEED["quick_check"] = False
sp.MBX.mailboxes = lambda: [{"id": "hey", "address": "hey@youragency.com"}, {"id": "sales", "address": "sales@youragency.com"}]
sp.MBX.password = lambda m: "pw"
SENT = []
sys.modules["send_email"] = types.SimpleNamespace(send=lambda to, subj, body, real, **kw: SENT.append((kw.get("mailbox"), to)) or 0)
before = len((sd / "placement.jsonl").read_text().splitlines())
with contextlib.redirect_stdout(io.StringIO()):
    rc = sp.do_send(only_seed="me2@yahoo.com")
rows = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()][before:]
# hey@ probed that seed 30 minutes ago (top of this file) → every_days still holds; sales@ never has → sent
checks["--only-seed: that seed only, every mailbox that is due, the gmail seed untouched"] = (
    rc == 0 and SENT == [("sales", "me2@yahoo.com")]
    and all(r["seed"] == "me2@yahoo.com" and r["result"] == "pending" for r in rows) and len(rows) == 1)
SENT.clear()
with contextlib.redirect_stdout(io.StringIO()):
    rc = sp.do_send(force=True, only_seed="me2@yahoo.com")
checks["--only-seed --force: every mailbox, still just that seed"] = rc == 0 and sorted(SENT) == [("hey", "me2@yahoo.com"), ("sales", "me2@yahoo.com")]
with contextlib.redirect_stdout(_b := io.StringIO()):
    rc = sp.do_send(only_seed="nobody@example.com")
checks["--only-seed with an unknown address refuses"] = rc == 2 and "not in SEED_INBOXES" in _b.getvalue()

# ── --check-seeds: login only, nothing sent, nothing written ────────────────
class LoginIMAP:
    def __init__(self, h, p=993, timeout=None): self.h = h
    def login(self, u, pw):
        if u == "me2@yahoo.com":
            raise sp.imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials")
    def list(self): return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "[Gmail]/Spam"']
    def select(self, f, readonly=False): return "OK", [b"1"]
    def logout(self): pass
sp.imaplib.IMAP4_SSL = LoginIMAP
os.environ["SEED_INBOXES"] = "me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|wrong"
SENT.clear()
before = (sd / "placement.jsonl").read_text()
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = sp.do_check_seeds()
o = _b.getvalue()
checks["--check-seeds: good seed OK with its spam folder, bad seed named with a provider hint"] = (
    rc == 1 and "✅ me@gmail.com" in o and "[Gmail]/Spam" in o and "❌ me2@yahoo.com" in o
    and "REFUSED the password" in o and "app password" in o.lower() and "SEEDS_OK=1/2" in o)
checks["--check-seeds: never prints a password, sends nothing, writes nothing"] = (
    "apppw" not in o and "wrong" not in o.split("SEEDS_OK")[0].replace("Invalid credentials", "")
    and SENT == [] and (sd / "placement.jsonl").read_text() == before)

# ── find_uids: Gmail's SEARCH index lags a fresh spam message; read the newest by hand ──
class LaggyIMAP:
    """SEARCH TEXT never finds anything (the index has not caught up); SEARCH ALL and FETCH work.
    Every FETCH is logged: the scan may read headers of the newest messages, but a BODY of
    a stranger's mail — never."""
    OURS = (b"From: Your Name <sales@youragency.com>\r\nSubject: quick one\r\nContent-Transfer-Encoding: quoted-printable\r\nContent-Type: text/plain\r\n\r\n"
            b"Hey =E2=80=94 just circling back on this.\r\n\r\nref: warm-sales-20260917-abc=\r\nde\r\n")
    STRANGER = (b"From: Aunt May <may@example.com>\r\nSubject: photos\r\nContent-Type: text/plain\r\n\r\n"
                b"forwarding this: ref: warm-sales-20260917-abcde and a 30MB attachment\r\n")
    msgs = {"INBOX": [(b"3", STRANGER)], "[Gmail]/Spam": [(b"6", STRANGER), (b"7", OURS)]}
    fetched = []
    def __init__(self, h, p=993, timeout=None): self.cur = None
    def login(self, u, pw): pass
    def select(self, f, readonly=False): self.cur = f.strip('"'); return ("OK" if self.cur in self.msgs else "NO"), [b""]
    def uid(self, cmd, *a):
        if cmd == "SEARCH" and a[1] == "TEXT": return "OK", [b""]
        if cmd == "SEARCH" and a[1] == "ALL": return "OK", [b" ".join(u for u, _ in self.msgs[self.cur])]
        if cmd == "FETCH":
            LaggyIMAP.fetched.append((self.cur, a[0], a[1]))
            raw = dict(self.msgs[self.cur])[a[0]]
            if "HEADER.FIELDS" in a[1]:
                return "OK", [(b"x (BODY[HEADER.FIELDS (...)] {n}", raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"), b")"]
            if "TEXT" in a[1]:
                return "OK", [(b"x (BODY[TEXT]<0> {n}", raw.split(b"\r\n\r\n", 1)[1]), b")"]
            return "OK", [(b"7 (BODY[] {n}", raw), b")"]
        return "NO", [b""]
    def logout(self): pass
_M = LaggyIMAP("h")
checks["find_uids: token split across a quoted-printable line break is still found"] = sp.find_uids(_M, "[Gmail]/Spam", "warm-sales-20260917-abcde") == ([b"7"], True)
checks["find_uids: the scan reads headers, then the TEXT of OUR note only — never a stranger's body"] = (
    all("HEADER.FIELDS" in what or u == b"7" for _, u, what in LaggyIMAP.fetched)
    and not any("BODY.PEEK[]" in what for _, u, what in LaggyIMAP.fetched)
    and any(u == b"7" and "TEXT" in what for _, u, what in LaggyIMAP.fetched))
checks["find_uids: not in the inbox (no false hit even though a stranger's mail quotes the token), folder ok"] = sp.find_uids(_M, "INBOX", "warm-sales-20260917-abcde") == ([], True)
checks["find_uids: a folder the server lacks is 'unavailable', never 'not there'"] = sp.find_uids(_M, "Bulk Mail", "x") == ([], False)
checks["find_uids: a different token is not matched by the scan"] = sp.find_uids(_M, "[Gmail]/Spam", "warm-sales-20260917-zzzzz") == ([], True)
_cache = {}
LaggyIMAP.fetched.clear()
sp.find_uids(_M, "[Gmail]/Spam", "warm-sales-20260917-aaaaa", cache=_cache); sp.find_uids(_M, "[Gmail]/Spam", "warm-sales-20260917-bbbbb", cache=_cache)
checks["find_uids: with a run cache the folder's headers are read once for any number of tokens"] = (
    sum(1 for _, u, what in LaggyIMAP.fetched if "HEADER.FIELDS" in what) == 2 and "[Gmail]/Spam" in _cache)

# Gmail's index lags on EVERY search — TEXT and ALL both come back empty — but SELECT reports the
# message count, and the newest messages by position always include the fresh spam landing
class SeqIMAP(LaggyIMAP):
    calls = []
    def select(self, f, readonly=False):
        self.cur = f.strip('"')
        return ("OK" if self.cur in self.msgs else "NO"), [str(len(self.msgs.get(self.cur, []))).encode()]
    def uid(self, cmd, *a):
        if cmd == "SEARCH":
            return "OK", [b""]                     # the index knows nothing yet
        return super().uid(cmd, *a)
    def fetch(self, rng, what):
        type(self).calls.append((self.cur, rng, what))
        assert "UID" in what and "HEADER.FIELDS" in what and "BODY.PEEK[]" not in what
        lo, hi = (int(x) for x in rng.split(":"))
        rows = self.msgs[self.cur]
        out = []
        for seq in range(lo, hi + 1):
            uid, raw = rows[seq - 1]
            out.append((b"%d (UID %s BODY[HEADER.FIELDS (...)] {n}" % (seq, uid), raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"))
            out.append(b")")
        return "OK", out
_S = SeqIMAP("h")
checks["find_uids: with every SEARCH blank, the newest messages are read by position and the spam landing is found"] = (
    sp.find_uids(_S, "[Gmail]/Spam", "warm-sales-20260917-abcde") == ([b"7"], True)
    and SeqIMAP.calls and SeqIMAP.calls[-1][0] == "[Gmail]/Spam" and SeqIMAP.calls[-1][1] == "1:2")
checks["find_uids by position: only OUR note's text is read, the stranger's is not"] = (
    not any(u == b"6" and "TEXT" in what for _, u, what in LaggyIMAP.fetched if isinstance(u, bytes)))
class BigSeqIMAP(SeqIMAP):
    msgs = {"[Gmail]/Spam": [(str(i).encode(), LaggyIMAP.STRANGER) for i in range(1, 60)] + [(b"60", LaggyIMAP.OURS)]}
    calls = []
checks["find_uids by position: a 60-message folder is read as its newest 40 only"] = (
    sp.find_uids(BigSeqIMAP("h"), "[Gmail]/Spam", "warm-sales-20260917-abcde") == ([b"60"], True) and BigSeqIMAP.calls[-1][1] == "21:60")

# a connection that dies mid-scan PROPAGATES — never "folder fine, note not there"
class DyingIMAP(LaggyIMAP):
    def uid(self, cmd, *a):
        if cmd == "FETCH" and "TEXT" in a[1]:
            raise sp.imaplib.IMAP4.abort("socket error: EOF")
        return super().uid(cmd, *a)
try:
    sp.find_uids(DyingIMAP("h"), "[Gmail]/Spam", "warm-sales-20260917-abcde")
    checks["find_uids: a dead connection raises (imaplib abort), it is not 'not there'"] = False
except sp.imaplib.IMAP4.abort:
    checks["find_uids: a dead connection raises (imaplib abort), it is not 'not there'"] = True
# and do_check leaves the probe pending for the next fire
(sd / "placement.jsonl").open("a").write(json.dumps({"ts": old, "mailbox": "hey", "seed": "me@gmail.com", "token": "warm-sales-20260917-abcde", "result": "pending", "warm": True}) + "\n")
sp.imaplib.IMAP4_SSL = DyingIMAP
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    sp.do_check()
recs = [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()]
checks["--check on a dying connection: the probe stays pending, the error is named, retried next fire"] = (
    [r["result"] for r in recs if r["token"] == "warm-sales-20260917-abcde"] == ["pending"]
    and "IMAP error: abort" in _b.getvalue() and "retried next fire" in _b.getvalue())
sp.imaplib.IMAP4_SSL = FakeIMAP

# ── Authentication-Results: what the receiver itself said about SPF / DKIM d= / DMARC ──
ar_row = next(r for r in recs if r.get("token") == "seed-hey-inbox" and r.get("result") == "inbox")
checks["--check keeps Gmail's Authentication-Results on the verdict row"] = (
    ar_row.get("auth", {}).get("spf") == "pass" and ar_row["auth"]["dkim"] == "pass"
    and ar_row["auth"]["dkim_domain"] == "youragency.com" and ar_row["auth"]["dmarc"] == "pass"
    and ar_row["auth"]["dmarc_policy"] == "none" and ar_row["auth"]["by"] == "mx.google.com")
checks["--check prints the auth line next to the verdict"] = "INBOX   (spf pass · dkim pass d=youragency.com · dmarc pass p=none — mx.google.com)" in _out
la = sp.latest_auth()
checks["latest_auth: newest per mailbox/operator (the quick-checked note at google, the spam probe at yahoo)"] = (
    la.get(("hey", "google"), {}).get("token") == "seed-hey-young" and la.get(("hey", "yahoo"), {}).get("token") == "seed-hey-spam")
# Outlook names the DKIM domain header.d=, Yahoo header.i=@ with its own authserv-id; a forwarder's second signature loses to ours
outlook = sp.parse_auth_results("spf=pass (sender IP is 198.54.122.1) smtp.mailfrom=youragency.com; dkim=pass (signature was verified) "
                                "header.d=youragency.com;dmarc=pass action=none header.from=youragency.com;compauth=pass reason=100", ["youragency.com"])
checks["parse: Outlook (header.d=, no authserv-id)"] = outlook["dkim_domain"] == "youragency.com" and outlook["spf"] == "pass" and outlook["dmarc"] == "pass" and outlook["by"] == ""
yahoo = sp.parse_auth_results("atlas-production.v2-mail-prod1-gq1.omega.yahoo.com; dkim=pass header.i=@youragency.com header.s=privateemail; "
                              "spf=pass smtp.mailfrom=youragency.com; dmarc=pass(p=NONE) header.from=youragency.com;", ["youragency.com"])
checks["parse: Yahoo (header.i=@, authserv-id kept, dmarc=pass(p=NONE) without a space)"] = (
    yahoo["by"].endswith("yahoo.com") and yahoo["dkim_domain"] == "youragency.com" and yahoo["dmarc"] == "pass" and yahoo["dmarc_policy"] == "none")
two = sp.parse_auth_results("mx.google.com; dkim=pass header.i=@forwarder.example header.s=x; dkim=pass header.i=@youragency.com header.s=privateemail; "
                            "spf=softfail smtp.mailfrom=hey@youragency.com; dmarc=pass (p=NONE) header.from=youragency.com", ["youragency.com"])
checks["parse: two dkim= results → ours wins; softfail SPF kept as is"] = two["dkim_domain"] == "youragency.com" and two["spf"] == "softfail"
checks["parse: empty / garbage → {}"] = sp.parse_auth_results("") == {} and sp.parse_auth_results("   ") == {}
# the audit's "check the d= in Show original": a key for the host's domain passes DKIM and still fails alignment
mis = sp.parse_auth_results("mx.google.com; dkim=pass header.i=@privateemail.com header.s=default; spf=pass smtp.mailfrom=hey@youragency.com; "
                            "dmarc=pass (p=NONE) header.from=youragency.com", ["youragency.com"])
good, line = sp.auth_line(mis, "youragency.com")
checks["auth_line: DKIM signed as privateemail.com is flagged as misaligned even though every method says pass"] = (
    not good and "signed as privateemail.com, not youragency.com" in line and "alignment" in line)
good2, line2 = sp.auth_line(sp.parse_auth_results("mx.google.com; spf=fail smtp.mailfrom=hey@youragency.com; dkim=none; dmarc=fail (p=NONE) header.from=youragency.com", ["youragency.com"]), "youragency.com")
checks["auth_line: SPF fail + no DKIM + DMARC fail all named"] = not good2 and "SPF fail" in line2 and "no passing DKIM" in line2 and "DMARC fail" in line2
checks["auth_line: subdomain signature (mail.youragency.com) is aligned (relaxed)"] = sp.auth_line(
    sp.parse_auth_results("mx.google.com; dkim=pass header.i=@mail.youragency.com; spf=pass smtp.mailfrom=x; dmarc=pass header.from=youragency.com"), "youragency.com")[0]
checks["auth_line: nothing captured → quiet"] = sp.auth_line({}, "youragency.com") == (True, "")

# ── --auth: read the newest of our mail at every seed, no state, no secrets ──
class AuthIMAP:
    """SEARCH FROM finds our mail; FETCH returns From/Date/Authentication-Results. sales@ is signed with the host's key."""
    def __init__(self, h, p=993, timeout=None): self.cur = None
    def login(self, u, pw):
        if u == "me2@yahoo.com":
            raise sp.imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED]")
    def select(self, f, readonly=False): self.cur = f.strip('"'); return ("OK" if self.cur in ("INBOX", "[Gmail]/Spam") else "NO"), [b""]
    HDRS = {"INBOX": {b"3": b"From: Your Name <hey@youragency.com>\r\nDate: Wed, 16 Sep 2026 15:00:00 +0000\r\n" + FakeIMAP.GMAIL_AR,
                      b"9": b"From: Your Name <hey@youragency.com>\r\nDate: Thu, 17 Sep 2026 15:00:00 +0000\r\n" + FakeIMAP.GMAIL_AR,
                      b"4": b"From: someone@else.example\r\nDate: Thu, 17 Sep 2026 16:00:00 +0000\r\n" + FakeIMAP.GMAIL_AR},
            "[Gmail]/Spam": {b"2": b"From: sales@youragency.com\r\nDate: Thu, 17 Sep 2026 15:30:00 +0000\r\nAuthentication-Results: mx.google.com; dkim=pass header.i=@privateemail.com header.s=default; spf=pass smtp.mailfrom=sales@youragency.com; dmarc=pass (p=NONE) header.from=youragency.com\r\n\r\n"}}
    def uid(self, cmd, *a):
        box = self.HDRS.get(self.cur, {})
        if cmd == "SEARCH":
            assert a[1] == "FROM" and a[2] == '"@youragency.com"'
            return "OK", [b" ".join(sorted(box))]
        if cmd == "FETCH":
            assert "AUTHENTICATION-RESULTS" in a[1] and "FROM" in a[1] and "DATE" in a[1]
            return "OK", [(b"x (BODY[HEADER.FIELDS (...)] {n}", box[a[0]]), b")"]
        return "NO", [b""]
    def logout(self): pass
sp.imaplib.IMAP4_SSL = AuthIMAP
sp.MBX.mailboxes = lambda: [{"id": "hey", "address": "hey@youragency.com", "domain": "youragency.com"},
                            {"id": "sales", "address": "sales@youragency.com", "domain": "youragency.com"}]
sp.MBX.domains = lambda: ["youragency.com"]
os.environ["SEED_INBOXES"] = "me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|wrong"
before = (sd / "placement.jsonl").read_text()
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = sp.do_auth()
o = _b.getvalue()
checks["--auth: hey's NEWEST note at gmail (uid 9, not 3) shows all pass"] = (
    "✅ hey        @ google    INBOX Thu, 17 Sep 2026 spf pass · dkim pass d=youragency.com · dmarc pass p=none — mx.google.com" in o)
checks["--auth: sales's note in SPAM is flagged misaligned (privateemail.com key), exit 1"] = (
    rc == 1 and "⚠️  sales      @ google    SPAM" in o and "signed as privateemail.com, not youragency.com" in o
    and "AUTH_BAD=1 AUTH_SHOWN=2 SEEDS_UNREADABLE=1" in o)
checks["--auth: mail from strangers ignored; seed that refuses login named; no password printed; nothing written"] = (
    "someone@else" not in o and "❌ me2@yahoo.com" in o and "apppw" not in o and "wrong" not in o
    and (sd / "placement.jsonl").read_text() == before)
sp.imaplib.IMAP4_SSL = FakeIMAP

# ── --set-seed: the machine edits SEED_INBOXES in clawbot.env itself; the key never reaches stdout ──
import shlex
envf = sd / "clawbot.env"
envf.write_text("TELEGRAM_BOT_TOKEN=abc\nSEED_INBOXES='me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|app$pw'\nOTHER=1\n")
os.environ["CLAWBOT_ENV_FILE"] = str(envf)
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = sp.do_set_seed("Mailbox2@att.net", "qnbhdsrfkxzvwxas")
o = _b.getvalue(); txt = envf.read_text()
_, val = sp._seed_line_value(txt.splitlines())
checks["--set-seed adds an att.net seed on imap.mail.att.net, keeps the other two and every other line, never prints the key"] = (
    rc == 0 and val == "me@gmail.com|imap.gmail.com|apppw;me2@yahoo.com|imap.mail.yahoo.com|app$pw;mailbox2@att.net|imap.mail.att.net|qnbhdsrfkxzvwxas"
    and txt.startswith("TELEGRAM_BOT_TOKEN=abc\n") and "OTHER=1" in txt and txt.count("SEED_INBOXES=") == 1
    and "qnbhdsrfkxzvwxas" not in o and "added" in o and "3 seed inbox(es)" in o)
with contextlib.redirect_stdout(io.StringIO()):
    rc2 = sp.do_set_seed("mailbox2@att.net", "newkeynewkeynewk")
_, val2 = sp._seed_line_value(envf.read_text().splitlines())
checks["--set-seed again re-keys in place (no duplicate entry)"] = rc2 == 0 and val2.count("mailbox2@att.net") == 1 and "newkeynewkeynewk" in val2 and "qnbhdsrfkxzvwxas" not in val2
# the line must survive bash: source it the way run_reply_check.sh does and parse the result
import subprocess
got = subprocess.run(["bash", "-c", f"set -a; source {shlex.quote(str(envf))}; set +a; printf '%s' \"$SEED_INBOXES\""], capture_output=True, text=True).stdout
checks["the rewritten line sources cleanly in bash, $ and all"] = got == val2
with contextlib.redirect_stdout(io.StringIO()):
    rc3 = sp.do_set_seed("x@unknownhost.example", "k")
    rc4 = sp.do_set_seed("me3@gmail.com", "abcd efgh ijkl mnop")
checks["unknown provider needs --host; a Gmail key loses its spaces"] = rc3 == 2 and rc4 == 0 and "me3@gmail.com|imap.gmail.com|abcdefghijklmnop" in sp._seed_line_value(envf.read_text().splitlines())[1]
# --remove-seed: the unreadable Yahoo seed goes; its operator is still covered by the AT&T seed (Yahoo runs AT&T mail)
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc5 = sp.do_remove_seed("me2@yahoo.com")
    rc6 = sp.do_remove_seed("me2@yahoo.com")
o5 = _b.getvalue(); val5 = sp._seed_line_value(envf.read_text().splitlines())[1]
checks["--remove-seed closes that seed's pending probes (abandoned), so they never print or count as in flight again"] = (
    any(r.get("result") == "abandoned" and r.get("seed") == "me2@yahoo.com" for r in
        [json.loads(l) for l in (sd / "placement.jsonl").read_text().splitlines()])
    and not any(r.get("seed") == "me2@yahoo.com" for r in sp.pending_tokens()) and "pending probe(s) to it closed" in o5)
checks["--remove-seed drops the entry, keeps the rest, names the operator and the seed still covering it; a second time says it is gone"] = (
    rc5 == 0 and "me2@yahoo.com" not in val5 and "mailbox2@att.net" in val5 and "me@gmail.com" in val5
    and "operator 'yahoo'" in o5 and "mailbox2@att.net still covers" in o5 and rc6 == 1 and "app$pw" not in o5)
envf2 = sd / "fresh.env"; envf2.write_text("A=1\n"); os.environ["CLAWBOT_ENV_FILE"] = str(envf2)
with contextlib.redirect_stdout(io.StringIO()):
    sp.do_set_seed("me@gmail.com", "k")
checks["a file with no SEED_INBOXES line gets one appended"] = envf2.read_text() == "A=1\nSEED_INBOXES='me@gmail.com|imap.gmail.com|k'\n"
os.environ.pop("CLAWBOT_ENV_FILE", None)

# malformed SEED_INBOXES entry ignored, good one parsed
os.environ["SEED_INBOXES"] = "bad-entry;ok@gmail.com|imap.gmail.com|pw|993"
inb = sp.seed_inboxes()
checks["SEED_INBOXES parsing"] = len(inb) == 1 and inb[0]["address"] == "ok@gmail.com" and inb[0]["imap_port"] == 993
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
