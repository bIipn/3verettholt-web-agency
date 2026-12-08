#!/usr/bin/env python3
"""DMARC aggregate reports with a fake IMAP: zipped / gzipped / bare XML,
aligned-vs-raw verdicts, the DKIM d= a wrong key silently loses, dedupe
across scans, filing under DMARC without ever expunging, health verdicts."""
import contextlib, gzip, io, json, os, pathlib, shutil, sys, tempfile, zipfile
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
os.environ["SMTP_PASSWORD"] = "hunter2-never-printed"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import dmarc_reports as dr

NOW = datetime.now(timezone.utc)
E = int(NOW.timestamp())

def xml(org, rid, rows, policy="none"):
    recs = "".join(f"""<record><row><source_ip>{ip}</source_ip><count>{n}</count>
      <policy_evaluated><disposition>{disp}</disposition><dkim>{dk}</dkim><spf>{sp}</spf></policy_evaluated></row>
      <identifiers><header_from>youragency.com</header_from></identifiers>
      <auth_results>{'<dkim><domain>' + dkd + '</domain><result>pass</result><selector>privateemail</selector></dkim>' if dkd else ''}
      <spf><domain>{spd}</domain><result>{spr}</result></spf></auth_results></record>"""
      for ip, n, disp, dk, sp, dkd, spd, spr in rows)
    return f"""<?xml version="1.0"?><feedback><report_metadata><org_name>{org}</org_name>
      <email>noreply-dmarc-support@google.com</email><report_id>{rid}</report_id>
      <date_range><begin>{E - 86400}</begin><end>{E}</end></date_range></report_metadata>
      <policy_published><domain>youragency.com</domain><adkim>r</adkim><aspf>r</aspf><p>{policy}</p></policy_published>
      {recs}</feedback>""".encode()

GOOD = xml("google.com", "111", [("198.54.122.1", 7, "none", "pass", "pass", "youragency.com", "youragency.com", "pass")])
# Namecheap signing with ITS key: raw DKIM passes for privateemail.com, aligned DKIM fails, SPF carries DMARC
MISALIGNED = xml("Yahoo", "222", [("198.54.122.2", 3, "none", "fail", "pass", "privateemail.com", "youragency.com", "pass")])
# someone else entirely
SPOOF = xml("Microsoft", "333", [("203.0.113.9", 4, "quarantine", "fail", "fail", "", "evil.example", "fail")], policy="quarantine")

def wrap(xml_bytes, how, mid, subj="Report Domain: youragency.com Submitter: google.com Report-ID: 111"):
    m = EmailMessage()
    m["From"] = "noreply-dmarc-support@google.com"; m["To"] = "hey@youragency.com"; m["Subject"] = subj
    m["Message-ID"] = mid
    m.set_content("attached")
    if how == "zip":
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("google.com!youragency.com!1!2.xml", xml_bytes)
        m.add_attachment(b.getvalue(), maintype="application", subtype="zip", filename="r.zip")
    elif how == "gz":
        m.add_attachment(gzip.compress(xml_bytes), maintype="application", subtype="gzip", filename="r.xml.gz")
    else:
        m.add_attachment(xml_bytes, maintype="application", subtype="xml", filename="r.xml")
    return m.as_bytes()

checks = {}
# ── parsing ──────────────────────────────────────────────────────────────────
import email as _email
for how in ("zip", "gz", "xml"):
    got = dr.extract_xml(_email.message_from_bytes(wrap(GOOD, how, f"<{how}@g>")))
    checks[f"extract_xml: {how} attachment yields the XML"] = len(got) == 1 and b"<feedback" in got[0]
rep = dr.parse_report(GOOD)
checks["parse_report: metadata + policy + one row with the aligned verdicts and the DKIM d="] = (
    rep["org"] == "google.com" and rep["report_id"] == "111" and rep["domain"] == "youragency.com" and rep["policy"] == "none"
    and rep["rows"][0]["count"] == 7 and rep["rows"][0]["dkim"] == "pass" and rep["rows"][0]["spf"] == "pass"
    and rep["rows"][0]["dkim_domain"] == "youragency.com" and rep["end"][:10] == NOW.date().isoformat())
mis = dr.parse_report(MISALIGNED)
checks["parse_report: raw DKIM pass for another domain is an ALIGNED fail"] = (
    mis["rows"][0]["dkim"] == "fail" and mis["rows"][0]["dkim_raw"] == "pass" and mis["rows"][0]["dkim_domain"] == "privateemail.com")

