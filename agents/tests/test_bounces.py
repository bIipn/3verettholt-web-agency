#!/usr/bin/env python3
"""Inbox-sorting tests for check_replies.py — fake IMAP, isolated state dir.

Covers every bucket the scanner must get right: plain + RFC 3464 bounces (hard
vs soft, HTML-only NDRs, no Message-ID), reputation DSNs → cool-down, prospect
replies that LOOK like bounces, STOP from a different mailbox, quoted-footer
false positives, ambiguous bare stop-words → HELD, out-of-office auto-replies,
8-bit subjects that used to abort the scan, and a provider notice → cap 0.
"""
import contextlib, io, json, os, pathlib, shutil, sys, tempfile
from email.utils import format_datetime
from datetime import datetime, timezone, timedelta

sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
os.environ.setdefault("SMTP_PASSWORD", "pw"); os.environ.pop("RAMP_NOW", None)
import yaml as _yaml
_root = pathlib.Path(__file__).resolve().parent.parent
_c = _yaml.safe_load((_root / "config.yaml").read_text())
_c["outreach"]["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name",
                                "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"}]   # one mailbox, as these fixtures assume
(sd / "config.yaml").write_text(_yaml.safe_dump(_c)); os.environ["CLAWBOT_CONFIG"] = str(sd / "config.yaml")
NOW = datetime.now(timezone.utc)
D = format_datetime(NOW - timedelta(hours=2))          # a fresh event (inside the 48h cool-down window)
OLD = format_datetime(NOW - timedelta(days=9))         # a backfilled old DSN — history, not an event
P = ["owner@testwinery.com", "jim@landscape.com", "sue@bakery.com", "jim2@garage.com", "pat@delivery.com",
     "postmaster@tinybiz.com", "info@thepostmasterpub.com", "kim@quotes.com", "lee@longreply.com",
     "amy@ooo.com", "old@stale.com", "nom1@x.com", "nom2@x.com", "rob@smallshop.com", "ip@hostip.com"]
