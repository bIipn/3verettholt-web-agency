#!/usr/bin/env python3
"""verify_mailbox.mx_hosts semantics with a fake DNS-over-HTTPS resolver (no network)."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import verify_mailbox as vm
import lib.dns as dns
TABLE = {}
def fake(host, rtype="A"): return TABLE.get((host, rtype))
dns.doh_query = fake
vm.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("dig"))   # no dig here
checks = {}
TABLE[("mx.example", "MX")] = {"Status": 0, "Answer": [{"data": "10 mail.mx.example."}, {"data": "5 mail2.mx.example."}]}
checks["MX sorted by preference"] = vm.mx_hosts("mx.example") == ["mail2.mx.example", "mail.mx.example"]
TABLE[("aonly.example", "MX")] = {"Status": 0, "Answer": []}
TABLE[("aonly.example", "A")] = {"Status": 0, "Answer": [{"data": "203.0.113.5"}]}
checks["A-only domain → implicit MX = the domain"] = vm.mx_hosts("aonly.example") == ["aonly.example"]
TABLE[("nothing.example", "MX")] = {"Status": 0, "Answer": []}
TABLE[("nothing.example", "A")] = {"Status": 0, "Answer": []}
checks["no MX and no A → []"] = vm.mx_hosts("nothing.example") == []
TABLE[("nx.example", "MX")] = {"Status": 3}
checks["NXDOMAIN → []"] = vm.mx_hosts("nx.example") == []
checks["DoH down + no dig → None"] = vm.mx_hosts("down.example") is None
checks["probe: None → UNKNOWN, not REJECTED"] = vm.probe("a@down.example")["verdict"] == "UNKNOWN"
checks["probe: [] → REJECTED"] = vm.probe("a@nothing.example")["verdict"] == "REJECTED"

# ── a 5xx about OUR IP is not a verdict on their mailbox ─────────────────────
for d, want in [
    ("550 5.7.1 Service unavailable; Client host [2a02:4780:10:5a42::1] blocked using Spamhaus", True),
    ("550 5.7.1 [2a02:4780:10:5a42::1] blocked using Spam", True),
    ("550 5.7.606 Access denied, banned sending IP [1.2.3.4]", True),
    ("550 5.7.1 Your IP has a poor reputation", True),
    ("554 5.7.1 <a@b.com>: Relay access denied", False),        # the server does not host that domain
    ("550 5.1.1 User unknown in virtual mailbox table", False),
    ("550 No such user here", False),
    ("552 Requested mail action aborted: exceeded storage allocation", False),
]:
    checks[f"about_us: {d[:44]!r} → {want}"] = vm.about_us(d) is want
checks["about_us: the reply quotes the address we connected from"] = vm.about_us("550 [203.0.113.9] denied", "203.0.113.9")
checks["probe binds IPv4 (same switch as the send path)"] = vm._source_address() == ("0.0.0.0", 0)

TABLE[("live.example", "MX")] = {"Status": 0, "Answer": [{"data": "10 mx.live.example."}]}
class FakeSMTP:
    reply = (550, b"5.7.1 Client host [2a02:4780:10:5a42::1] blocked using Spamhaus")
    raise_at = None
    def __init__(self, host, port, timeout=None, source_address=None):
        FakeSMTP.bound = source_address
        self.sock = type("S", (), {"getsockname": lambda self: ("192.0.2.7", 51234)})()
        if FakeSMTP.raise_at == "greeting":
            raise vm.smtplib.SMTPConnectError(554, b"5.7.1 Your IP 192.0.2.7 is listed in a blocklist")
    def ehlo(self, h): return 250, b"ok"
    def mail(self, f):
        if FakeSMTP.raise_at == "mail":
            raise vm.smtplib.SMTPSenderRefused(550, b"5.7.1 Sender IP blocked using dnsbl", f)
        return 250, b"ok"
    def rcpt(self, a): return FakeSMTP.reply
    def quit(self): pass
vm.smtplib.SMTP = FakeSMTP

r = vm.probe("real@live.example")
checks["blocklist 5xx at RCPT → BLOCKED, never REJECTED"] = r["verdict"] == "BLOCKED" and r["local_ip"] == "192.0.2.7"
checks["the probe actually asks for IPv4"] = FakeSMTP.bound == ("0.0.0.0", 0)
FakeSMTP.reply = (550, b"5.1.1 User unknown in virtual mailbox table")
checks["a real no-such-user is still REJECTED"] = vm.probe("ghost@live.example")["verdict"] == "REJECTED"
FakeSMTP.reply = (250, b"ok")
checks["a good mailbox is still ACCEPTED"] = vm.probe("ok@live.example")["verdict"] == "ACCEPTED"
FakeSMTP.raise_at = "greeting"
checks["blocked at the greeting → BLOCKED, not REJECTED"] = vm.probe("ok@live.example")["verdict"] == "BLOCKED"
FakeSMTP.raise_at = "mail"
checks["blocked at MAIL FROM → BLOCKED"] = vm.probe("ok@live.example")["verdict"] == "BLOCKED"
FakeSMTP.raise_at = None

# ── what the send path does with each verdict ────────────────────────────────
import os, tempfile
os.environ["CLAWBOT_STATE_DIR"] = tempfile.mkdtemp(prefix="verify-test-")
import send_email as SE
def outcome(verdict, detail, code=550, ip="192.0.2.7"):
    return SE.rcpt_outcome({"address": "them@live.example", "verdict": verdict, "code": code,
                            "detail": detail, **({"local_ip": ip} if verdict == "BLOCKED" else {})})
ref, warn = outcome("BLOCKED", "5.7.1 Client host [2a02:4780:10:5a42::1] blocked using Spamhaus")
checks["send path: BLOCKED never refuses"] = ref is None
checks["send path: BLOCKED says it was our IP and that it is sending anyway"] = (
    "our own IP (192.0.2.7)" in warn and "not the mailbox" in warn and "sending anyway" in warn)
ref, warn = outcome("REJECTED", "5.1.1 User unknown in virtual mailbox table")
checks["send path: REJECTED still refuses with the reason"] = ref is not None and "hard-bounce" in ref and warn is None
ref, warn = outcome("UNKNOWN", "timeout")
checks["send path: UNKNOWN warns, allows"] = ref is None and "inconclusive" in warn
ref, warn = outcome("ACCEPTED", "ok", 250)
checks["send path: ACCEPTED is silent"] = ref is None and warn is None
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
sys.exit(0 if ok else 1)
