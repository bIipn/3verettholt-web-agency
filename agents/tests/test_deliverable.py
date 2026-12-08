#!/usr/bin/env python3
"""Two mail hosts on one domain: an address the MX host does not know sends fine and
bounces every reply. verify_mailbox --own caches the MX's answer; send_email refuses
cold mail from such an address and answers its threads from one that can receive;
ramp never picks it. Google App Passwords pasted with spaces still log in."""
import contextlib, io, json, os, pathlib, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
os.environ["RAMP_NOW"] = "2026-09-18T16:05:00+00:00"
os.environ["SMTP_PASSWORD"] = "nc-pw"; os.environ["SMTP_PASSWORD_2"] = "ddvy cvzh pwhc cluz"
root = pathlib.Path(__file__).resolve().parent.parent
import yaml
c = yaml.safe_load((root / "config.yaml").read_text())
c["outreach"]["mailboxes"] = [
    {"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19",
     "smtp_host": "mail.privateemail.com", "smtp_port": 465, "imap_host": "mail.privateemail.com", "imap_port": 993},
    {"id": "owner", "address": "mailbox2@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-09-18",
     "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993}]
(sd / "config.yaml").write_text(yaml.safe_dump(c)); os.environ["CLAWBOT_CONFIG"] = str(sd / "config.yaml")
sys.path.insert(0, str(root))
import verify_mailbox as vm
import send_email as se
se.OUT["cold_outreach"] = True   # cold sending is tested here; the live switch (outreach.cold_outreach: false, 2026-12-08) has its own checks in test_rails.sh
import ramp
from lib import mailboxes as MBX

checks = {}
checks["a Google App Password pasted with spaces logs in as its 16 characters; a Namecheap one is untouched"] = (
    MBX.password(MBX.by_id("owner")) == "ddvycvzhpwhccluz" and MBX.password(MBX.by_id("hey")) == "nc-pw")

# the MX host (Google) knows mailbox2@ and not hey@ — no alias yet
PROBED = []
def fake_probe(addr):
    PROBED.append(addr)
    if addr == "hey@youragency.com":
        return {"address": addr, "verdict": "REJECTED", "code": 550, "detail": "5.1.1 The email account that you tried to reach does not exist", "mx": "smtp.google.com"}
    return {"address": addr, "verdict": "ACCEPTED", "code": 250, "detail": "OK", "mx": "smtp.google.com"}
vm.probe = fake_probe
r1 = vm.own_deliverable("hey@youragency.com")
r2 = vm.own_deliverable("hey@youragency.com")
cache = json.loads((sd / "self_rcpt.json").read_text())
checks["--own: probes once, caches for an hour, second read is cached"] = (
    r1["verdict"] == "REJECTED" and not r1["cached"] and r2["cached"] and PROBED.count("hey@youragency.com") == 1
    and cache["hey@youragency.com"]["mx"] == "smtp.google.com")
checks["own_deliverable without probing reads the cache only (a dry run never touches the network)"] = (
    vm.own_deliverable("mailbox2@youragency.com", probe_now=False)["verdict"] == "NONE" and PROBED.count("mailbox2@youragency.com") == 0)
# --own asks the MX again even inside the cache window: right after an alias is added the answer changes
vm.probe = lambda addr: {"address": addr, "verdict": "ACCEPTED", "code": 250, "detail": "OK", "mx": "smtp.google.com"}
checks["--own re-probes despite a fresh cache (an alias just added shows at once)"] = vm.own_report(fresh=True)[0]["verdict"] == "ACCEPTED"
vm.probe = fake_probe
vm.own_report(fresh=True)
sys.argv = ["verify_mailbox.py", "--own"]
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = vm.main()
o = _b.getvalue()
checks["--own CLI: both addresses, hey REJECTED with the alias remedy, exit 1, no password printed"] = (
    rc == 1 and "❌ hey" in o and "✅ owner" in o and "alias" in o and "OWN_REJECTED=1 OWN_OK=1" in o and "nc-pw" not in o and "ddvy" not in o)

# cold send from hey is refused; from owner it is not
(sd / "outreach_sent.jsonl").write_text("")
reasons = se.preflight("owner@somebiz.com", subject="Your website", body="Hi there", mailbox="hey", real=False)
checks["cold from an address the MX host does not know is refused, with the alias remedy"] = (
    any("does not receive mail at the domain's MX" in x and "alias" in x for x in reasons))
reasons2 = se.preflight("owner@somebiz.com", subject="Your website", body="Hi there", mailbox="owner", real=False)
checks["cold from the address the MX host knows is not refused for that"] = not any("does not receive" in x for x in reasons2)
# ramp never picks hey for a cold send while the cache says REJECTED
checks["ramp.choose_mailbox skips the address that cannot receive"] = (ramp.choose_mailbox() or {}).get("id") == "owner"
# a live thread hey started is answered from owner, same thread, with the reason printed
now = datetime.now(timezone.utc)
(sd / "outreach_sent.jsonl").write_text(json.dumps({"ts": (now - timedelta(days=3)).isoformat(), "epoch": 1.0, "to": "contact6@example.com",
    "subject": "Your website", "mode": "cold", "mailbox": "hey", "from": "hey@youragency.com", "message_id": "<m1@youragency.com>", "sent": True}) + "\n")
(sd / "replies.jsonl").write_text(json.dumps({"ts": (now - timedelta(hours=2)).isoformat(), "from": "contact6@example.com", "prospect": "contact6@example.com",
    "subject": "Re: Your website", "key": "k1", "message_id": "<r1@lake>", "unquoted": "yes let's do it"}) + "\n")
mb, why = se.resolve_mailbox("contact6@example.com", reply=True, followup=False, want=None)
checks["a reply on hey's thread goes out from owner instead, and says why"] = (
    why is None and mb["id"] == "owner" and any("answering from owner" in w and "bounce" in w for w in se.WARNINGS))
# once hey is an alias at Google (probe says ACCEPTED), everything is hey's again
def probe_ok(addr): return {"address": addr, "verdict": "ACCEPTED", "code": 250, "detail": "OK", "mx": "smtp.google.com"}
vm.probe = probe_ok
(sd / "self_rcpt.json").unlink()
vm.own_deliverable("hey@youragency.com"); vm.own_deliverable("mailbox2@youragency.com")
se.WARNINGS.clear()
mb2, why2 = se.resolve_mailbox("contact6@example.com", reply=True, followup=False, want=None)
reasons3 = se.preflight("owner@somebiz.com", subject="Your website", body="Hi there", mailbox="hey", real=False)
checks["with the alias in place hey answers its own thread and sends cold again"] = (
    mb2["id"] == "hey" and why2 is None and not any("does not receive" in x for x in reasons3))
# an UNKNOWN verdict (probe could not tell) blocks nothing
def probe_unknown(addr): return {"address": addr, "verdict": "UNKNOWN", "code": None, "detail": "timeout", "mx": "smtp.google.com"}
vm.probe = probe_unknown
(sd / "self_rcpt.json").unlink()
vm.own_deliverable("hey@youragency.com")
reasons4 = se.preflight("owner@somebiz.com", subject="Your website", body="Hi there", mailbox="hey", real=False)
checks["UNKNOWN never blocks"] = not any("does not receive" in x for x in reasons4) and (ramp.choose_mailbox() or {}).get("id") in ("hey", "owner")
# ── the rerouted reply must actually REACH SMTP: send() re-runs preflight after pacing with the mailbox it chose ──
vm.probe = fake_probe
(sd / "self_rcpt.json").unlink(missing_ok=True)
vm.own_deliverable("hey@youragency.com"); vm.own_deliverable("mailbox2@youragency.com")
SENT = []
class FakeSMTP:
    def __init__(self, host, port, **kw): self.host, self.port = host, port
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self, **kw): pass
    def login(self, u, p): self.user = u
    def send_message(self, msg): SENT.append((self.host, self.user, msg["From"], msg["To"], msg["In-Reply-To"]))
se.smtplib.SMTP = FakeSMTP; se.smtplib.SMTP_SSL = FakeSMTP
se._pace = lambda *a, **k: None
_cfg, _sdir, _clk = os.environ.pop("CLAWBOT_CONFIG"), os.environ.pop("CLAWBOT_STATE_DIR"), os.environ.pop("RAMP_NOW")   # a real send refuses under the test hooks
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_send = se.send("contact6@example.com", None, "Great, let's do it.", True, reply=True)
os.environ["CLAWBOT_CONFIG"], os.environ["CLAWBOT_STATE_DIR"], os.environ["RAMP_NOW"] = _cfg, _sdir, _clk
checks["a rerouted reply is handed to SMTP from owner, threaded, rc 0 (it used to die at the post-pacing recheck)"] = (
    rc_send == 0 and len(SENT) == 1 and SENT[0][0] == "smtp.gmail.com" and SENT[0][2].endswith("<mailbox2@youragency.com>")
    and SENT[0][4] == "<r1@lake>" and "REFUSED after pacing" not in _b.getvalue())
# after a rerouted reply the thread belongs to the mailbox that answered (the client now writes to it) — put the log back to hey's original send to test the stale re-probe
(sd / "outreach_sent.jsonl").write_text(json.dumps({"ts": (now - timedelta(days=3)).isoformat(), "epoch": 1.0, "to": "contact6@example.com",
    "subject": "Your website", "mode": "cold", "mailbox": "hey", "from": "hey@youragency.com", "message_id": "<m1@youragency.com>", "sent": True}) + "\n")
# a stale REJECTED is asked again on a real send — and heals when the alias is in place
cache = json.loads((sd / "self_rcpt.json").read_text())
cache["hey@youragency.com"]["ts"] = (now - timedelta(hours=3)).isoformat(); (sd / "self_rcpt.json").write_text(json.dumps(cache))
vm.probe = probe_ok
se.WARNINGS.clear()
mb_s, why_s = se.resolve_mailbox("contact6@example.com", reply=True, followup=False, want=None, real=True)
checks["reply path, real send: a stale REJECTED is re-probed and hey answers its own thread again"] = mb_s["id"] == "hey" and why_s is None and not se.WARNINGS
# a resolver failure is never a REJECTED for our own address
vm.probe = lambda addr: {"address": addr, "verdict": "REJECTED", "code": None, "detail": "no MX on public DNS", "mx": None}
(sd / "self_rcpt.json").unlink()
checks["'no MX' (a resolver failure) on our own domain reads UNKNOWN, never REJECTED"] = vm.own_deliverable("hey@youragency.com")["verdict"] == "UNKNOWN"
# an inconclusive probe never overturns a definite verdict, either way
vm.probe = fake_probe; (sd / "self_rcpt.json").unlink(); vm.own_deliverable("hey@youragency.com"); vm.own_deliverable("mailbox2@youragency.com")
vm.probe = probe_unknown
r_h = vm.own_deliverable("hey@youragency.com", ttl=0); r_e = vm.own_deliverable("mailbox2@youragency.com", ttl=0)
checks["a timeout after a REJECTED keeps REJECTED; after an ACCEPTED keeps ACCEPTED; both note the inconclusive probe"] = (
    r_h["verdict"] == "REJECTED" and r_e["verdict"] == "ACCEPTED" and "inconclusive" in r_h.get("note", "") and "last_attempt" in r_e)
# mx_hosts: SERVFAIL (DoH status 2) and an empty dig → None (unverifiable), not []
import lib.dns as _dns
_dns.doh_query = lambda host, rtype="A": {"Status": 2, "Answer": []}
vm.subprocess.run = lambda *a, **k: type("R", (), {"stdout": ""})()
checks["mx_hosts: SERVFAIL with nothing from dig is unverifiable (None), never 'no MX'"] = vm.mx_hosts("youragency.com") is None
# a refused MAIL FROM is never a verdict on the recipient
class MailFromRefusesSMTP:
    def __init__(self, host, port, timeout=None, source_address=None):
        class S:  # noqa
            @staticmethod
            def getsockname(): return ("10.0.0.1", 25)
        self.sock = S()
    def ehlo(self, h): return 250, b"ok"
    def mail(self, f): return 550, b"5.7.1 policy rejection on the sender"
    def rcpt(self, a): return 503, b"5.5.1 MAIL first"
    def quit(self): pass
vm.mx_hosts = lambda d: ["smtp.google.com"]
vm.smtplib.SMTP = MailFromRefusesSMTP
checks["probe: MAIL FROM refused → UNKNOWN (not REJECTED via the 503 that follows)"] = vm.probe("owner@somebiz.com")["verdict"] == "UNKNOWN"
# the ramp budgets nothing on a freshly rejected address, and forgets the exclusion once the verdict is stale
vm.probe = fake_probe
(sd / "self_rcpt.json").unlink(); vm.own_deliverable("hey@youragency.com"); vm.own_deliverable("mailbox2@youragency.com")
st = ramp.status()
checks["ramp: a fresh REJECTED address has remaining 0 (the DECISION line cannot budget it)"] = (
    next(p for p in st["per_mailbox"] if p["id"] == "hey")["remaining"] == 0 and next(p for p in st["per_mailbox"] if p["id"] == "owner")["remaining"] > 0)
cache = json.loads((sd / "self_rcpt.json").read_text())
cache["hey@youragency.com"]["ts"] = (now - timedelta(hours=3)).isoformat(); (sd / "self_rcpt.json").write_text(json.dumps(cache))
checks["ramp: a stale REJECTED no longer zeroes the budget (a real send re-asks)"] = next(p for p in ramp.status()["per_mailbox"] if p["id"] == "hey")["remaining"] > 0
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