# who runs the receivers' mail: the rejection rule reads it (a gatekeeper trips the cool-down at once);
# every receiver below is cached so no test ever waits on a live DNS lookup
(sd / "mx_cache.json").write_text(json.dumps({"bigcorp.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-09-01T00:00:00+00:00"},
                                              "quotes.com": {"mx": ["mail.quotes.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
                                              "smallshop.com": {"mx": ["mail.smallshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
                                              "hostip.com": {"mx": ["mx.hostip.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"}}))
lines = []
for i, a in enumerate(P):
    lines.append(json.dumps({"ts": (NOW - timedelta(days=3)).isoformat(), "epoch": 1.0, "to": a,
                             "subject": "Your delivery notification page" if a == "pat@delivery.com" else f"Rebuilt your page {i}",
                             "mode": "cold", "message_id": f"<m{i}@youragency.com>", "sent": True}))
lines.append(json.dumps({"ts": (NOW - timedelta(days=1)).isoformat(), "epoch": 1.0, "to": "owner@example.com", "subject": "A quick look at your website",
                         "mode": "seed", "message_id": "<seed1@youragency.com>", "mailbox": "hey", "sent": True}))
(sd / "outreach_sent.jsonl").write_text("\n".join(lines) + "\n")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import check_replies as cr
import ramp

def m(headers: str, body: str) -> bytes:
    return (headers.strip("\n") + "\r\n\r\n" + body).replace("\n", "\r\n").encode("utf-8", "surrogateescape")

MSGS = {
 # 1 plain-text hard bounce (Postfix style)
 1: m(f"From: Mail Delivery System <MAILER-DAEMON@mail.privateemail.com>\nSubject: Undeliverable: Rebuilt your page 0\nMessage-ID: <dsn1@pe>\nDate: {D}\nContent-Type: text/plain",
      "Your message to owner@testwinery.com could not be delivered.\n550 5.1.1 User unknown\n"),
 # 2 Exchange-style multipart/report: HTML human part + delivery-status (Final-Recipient) + attached original
 2: m(f"From: postmaster@bakery.com\nSubject: Undeliverable: Rebuilt your page 2\nMessage-ID: <ndr2@ex>\nDate: {D}\nContent-Type: multipart/report; report-type=delivery-status; boundary=\"B2\"",
      "--B2\nContent-Type: text/html\n\n<html><body><p>Delivery has failed to these recipients.</p></body></html>\n"
      "--B2\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; ex.bakery.com\n\nFinal-Recipient: rfc822;sue@bakery.com\nAction: failed\nStatus: 5.2.2\nDiagnostic-Code: smtp;550 5.2.2 mailbox full\n\n"
      "--B2\nContent-Type: message/rfc822\n\nFrom: hey@youragency.com\nTo: sue@bakery.com\nSubject: Rebuilt your page 2\n\nHi Sue.\n--B2--\n"),
 # 3 delay notice → soft
 3: m(f"From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\nSubject: Delivery Status Notification (Delay)\nMessage-ID: <dly3@g>\nDate: {D}\nContent-Type: text/plain",
      "Your message to jim2@garage.com has been delayed. Gmail will keep trying for 47 more hours.\n"),
 # 4 reputation DSN (fresh) from ONE small receiver → logged, no cool-down by itself (one cPanel box restarted
 #   every mailbox from the floor, 2026-09-29)
 4: m(f"From: MAILER-DAEMON@mail.privateemail.com\nSubject: Undeliverable: Rebuilt your page 7\nMessage-ID: <rep4@pe>\nDate: {D}\nContent-Type: multipart/report; report-type=delivery-status; boundary=\"B4\"",
      "--B4\nContent-Type: text/plain\n\nDelivery failed.\n--B4\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; pe\n\nFinal-Recipient: rfc822;kim@quotes.com\nAction: failed\nStatus: 5.7.1\nDiagnostic-Code: smtp;550 5.7.1 Message rejected as spam by Content Filtering\n--B4--\n"),
 # 19 a SECOND small receiver inside 48h → that is the cool-down (two distinct receivers)
 19: m(f"From: MAILER-DAEMON@mail.privateemail.com\nSubject: Undeliverable: Rebuilt your page 13\nMessage-ID: <rep19@pe>\nDate: {D}\nContent-Type: multipart/report; report-type=delivery-status; boundary=\"B19\"",
       "--B19\nContent-Type: text/plain\n\nDelivery failed.\n--B19\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; pe\n\nFinal-Recipient: rfc822;rob@smallshop.com\nAction: failed\nStatus: 5.0.0\nDiagnostic-Code: smtp;550 Rejected due to high probability of spam\n--B19--\n"),
 # 5 prospect reply whose SUBJECT matches the DSN regex → a reply (opt-out), never a bounce
 5: m(f"From: Pat <pat@delivery.com>\nSubject: Re: Your delivery notification page\nMessage-ID: <r5@d>\nDate: {D}\nContent-Type: text/plain", "Please remove me from your list.\n"),
 # 6 postmaster@ prospect says STOP → opt-out
 6: m(f"From: postmaster@tinybiz.com\nSubject: Re: Rebuilt your page 5\nMessage-ID: <r6@t>\nDate: {D}\nContent-Type: text/plain", "STOP. unsubscribe me.\n"),
 # 7 STOP from a DIFFERENT mailbox, threaded on our Message-ID → opt-out for both addresses
 7: m(f"From: Bed Otluh <bob.owner@gmail.com>\nSubject: Re: Rebuilt your page 6\nIn-Reply-To: <m6@youragency.com>\nMessage-ID: <r7@g>\nDate: {D}\nContent-Type: text/plain", "Stop emailing us.\n"),
 # 8 warm reply that quotes our footer (contains 'Reply STOP') → a normal HOT lead
 8: m(f"From: Jim <jim@landscape.com>\nSubject: Re: Rebuilt your page 1\nMessage-ID: <r8@l>\nDate: {D}\nContent-Type: text/plain",
      "Wow, this looks great. How much?\n\nOn Tue, Sep 1, 2026 Your Name <hey@youragency.com> wrote:\n> Hi Jim — I rebuilt your page.\n> Reply STOP and I won't email you again.\n"),
 # 9 long reply with a bare 'stop' → HELD for the owner
 9: m(f"From: Lee <lee@longreply.com>\nSubject: Re: Rebuilt your page 8\nMessage-ID: <r9@l>\nDate: {D}\nContent-Type: text/plain",
      "Thanks for this. We might stop by your studio next week to talk it over — could you send pricing and a couple of examples first?\n"),
 # 10 out-of-office → auto-reply bucket
 10: m(f"From: Amy <amy@ooo.com>\nSubject: Automatic reply: Rebuilt your page 9\nAuto-Submitted: auto-replied\nMessage-ID: <a10@o>\nDate: {D}\nContent-Type: text/plain", "I am out of the office until Monday.\n"),
 # 11 stranger spam with a RAW 8-bit subject (used to abort the whole scan)
 11: b"From: promo@stranger.example\nSubject: caf\xc3\xa9 offre sp\xc3\xa9ciale\nMessage-ID: <s11@x>\nContent-Type: text/plain\n\nbuy now\n".replace(b"\n", b"\r\n"),
 # 12 provider notice → cap 0 until a human clears
 12: m(f"From: Namecheap Support <abuse@namecheap.com>\nSubject: Your Private Email mailbox has been limited due to spam complaints\nMessage-ID: <n12@nc>\nDate: {D}\nContent-Type: text/plain", "We have received complaints about outgoing mail from hey@youragency.com.\n"),
 # 18 Google account mail (2-Step Verification turned on) — "compromised" in the body, no-reply local part:
 #    NOT a provider notice; read as one it zeroed every cold send (2026-09-18)
 18: m(f"From: Google <no-reply@accounts.google.com>\nSubject: 2-Step Verification turned on\nMessage-ID: <g18@google>\nDate: {D}\nContent-Type: text/plain",
       "2-Step Verification was turned on for mailbox2@youragency.com. If you didn't turn this on, your account may be compromised — unusual activity was detected.\n"),
 # 17 the owner answering his own seed probe from the seed inbox (threaded) → ignored, never a lead
 17: m(f"From: the owner <owner@example.com>\nSubject: Re: A quick look at your website\nIn-Reply-To: <seed1@youragency.com>\nMessage-ID: <s17@g>\nDate: {D}\nContent-Type: text/plain", "looks like it landed fine\n"),
 # 21 a plain-text bounce whose host IP precedes the code: "[64.4.5.100] said: 550 5.1.1" used to parse as
 #    status 4.5.100 (a deferral) — it is a plain hard bounce (user unknown), no reputation signal
 21: m(f"From: MAILER-DAEMON@mail.privateemail.com\nSubject: Undeliverable: Rebuilt your page 14\nMessage-ID: <ip21@pe>\nDate: {D}\nContent-Type: text/plain",
       "<ip@hostip.com>: host mx.hostip.com[64.4.5.100] said: 550 5.1.1 User unknown (in reply to RCPT TO command)\n"),
 # 13/14 two DSNs WITHOUT a Message-ID → both logged (no dedup collapse)
 13: m(f"From: MAILER-DAEMON@qmail.host\nSubject: failure notice\nDate: {D}\nContent-Type: text/plain", "Sorry, nom1@x.com does not exist. 550 5.1.1\n"),
 14: m(f"From: MAILER-DAEMON@qmail.host\nSubject: failure notice\nDate: {D}\nContent-Type: text/plain", "Sorry, nom2@x.com does not exist. 550 5.1.1\n"),
 # 15 a registrar PROMO must not be a provider notice
 15: m(f"From: Namecheap <newsletter@namecheap.com>\nSubject: Limited time: 50% off domains\nMessage-ID: <p15@nc>\nDate: {D}\nContent-Type: text/plain", "Sale ends soon.\n"),
 # 16 an OLD reputation DSN (backfill) must be logged but must NOT trip anything
 16: m(f"From: MAILER-DAEMON@mail.privateemail.com\nSubject: Undeliverable: Rebuilt your page 10\nMessage-ID: <old16@pe>\nDate: {OLD}\nContent-Type: text/plain", "old@stale.com: 550 5.7.1 blocked as spam\n"),
}

class FakeIMAP:
    def __init__(self, h, p, timeout=None): pass
    def login(self, u, p): pass
    def select(self, b): pass
    def search(self, cs, q): return ("OK", [" ".join(str(k) for k in MSGS).encode()])
    def fetch(self, n, s): return ("OK", [(n, MSGS[int(n)])])
    def logout(self): pass
cr.imaplib.IMAP4_SSL = FakeIMAP

# scan #16 alone first: the old DSN must not create a cool-down
ALL = dict(MSGS); MSGS.clear(); MSGS[16] = ALL[16]
rc_old = cr.scan()
no_trip_from_old = not (sd / "ramp_cooldown.json").exists()
# then #4 alone: one small receiver's spam rejection is logged, judged, and trips nothing
MSGS.clear(); MSGS[4] = ALL[4]
_b4 = io.StringIO()
with contextlib.redirect_stdout(_b4):
    rc_single = cr.scan()
no_trip_from_single = not (sd / "ramp_cooldown.json").exists()
rej_single = ramp.reputation_rejections()
rule_small = ramp.rejection_should_trip("kim@quotes.com")
rule_gate = ramp.rejection_should_trip("ann@bigcorp.com")
MSGS.clear(); MSGS.update(ALL)
rc = cr.scan(); cr.scan()  # second scan must not duplicate
_scan_state = json.loads((sd / "imap_scan.json").read_text())

def J(name):
    p = sd / name
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
b, r, a, n, h = J("bounces.jsonl"), J("replies.jsonl"), J("autoreplies.jsonl"), J("provider_notices.jsonl"), J("holds.jsonl")
hard = {x["address"] for x in b if x.get("kind") == "hard" and x.get("address")}
soft = {x["address"] for x in b if x.get("kind") == "soft" and x.get("address")}
by_from = {x["from"]: x for x in r}
cd = json.loads((sd / "ramp_cooldown.json").read_text()) if (sd / "ramp_cooldown.json").exists() else {}
pend = {x["from"] for x in cr.pending_replies()}
ec = ramp.effective_cap()
import send_email as se
se.OUT["cold_outreach"] = True   # cold sending is tested here; the live switch (outreach.cold_outreach: false, 2026-12-08) has its own checks in test_rails.sh
checks = {
 "scan rc0": rc == 0 and rc_old == 0,
 "records carry the mailbox id": all(x.get("mailbox") == "hey" for x in b + r + a + n),
 "a threaded reply from the seed inbox is never a lead": "owner@example.com" not in by_from and "owner@example.com" not in cr.replied_addresses(),
 "old DSN logged but tripped nothing": no_trip_from_old and any(x.get("address") == "old@stale.com" for x in b),
 "hard bounces attributed (plain + HTML NDR + no-mid)": hard == {"owner@testwinery.com", "sue@bakery.com", "kim@quotes.com", "rob@smallshop.com", "ip@hostip.com", "nom1@x.com", "nom2@x.com", "old@stale.com"},
 "a host IP before the code never reads as a 4.x deferral (status 5.1.1, kind hard, no reputation text)": any(
     x.get("address") == "ip@hostip.com" and x.get("kind") == "hard" and x.get("status") == "5.1.1" and not x.get("reputation") for x in b),
 "bounce records carry the reporter and the reputation text the scanner judged": all(
     "reporter" in x and "reputation" in x for x in b) and any(x.get("address") == "kim@quotes.com" and "5.7.1" in (x.get("reputation") or "") for x in b),
 "no cool-down reason carries an address (it reaches the Telegram WARN line)": bool(cd.get("trips")) and all("@" not in t.get("reason", "") for t in cd.get("trips", [])),
 "one small receiver's spam rejection: logged as a hard bounce, judged, no cool-down": (
     rc_single == 0 and no_trip_from_single and len(rej_single) == 1 and rej_single[0]["receiver"] == "quotes.com"
     and rej_single[0]["operator"] == "their own server" and rule_small[0] is False and "one receiver's opinion" in rule_small[1]
     and "rejected us as spam" in _b4.getvalue()),
 "a gatekeeper's rejection would trip at once (the MX cache names google)": rule_gate[0] is True and "gatekeeper" in rule_gate[1],
 "a second distinct small receiver inside 48h trips the cool-down": (
     len(ramp.reputation_rejections()) == 2 and any("DSN reputation signal" in t.get("reason", "") for t in cd.get("trips", []))),
 "delay notice is soft": soft == {"jim2@garage.com"},
 "no duplicate records on rescan": len(b) == 9 and len(r) == 5,
 "bounce ts = DSN Date, not scan time": all(abs((datetime.fromisoformat(x["ts"]) - (NOW - timedelta(hours=2))).total_seconds()) < 120 for x in b if x["address"] != "old@stale.com"),
 "helper hard-only": cr.bounced_addresses() == hard and "jim2@garage.com" not in cr.bounced_addresses(),
 "reply w/ DSN-looking subject is an opt-out, not a bounce": by_from.get("pat@delivery.com", {}).get("opted_out") is True,
 "postmaster@ prospect STOP is an opt-out": by_from.get("postmaster@tinybiz.com", {}).get("opted_out") is True,
 "STOP from other mailbox suppresses both": {"bob.owner@gmail.com", "info@thepostmasterpub.com"} <= cr.opted_out_addresses(),
 "quoted footer is NOT an opt-out": by_from.get("jim@landscape.com", {}).get("opted_out") is False and not by_from["jim@landscape.com"].get("needs_review"),
 "unquoted text stripped": by_from["jim@landscape.com"]["unquoted"].strip() == "Wow, this looks great. How much?",
 "bare 'stop' in long reply → HELD": by_from.get("lee@longreply.com", {}).get("needs_review") is True and cr.held_addresses() == {"lee@longreply.com"},
 "held not pending; warm lead pending": pend == {"jim@landscape.com"},
 "OOO → autoreply bucket, not a reply": len(a) == 1 and "amy@ooo.com" not in cr.replied_addresses(),
 "8-bit subject did not abort the scan": rc == 0 and "jim@landscape.com" in by_from,
 "provider notice logged, promo ignored": len(n) == 1 and "limited" in n[0]["subject"].lower(),
 "the gate records each mailbox's IMAP login outcome for the health check": _scan_state.get("hey", {}).get("ok") is True and "ts" in _scan_state["hey"],
 "a Google account/security email is never a provider notice": not any("google" in (x.get("reporter") or x.get("from") or "") for x in n)
                                                               and not any("2-step" in (x.get("subject") or "").lower() for x in n),
 "cool-down: cap 0, human-clear (provider) + reputation trip recorded": cd.get("cap") == 0 and cd.get("human_clear") is True and any("high probability of spam" in t.get("reason", "") for t in cd.get("trips", [])),
 "ramp sees PROVIDER HOLD, cap 0, follow-ups suspended": ec["cap"] == 0 and ec["followups_suspended"] and any("PROVIDER HOLD" in g["detail"] for g in ec["gate_rows"]),
 "send_email refuses held in cold+reply": any("HELD" in x for x in se.preflight("lee@longreply.com")) and any("HELD" in x for x in se.preflight("lee@longreply.com", reply=True)),
 "send_email refuses hard-bounced follow-up": any("bounced" in x for x in se.preflight("sue@bakery.com", followup=True)),
 "send_email refuses opted-out other mailbox": any("opted out" in x for x in se.preflight("bob.owner@gmail.com", reply=True)),
}
# human decisions
cr.human_hold_action("lee@longreply.com", "clear")
checks["--clear-hold makes it pending"] = "lee@longreply.com" in {x["from"] for x in cr.pending_replies()}
cr.human_hold_action("jim@landscape.com", "optout")
checks["--confirm-optout suppresses"] = "jim@landscape.com" in cr.opted_out_addresses() and "jim@landscape.com" not in {x["from"] for x in cr.pending_replies()}
checks["--clear-cooldown lifts the provider hold"] = ramp.clear_cooldown() and ramp.effective_cap()["cap"] > 0
# the trip stays on record after a plain clear (smoothing restarts from the floor on purpose) …
checks["a cleared trip still restarts the proven-volume count"] = ramp.last_trip_at() != ""
# … unless it was a false alarm: forgetting it hands the earned volume back
_trips = list((json.loads((sd / "ramp_cooldown.json").read_text()).get("trips") or []))
_d = ramp.forget_last_trip()          # the newest trip is the provider notice; the reputation DSN trip stays
checks["--clear-cooldown --false-alarm forgets the NEWEST trip only: the earlier real one still counts"] = (
    bool(_d) and "provider notice" in _d.get("reason", "") and len(_trips) == 2
    and ramp.last_trip_at() == _trips[0]["at"] and not (json.loads((sd / "ramp_cooldown.json").read_text()).get("human_clear")))
_d2 = ramp.forget_last_trip()
checks["forgetting the last trip too → no restart point at all; nothing left to forget"] = (
    bool(_d2) and ramp.last_trip_at() == "" and ramp.forget_last_trip() is None)
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
if not ok:
    print("bounces:", json.dumps(b, indent=1)[:1500]); print("replies:", [(x["from"], x.get("opted_out"), x.get("needs_review")) for x in r]); print("cooldown:", cd)
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
