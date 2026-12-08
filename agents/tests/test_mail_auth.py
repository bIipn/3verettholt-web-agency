#!/usr/bin/env python3
"""mail_auth.py with a fake public resolver: SPF / DKIM must vouch for EVERY host our
mailboxes send through (Namecheap + Google since 2026-09-18); leftovers and the MX side
that needs aliases are named; the human table prints the fix."""
import contextlib, io, os, pathlib, sys, tempfile
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import mail_auth as ma

DNS = {}
def fake_doh(name, rtype="A"):
    key = (name.lower(), rtype.upper())
    if key not in DNS:
        return {"Status": 3, "Answer": []}
    return {"Status": 0, "Answer": [{"data": v} for v in DNS[key]]}
ma.doh_query = fake_doh
ma.MBX.OUT["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19",
   "smtp_host": "mail.privateemail.com", "smtp_port": 465, "imap_host": "mail.privateemail.com", "imap_port": 993},
  {"id": "owner", "address": "mailbox2@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993},
  {"id": "mailbox3", "address": "mailbox3@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_3", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993},
  {"id": "designs", "address": "mailbox4@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_4", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993}]   # a two-host roster; the shipped config has one mailbox
ma.MBX._CACHE["key"] = None
D = "youragency.com"
def txt(name, *vals): DNS[(name.lower(), "TXT")] = [f'"{v}"' for v in vals]
def mx(*hosts): DNS[(D, "MX")] = [f"{i + 1} {h}." for i, h in enumerate(hosts)]
BOTH = {"google", "namecheap private email"}

checks = {}
checks["sending hosts are read off the live roster: Namecheap and Google"] = ma.sending_operators(D) == BOTH
# everything published for both hosts → ok; the MX side that must hold the other host's aliases is named
mx("mail.privateemail.com"); txt(D, "v=spf1 include:spf.privateemail.com include:_spf.google.com ~all")
txt(f"_dmarc.{D}", "v=DMARC1; p=none; rua=mailto:hey@youragency.com")
txt(f"privateemail._domainkey.{D}", "v=DKIM1; k=rsa; p=MIIB..."); txt(f"google._domainkey.{D}", "v=DKIM1; k=rsa; p=MIIB...")
r = ma.check_domain(D, BOTH)
checks["both hosts vouched for → ok, no leftovers, both selectors named"] = (
    r["ok"] and r["spf_missing"] == [] and r["dkim_missing"] == [] and r["stale"] == [] and set(r["dkim_selector"].split(", ")) == {"google", "privateemail"})
checks["MX at Namecheap with Google sending too → the alias side is named"] = "inbound lands at namecheap private email" in r["mx_note"] and "google must exist there as an alias" in r["mx_note"]
# the Google half not published yet (the state on 2026-09-18): NOT ok, exactly what is missing named, the Workspace fix printed
txt(D, "v=spf1 include:spf.privateemail.com ~all"); DNS.pop((f"google._domainkey.{D}", "TXT"))
r2 = ma.check_domain(D, BOTH)
checks["Google half missing → spf and dkim NOT ok, missing lists name google only"] = (
    not r2["ok"] and r2["spf_missing"] == ["google"] and r2["dkim_missing"] == ["google"] and r2["stale"] == []
    and "_spf.google.com" in r2["fix"] and "Authenticate email" in r2["fix"] and "privateemail" not in r2["fix"])
# a host nobody sends through any more is a leftover, not a requirement
r3 = ma.check_domain(D, {"google"})
checks["only Google sending → the Namecheap include and key are leftovers, Google still missing"] = (
    not r3["ok"] and r3["dkim_missing"] == ["google"] and any("spf.privateemail.com" in x for x in r3["stale"])
    and any("privateemail._domainkey" in x for x in r3["stale"]))
# MX at Google while both send: Namecheap addresses need Google aliases
mx("smtp.google.com"); txt(D, "v=spf1 include:spf.privateemail.com include:_spf.google.com ~all"); txt(f"google._domainkey.{D}", "v=DKIM1; k=rsa; p=MIIB...")
r4 = ma.check_domain(D, BOTH)
checks["MX at Google with Namecheap sending too → ok, and the Namecheap addresses need Google aliases"] = (
    r4["ok"] and "inbound lands at google" in r4["mx_note"] and "namecheap private email must exist there as an alias" in r4["mx_note"])
# MX at a host nobody sends through: every address needs a home there
mx("mx.someotherhost.example"); r5 = ma.check_domain(D, BOTH)
checks["MX at a third host → plain checks pass, note says every sending address needs a home there"] = r5["ok"] and "every sending address needs a mailbox or alias there" in r5["mx_note"]
# the human table
ma.MBX.domains = lambda: [D]
mx("mail.privateemail.com"); txt(D, "v=spf1 include:spf.privateemail.com ~all"); DNS.pop((f"google._domainkey.{D}", "TXT"))
sys.argv = ["mail_auth.py"]
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = ma.main()
o = _b.getvalue()
checks["table: inbound + sending hosts, the missing include and selector named with their host, the alias note, the fix, exit 1"] = (
    rc == 1 and "inbound MX: namecheap private email" in o and "sending through: google, namecheap private email" in o
    and "missing include:_spf.google.com (google sends)" in o and "missing google._domainkey (google signs with it)" in o
    and "must exist there as an alias" in o and "Start authentication" in o)
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
sys.exit(0 if ok else 1)