# ── the summary and the health verdict ───────────────────────────────────────
base = {"ts": NOW.isoformat(), "key": "k"}
tot = dr.summarise(30, [{**base, **rep}])
checks["summarise: 7 messages, all aligned on both, google 7/7"] = (
    tot["messages"] == 7 and tot["pass"] == 7 and tot["dkim_aligned"] == 7 and tot["spf_aligned"] == 7
    and tot["orgs"]["google.com"] == {"messages": 7, "pass": 7} and tot["dkim_domains"] == {"youragency.com": 7})
st, line = dr.verdict(tot, ["youragency.com"])
checks["verdict OK when everything aligns"] = st == "OK" and "aligned pass 100%" in line and "google.com 7/7" in line
tot2 = dr.summarise(30, [{**base, **rep}, {**base, **mis}])
st2, line2 = dr.verdict(tot2, ["youragency.com"])
checks["summarise: DMARC passes on SPF alone when DKIM is misaligned"] = tot2["pass"] == 10 and tot2["dkim_aligned"] == 7
checks["verdict: partial DKIM alignment is a WARN naming the rate"] = st2 == "WARN" and "DKIM aligned on only 70%" in line2
tot3 = dr.summarise(30, [{**base, **mis}])
st3, line3 = dr.verdict(tot3, ["youragency.com"])
checks["verdict: NO aligned DKIM at all names the signature seen (privateemail.com)"] = (
    st3 == "WARN" and "no DKIM aligned" in line3 and "privateemail.com" in line3)
spoof = dr.parse_report(SPOOF)
tot4 = dr.summarise(30, [{**base, **rep}, {**base, **spoof}])
st4, line4 = dr.verdict(tot4, ["youragency.com"])
checks["verdict: unaligned source IP is named with its count, quarantines counted"] = (
    st4 == "WARN" and "203.0.113.9 (4)" in line4 and "4 quarantined" in line4 and tot4["unaligned_sources"] == {"203.0.113.9": 4})
old = {**base, **rep, "end": (NOW - timedelta(days=40)).isoformat()}
checks["summarise: a report older than the window is left out"] = dr.summarise(30, [old])["reports"] == 0
checks["verdict INFO with no reports"] = dr.verdict(dr.summarise(30, []), ["youragency.com"])[0] == "INFO"

# ── the scan: fake IMAP on the rua mailbox ───────────────────────────────────
class FakeIMAP:
    inbox = {b"5": wrap(GOOD, "zip", "<a@g>"), b"6": wrap(MISALIGNED, "gz", "<b@y>", "Report domain: youragency.com Submitter: Yahoo! Inc. Report-ID: 222"),
             b"7": wrap(b"not a report", "xml", "<c@x>", "Report Domain: junk")}
    dmarc_folder = {}
    created, moved, expunged, selected = [], [], [], []
    def __init__(self, h, p=993, timeout=None): self.cur = None
    def login(self, u, pw): assert pw == "hunter2-never-printed"; self.user = u
    def select(self, f, readonly=False):
        f = f.strip('"'); self.cur = f; FakeIMAP.selected.append((f, readonly))
        return ("OK" if f == "INBOX" or (f == "DMARC" and "DMARC" in FakeIMAP.created) else "NO"), [b""]
    def create(self, f): FakeIMAP.created.append(f); return "OK", [b""]
    def uid(self, cmd, *a):
        box = FakeIMAP.inbox if self.cur == "INBOX" else FakeIMAP.dmarc_folder
        if cmd == "SEARCH":
            assert a[1] == "SUBJECT"
            return "OK", [b" ".join(u for u, raw in box.items() if b"Subject: Report" in raw or b"Subject: report" in raw.lower())]
        if cmd == "FETCH":
            return "OK", [(b"x (BODY[] {n}", box[a[0]]), b")"]
        if cmd == "MOVE":
            FakeIMAP.moved.append((a[0], a[1])); FakeIMAP.dmarc_folder[a[0]] = FakeIMAP.inbox.pop(a[0]); return "OK", [b""]
        if cmd in ("EXPUNGE", "STORE", "COPY"):
            FakeIMAP.expunged.append(cmd); return "OK", [b""]
        return "NO", [b""]
    def logout(self): pass
dr.imaplib.IMAP4_SSL = FakeIMAP
dr.MBX.primary = lambda: dr.MBX.mailboxes()[0]
dr.MBX.by_id = lambda i: next((m for m in dr.MBX.mailboxes() if m["id"] == i), None)
dr.MBX.by_address = lambda a: next((m for m in dr.MBX.mailboxes() if m["address"] == (a or "").lower()), None)
dr.MBX.domains = lambda: ["youragency.com"]
dr.MBX.password = lambda m: os.environ.get(m["password_env"], "")
dr.MBX.imap_settings = lambda m: (m["imap_host"], m["imap_port"], m["address"])
dr.MBX.mailboxes = lambda: [{"id": "hey", "address": "hey@youragency.com", "password_env": "SMTP_PASSWORD", "domain": "youragency.com",
                             "imap_host": "mail.privateemail.com", "imap_port": 993},
                            {"id": "owner", "address": "mailbox2@youragency.com", "password_env": "SMTP_PASSWORD_2", "domain": "youragency.com",
                             "imap_host": "imap.gmail.com", "imap_port": 993}]      # no password set → not read, said so
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = dr.scan()
o = _b.getvalue()
rows = dr.records()
checks["scan: every mailbox with a password is read; one without is named, not fatal"] = (
    rc == 0 and "[owner] no password" in o and "MAILBOXES_READ=1/2" in o)
checks["scan: two reports logged (zip + gz), the non-report skipped"] = (
    len(rows) == 2 and {r["org"] for r in rows} == {"google.com", "Yahoo"} and "2 new report(s)" in o and "DMARC_NEW=2" in o)
checks["scan: the report messages are filed under DMARC via UID MOVE, folder created first, nothing expunged"] = (
    FakeIMAP.created == ["DMARC"] and sorted(u for u, _ in FakeIMAP.moved) == [b"5", b"6"]
    and all(f == "DMARC" for _, f in FakeIMAP.moved) and FakeIMAP.expunged == [] and "2 filed under DMARC" in o)
checks["scan: a report-like subject with no report inside stays in the inbox (a prospect's reply is never moved)"] = (
    b"7" in FakeIMAP.inbox and "1 message(s) with a report-like subject but no report" in o)
checks["scan: never prints the password"] = "hunter2" not in o
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc2 = dr.scan()
checks["scan again: the DMARC folder is read too, nothing logged twice"] = (
    rc2 == 0 and len(dr.records()) == 2 and "0 new report(s)" in _b.getvalue() and "2 already read" in _b.getvalue())
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc3 = dr.scan(prefer="nope")
checks["scan --mailbox unknown refuses"] = rc3 == 2 and "REFUSED" in _b.getvalue()
os.environ["SMTP_PASSWORD"] = ""
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc5 = dr.scan()
checks["scan: no mailbox readable → REFUSED rc 3"] = rc5 == 3 and "no mailbox could be read" in _b.getvalue()
os.environ["SMTP_PASSWORD"] = "hunter2-never-printed"
# a receiver that namespaces the schema still parses; an empty feedback element is not a report
NS = GOOD.replace(b"<feedback>", b'<feedback xmlns="http://dmarc.org/dmarc-xml/0.1">', 1)
checks["a namespaced report parses like a plain one"] = dr.parse_report(NS)["org"] == "google.com" and dr.parse_report(NS)["rows"][0]["count"] == 7
try:
    dr.parse_report(b"<feedback></feedback>"); checks["an empty feedback is refused as 'not a report'"] = False
except ValueError:
    checks["an empty feedback is refused as 'not a report'"] = True
FakeIMAP.inbox[b"9"] = wrap(b"<feedback></feedback>", "xml", "<e@x>"); _m = len(FakeIMAP.moved)
with contextlib.redirect_stdout(io.StringIO()):
    dr.scan()
checks["an empty report message stays in the inbox, unfiled"] = len(FakeIMAP.moved) == _m and b"9" in FakeIMAP.inbox
# --keep leaves messages where they are
FakeIMAP.inbox[b"8"] = wrap(GOOD, "zip", "<d@g>"); before = len(FakeIMAP.moved)
with contextlib.redirect_stdout(io.StringIO()):
    dr.scan(archive=False)
checks["scan --keep: logged but not moved"] = len(FakeIMAP.moved) == before and b"8" in FakeIMAP.inbox and len(dr.records()) == 3
# the human view
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    dr.show(30)
o = _b.getvalue()
checks["show: verdict line, signatures seen, newest reports"] = (
    o.startswith(("OK", "WARN")) and "privateemail.com" in o and "youragency.com" in o and "newest reports" in o and "google.com" in o)
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
