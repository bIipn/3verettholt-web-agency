#!/usr/bin/env python3
"""The Telegram run report in the owner's template (2026-10-28): the six sections
in order, numbers from the ledger / Stripe state / ramp.status(), the gates in
plain words, no prospect address anywhere, preview sends nothing."""
import contextlib, io, json, os, pathlib, re, shutil, sys, tempfile, types
from datetime import datetime, timezone, timedelta
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
cd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_CLIENTS_DIR"] = str(cd)   # fake client folders: names, never addresses
os.environ.pop("RAMP_NOW", None)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import run_summary as rs
import ramp
REAL_RAMP_STATUS = rs.ramp_status          # the tests stub rs.ramp_status below; this is the real one
# the schedule and the queue target these checks were written under (live since 2026-11-08: Mon–Thu, runs 14/16/18 UTC,
# target 30 while two mailboxes rest) — the new window has its own checks below and in test_ramp.sh §LW
ramp.RAMP["run_hours_utc"] = [15, 18, 21]
ramp.OUT.setdefault("send_window_utc", {})["weekdays"] = [0, 1, 2, 3, 4]
ramp.OUT.setdefault("prospecting", {})["queue_target"] = 60
from lib import experiment as LX
LX.EXP["enabled"] = False                  # the link test's arms are the queue suite's business; the read-outs below use ledger rows

NOW = datetime(2026, 9, 17, 23, 0, tzinfo=timezone.utc)          # 4 PM in California — the day's last run (21:00 UTC) is reporting
def w(name, rows):
    (sd / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
def ago(**kw):
    return (NOW - timedelta(**kw)).isoformat()
# Stripe state: Dana paid two halves (one 10 days ago, one 2 days ago), a care plan, a balance link out for Reyes,
# a TEST-mode payment that must never count, Carole has no link yet (mission's --pending)
w("payments_prepared.jsonl", [
    {"ts": ago(days=12), "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "first", "amount": "400", "mode": "LIVE", "link_id": "L1", "url": "https://buy.stripe.com/a"},
    {"ts": ago(days=3), "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "balance", "amount": "400", "mode": "LIVE", "link_id": "L2", "url": "https://buy.stripe.com/b"},
    {"ts": ago(days=1), "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "care", "amount": "75", "mode": "LIVE", "link_id": "L3", "url": "https://buy.stripe.com/c"},
    {"ts": ago(days=2), "client": "Reyes Fencing", "slug": "reyes-fencing", "stage": "balance", "amount": "600", "mode": "LIVE", "link_id": "L4", "url": "https://buy.stripe.com/d"},
    {"ts": ago(days=2), "client": "Sandbox Co", "slug": "sandbox", "stage": "full", "amount": "800", "mode": "TEST", "link_id": "L5", "url": "https://buy.stripe.com/e"},
])
w("payments_events.jsonl", [
    {"ts": ago(days=10), "paid_at": ago(days=10), "event": "paid", "link_id": "L1", "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "first", "amount": 400.0, "mode": "LIVE"},
    {"ts": ago(days=10), "event": "handled", "link_id": "L1"},
    {"ts": ago(days=2), "paid_at": ago(days=2), "event": "paid", "link_id": "L2", "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "balance", "amount": 400.0, "mode": "LIVE"},
    {"ts": ago(hours=20), "paid_at": ago(hours=20), "event": "paid", "link_id": "L3", "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "care", "amount": 75.0, "mode": "LIVE", "customer": "cus_1", "subscription": "sub_1"},
    {"ts": ago(days=1), "paid_at": ago(days=1), "event": "paid", "link_id": "L5", "client": "Sandbox Co", "slug": "sandbox", "stage": "full", "amount": 800.0, "mode": "TEST"},
])
# replies: one waiting on us (an address that must never reach Telegram), one we answered 2 days ago, one 50 days stale
w("replies.jsonl", [{"ts": ago(hours=1), "from": "owner@secret-prospect.com", "prospect": "owner@secret-prospect.com", "subject": "Re: your site", "key": "k1"},
                    {"ts": ago(days=3), "from": "chef@other-bistro.com", "prospect": "chef@other-bistro.com", "subject": "Re: menu page", "key": "k2"},
                    {"ts": ago(days=50), "from": "old@stale-ranch.com", "prospect": "old@stale-ranch.com", "subject": "Re: ranch", "key": "k3"}])
for slug, addr in (("secret-prospect-farm", "owner@secret-prospect.com"), ("other-bistro", "chef@other-bistro.com"), ("stale-ranch", "old@stale-ranch.com")):
    (cd / slug).mkdir(); (cd / slug / "outreach.md").write_text(f"# {slug}\n\nTo: {addr} · Subject: your site\n")
w("mx_cache.json", [])      # (overwritten below as a dict)
(sd / "mx_cache.json").write_text(json.dumps({d: {"operator": "google", "ts": NOW.isoformat()} for d in ("x-farm.com", "secret-prospect.com", "other-bistro.com")}))
# today's ledger: 3 demo sends (2 of them after this run started), 1 audit, 1 follow-up, 1 reply, 1 failure;
# a seed and yesterday's send never count
P = "owner@secret-prospect.com"
w("outreach_sent.jsonl", [
    {"ts": ago(days=3), "to": P, "mode": "cold", "tier": "audit", "mailbox": "hey", "sent": True},
    {"ts": ago(days=1), "to": "a@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "hey", "sent": True},
    {"ts": ago(hours=5), "to": "b@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "hey", "sent": True},
    {"ts": ago(hours=5), "to": "c@x-farm.com", "mode": "cold", "tier": "audit", "mailbox": "owner", "sent": True},
    {"ts": ago(hours=4), "to": "d@x-farm.com", "mode": "followup", "tier": None, "demo": True, "mailbox": "mailbox3", "sent": True},
    {"ts": ago(hours=3), "to": P, "mode": "reply", "tier": None, "mailbox": "hey", "sent": True},
    {"ts": ago(days=2), "to": "chef@other-bistro.com", "mode": "reply", "tier": None, "mailbox": "hey", "sent": True},
    {"ts": ago(days=49), "to": "old@stale-ranch.com", "mode": "reply", "tier": None, "mailbox": "hey", "sent": True},
    {"ts": ago(hours=3), "to": "seed@owner-owns.com", "mode": "seed", "mailbox": "hey", "sent": True},
    {"ts": ago(minutes=40), "to": "e@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "webdesign", "sent": True},
    {"ts": ago(minutes=30), "to": "f@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "hey", "sent": False, "error": "[Errno 104] Connection reset by peer"},
    {"ts": ago(minutes=20), "to": "g@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "owner", "sent": True},
])
(sd / "current_run.json").write_text(json.dumps({"name": "daily", "started": ago(hours=1)}))

COOL = "cap 2 until 2026-09-18T15:00Z — SMTP: 550 5.7.1 [203.0.113.9] Our system has detected a high probability of spam"
RAMP_STATUS = {"enabled": True, "cap": 60, "used_today": 48, "remaining": 12,
               "gate_rows": [{"gate": "soft_bounces", "status": "ok", "detail": "0 deferral(s)"},
                             {"gate": "bounces", "status": "HOLD", "detail": "8/250 sends in 7d hard-bounced (3.2% > 2.5%) → holding"},
                             {"gate": "reply_floor", "status": "ok", "detail": "29/100 aged sends read by a human — not judged yet"},
                             {"gate": "domain_cap", "status": "ok", "detail": "60/60"}],
               "mailboxes": [{"id": "hey", "gate_rows": [{"gate": "cooldown", "status": "ACTIVE", "detail": COOL},
                                                         {"gate": "relay", "status": "HOLD", "detail": "smtp.gmail.com answered a temporary 4xx 1 time(s) in 6h"}],
                              "blocked_providers": []},
                             {"id": "sales", "gate_rows": [{"gate": "cooldown", "status": "ACTIVE", "detail": COOL},
                                                           {"gate": "placement", "status": "PARTIAL", "detail": "IN SPAM at yahoo"}],
                              "blocked_providers": ["yahoo"]},
                             {"id": "webdesign", "gate_rows": [{"gate": "cooldown", "status": "ACTIVE", "detail": COOL},
                                                               {"gate": "placement", "status": "PARTIAL", "detail": "IN SPAM at yahoo"}],
                              "blocked_providers": ["yahoo"]}],
               "alerts": ["[hey] smtp.gmail.com says temporarily unavailable — resting 6h"]}
rs.ramp_status = lambda now=None: RAMP_STATUS
ramp.targeting_operators = lambda: ["google", "microsoft"]
ramp.by_provider = lambda resolve=False: {"google": {"sent": 400, "replied": 6}, "microsoft": {"sent": 141, "replied": 0},
                                          "yahoo": {"sent": 46, "replied": 0}, "unresolved (no MX lookup yet)": {"sent": 90, "replied": 0}}

text = rs.compose("fallback words", ["Demo shipped + emailed: Wakdepz Fupaggnp Services — https://wakdepz-fupaggnp.preview.youragency.com"],
                  ["873 potential businesses identified", "Rawvup Cmirr + MC Lee ready for outreach"],
                  ["Cojece Kernam — $800 quoted, waiting on her yes", "Cwvuw Gojzuj — page list due (chris@hillside-weaving.com)"],
                  [], "", now=NOW, steps=["Follow up with Chris for his page list"])
EXPECT = """📅 Sep 17, 2026

✅ Today's Results
• 5 outreach emails sent today (4 with a demo, 1 without · 4 cold · 1 follow-up)
• All 5 went to Google-run inboxes
• 1 reply to prospects sent today
• Replies this week: 1 of 7 prospects emailed (14.3%) — 0 positive (0.0 per 100)
• 2 sent in this run (owner 1, webdesign 1)
• 1 client paid — $875 collected
• Revenue this week: $475
• Recurring: $75/mo
• $600 in payment links out
• Demo shipped + emailed: Wakdepz Fupaggnp Services — https://wakdepz-fupaggnp.preview.youragency.com

💼 Client Follow-up — 6 pending
• Secret Prospect Farm — replied today, waiting on us
• Other Bistro — waiting on them, our reply 2d ago
• Reyes Fencing — $600 balance link out 2d
• Dana Hollis — paid $400, delivering
• Cojece Kernam — $800 quoted, waiting on her yes
• Cwvuw Gojzuj — page list due ([address])

📈 New Opportunities
• Queue: 0 demos built, checked and ready to send (target 60 — 60 short)
• 873 potential businesses identified
• Rawvup Cmirr + MC Lee ready for outreach

⚠️ Needs Attention
• Day closed at 48 of today's 60 sends — 12 unused
• 1 email delivery system error today (Connection reset by peer)
• 8 hard bounces this week — volume held, not growing
• Sending slowed to 2 per mailbox until Sep 18 8 AM PT (a mail server rejected an email as likely spam)
• The hey@ mailbox is resting a few hours — its mail host said 'temporarily unavailable'; the other mailboxes carry the day
• sales@ webdesign@ in spam at yahoo — those prospects are skipped
• Microsoft: 141 emails sent — no replies yet

🎯 Next Steps
• Follow up with Chris for his page list

⚠️ Overall: Outreach ran under today's target — 48 of 60 sent (bounces, a cool-down). No immediate manual intervention required."""
checks = {}
tz_ok = rs._local(NOW).hour == 16            # zoneinfo present (it is on the VPS); the PT checks need it
if not tz_ok:
    EXPECT = EXPECT.replace("Sep 18 8 AM PT", "Sep 18 3 PM PT")
checks["the full report, line for line, in the owner's template"] = text == EXPECT
if text != EXPECT:
    for i, (a, b) in enumerate(zip(text.splitlines() + [""] * 40, EXPECT.splitlines() + [""] * 40)):
        if a != b:
            print(f"  line {i}: got {a!r}\n          want {b!r}")
# the fold and the restated-count filter, on the fixture above (Other Bistro is a computed row here)
_fold_t = rs.compose("", [], [], ["Other Bistro — wants the menu page first", "Cojece Kernam — $800 quoted", "carole kenney: still deciding"], [], "", now=NOW)
_fold_sec = _fold_t.split("💼")[1].split("📈")[0]
_fold_rows = [x for x in _fold_sec.splitlines() if x.startswith("• ")]
_n_head = int(re.search(r"— (\d+) pending", _fold_sec).group(1))
checks["the count is the clients the section names, and a folded note adds no row"] = (
    _n_head == len([x for x in _fold_rows if "waiting on an answer" not in x])
    and sum("Other Bistro" in x for x in _fold_rows) == 1 and "· wants the menu page first" in _fold_sec
    and sum("Cojece Kernam" in x for x in _fold_rows) == 1)
(cd / "other-bistro" / "outreach.md").write_text("# other-bistro\n\nProspect: Marco Bianchi, chef@other-bistro.com (on their contact page)\n")
checks["contact_aliases reads the 'Prospect:' line — the name, never the address"] = rs.contact_aliases("other-bistro") == {"marco bianchi"}
_al_forms = {}
for _sep in (" — ", " · ", "; ", " | "):
    (cd / "other-bistro" / "outreach.md").write_text(f"# other-bistro\n\n**Prospect:** Marco Bianchi{_sep}chef@other-bistro.com\n")
    _al_forms[_sep] = rs.contact_aliases("other-bistro")
(cd / "other-bistro" / "outreach.md").write_text("# other-bistro\n\nProspect: Pam & Steve Ortega, chef@other-bistro.com\n")
checks["…whatever separates the name from the address ('—', '·', ';', '|', bold label), and 'Pam & Steve Ortega' gives each"] = (
    all(v == {"marco bianchi"} for v in _al_forms.values())
    and rs.contact_aliases("other-bistro") == {"pam and steve ortega", "pam ortega", "steve ortega"})
(cd / "other-bistro" / "outreach.md").write_text("# other-bistro\n\nProspect: Marco Bianchi, chef@other-bistro.com (on their contact page)\n")
_al_t = rs.compose("", [], [], ["Marco Bianchi — wants the menu page first"], [], "", now=NOW)
checks["…and a --pending in the contact's name joins the business's row in the report"] = (
    "Other Bistro — waiting on them, our reply 2d ago · wants the menu page first" in _al_t and "Marco Bianchi" not in _al_t)
(cd / "other-bistro" / "outreach.md").write_text("# other-bistro\n\nTo: chef@other-bistro.com · Subject: your site\n")
# an --update that only restates a computed send count is left out; anything else the run says stays
_up = rs.compose("", ["2 demo emails sent from the queue (hey 1, webdesign 1)", "Demo built + queued: Birch Heritage — https://rice.preview.youragency.com",
                      "57 follow-up threads marked do-not-nudge: their first nudge already promised it was the last",
                      "9 nudges sent to the Travel KS threads"], [], [], [], "", now=NOW)
checks["an --update restating a computed count ('2 demo emails sent…' beside '2 sent in this run') is left out"] = (
    "2 demo emails sent from the queue" not in _up and "• Demo built + queued: Birch Heritage" in _up)
checks["…a count the report does not compute stays (57 threads marked, 9 nudges when the ledger says otherwise)"] = (
    "• 57 follow-up threads marked do-not-nudge" in _up and "• 9 nudges sent to the Travel KS threads" in _up)
_up2 = rs.compose("", ["1 email sent to Cwvuw Gojzuj with his $800 quote — waiting on his yes",
                       "1 demo email sent: Birch Heritage Cottage — https://rice.preview.youragency.com", "2 emails sent."], [], [], [], "", now=NOW)
checks["…and brackets hold only a mailbox split: names, links or a quote in brackets keep the line"] = (
    not rs._restates("1 follow-up sent (Cwvuw Gojzuj, with his $800 quote — waiting on his yes)", {1})
    and not rs._restates("2 demo emails sent (Birch Heritage — https://rice.preview.youragency.com, Muwgpi — https://m.preview.youragency.com)", {2})
    and rs._restates("20 demo emails sent from the queue (hey 7, sales 7, webdesign 6)", {20})
    and rs._restates("8 nudges went out (hey@ 5 · sales@ 3)", {8}))
checks["only a bare count is dropped: a line with a name, a link or a quote stays even when its number is a computed one"] = (
    "• 1 email sent to Cwvuw Gojzuj with his $800 quote" in _up2 and "• 1 demo email sent: Birch Heritage Cottage" in _up2
    and "• 2 emails sent." not in _up2)
checks["RESTATED_RE: counted sends match, other numbers do not"] = (
    bool(rs.RESTATED_RE.match("20 demo emails sent from the queue")) and bool(rs.RESTATED_RE.match("8 nudges went out"))
    and bool(rs.RESTATED_RE.match("12 cold sends delivered")) and not rs.RESTATED_RE.match("57 follow-up threads marked do-not-nudge")
    and not rs.RESTATED_RE.match("715 websites pre-screened, 36 flagged") and not rs.RESTATED_RE.match("Demo shipped + emailed: X"))
# one mailbox in the run: no split in brackets
_one_mb = rs.sends(NOW, ago(minutes=25))
checks["'N sent in this run' names the mailboxes only when there is more than one"] = _one_mb["run"] == 1 and _one_mb["run_mb"] == {"owner": 1}
heads = ["✅ Today's Results", "💼 Client Follow-up", "📈 New Opportunities", "⚠️ Needs Attention", "🎯 Next Steps"]
lines = text.splitlines()
checks["six sections in order, each after a blank line, the Overall line last"] = (
    [next(h for h in heads if l.startswith(h)) for l in lines if any(l.startswith(h) for h in heads)] == heads
    and all(lines[i - 1] == "" for i, l in enumerate(lines) if any(l.startswith(h) for h in heads))
    and lines[-1].startswith(("✅ Overall", "⚠️ Overall", "🔥 Overall")) and lines[-2] == "")
checks["no prospect address anywhere — computed lines carry none, the mission's are masked"] = (
    "secret-prospect.com" not in text and "other-bistro.com" not in text and not rs.ADDR_RE.search(text))
checks["a thread quiet for 50 days is not pending"] = "Stale Ranch" not in text
# the 18:00 run finishing after 21:00 UTC is NOT the day's last run: its leftover goes to the queued 21:00 run
(sd / "current_run.json").write_text(json.dumps({"name": "daily", "started": ago(hours=4)}))      # started 19:00 UTC
mid = rs.compose("", [], [], [], [], "", now=NOW)
checks["a run that began before the last cron hour never declares the day closed"] = "• 12 email sends remaining under today's limit of 60" in mid and "Day closed" not in mid
(sd / "current_run.json").write_text(json.dumps({"name": "daily", "started": ago(hours=1)}))
# the last run can end after midnight UTC: still Thursday in California, still closed, and the ramp is asked about THURSDAY
late = rs.compose("", [], [], [], [], "", now=NOW + timedelta(hours=2))
checks["a report at 01:00 UTC (6 PM PT) is still Sep 17, closed, under target"] = late.startswith("📅 Sep 17, 2026") and "Day closed at 48 of today's 60 sends — 12 unused" in late
_saved_status = ramp.status
ramp.status = lambda today=None: {"cap": 1, "remaining": 1, "today": str(today)}
checks["ramp_status asks the ramp about the report's Pacific day, not the UTC date"] = REAL_RAMP_STATUS(NOW + timedelta(hours=2))["today"] == "2026-09-17"
ramp.status = _saved_status
# a client whose only link was voided is still a live conversation; a gmail prospect with no folder gets a domain, never an address
(sd / "payments_prepared.jsonl").open("a").write(json.dumps({"ts": ago(days=5), "client": "Void Co", "slug": "void-co", "stage": "full", "amount": "800", "mode": "LIVE", "link_id": "LV", "url": "https://buy.stripe.com/v"}) + "\n")
(sd / "payments_events.jsonl").open("a").write(json.dumps({"ts": ago(days=1), "event": "void", "link_id": "LV"}) + "\n")
(cd / "void-co").mkdir(); (cd / "void-co" / "outreach.md").write_text("To: pat@void-co.com\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(hours=2), "from": "pat@void-co.com", "prospect": "pat@void-co.com", "subject": "Re: site", "key": "kv"}) + "\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(hours=2), "from": "embercoffee@gmail.com", "prospect": "embercoffee@gmail.com", "subject": "Re: info", "key": "kc"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=6), "to": "embercoffee@gmail.com", "subject": "Re: contact5@example.com at the bottom of embercoffee.com", "mode": "cold", "mailbox": "hey", "sent": True}) + "\n")
vt = rs.compose("", [], [], [], [], "", now=NOW)
checks["a voided link does not hide the client's open thread"] = "• Void Co — replied today, waiting on us" in vt
checks["a gmail prospect with no folder is named by the domain the subject mentions — never the address in it"] = (
    "• embercoffee.com — replied today, waiting on us" in vt and not rs.ADDR_RE.search(vt))
checks["…and the pending count counts them (every client named: 4 threads, the link out, the delivery)"] = "💼 Client Follow-up — 6 pending" in vt
# before the day's last run: "remaining", and the Overall speaks of volume, not of a shortfall
noon = rs.compose("", [], [], [], [], "", now=NOW.replace(hour=18))
checks["at 18:00 UTC the budget is still 'remaining', not 'unused'"] = (
    "• 12 email sends remaining under today's limit of 60" in noon and "Day closed" not in noon
    and noon.endswith("⚠️ Overall: Outreach is running at reduced volume (bounces, a cool-down). No immediate manual intervention required."))
sat = rs.compose("", [], [], [], [], "", now=NOW + timedelta(days=2))
checks["Saturday is no sending day: no shortfall line, no under-target Overall"] = "Day closed" not in sat and "under today's target" not in sat
# deals: a close takes a thread out of the count; their next reply puts it back; the CLI names, never addresses
import deals
deals._now = lambda: NOW                                     # the CLI's clock is the fixture's
(sd / "deals.jsonl").write_text(json.dumps({"ts": ago(minutes=30), "address": P, "action": "closed", "why": "declined 2026-09-17"}) + "\n")
closed_t = rs.compose("", [], [], [], [], "", now=NOW)
checks["deals --close: the declined thread leaves the count (6 → 5 pending; its unanswered reply is the backlog line, not a client)"] = "💼 Client Follow-up — 5 pending" in closed_t and "Secret Prospect Farm" not in closed_t
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(minutes=5), "from": P, "prospect": P, "subject": "Re: your site", "key": "k4"}) + "\n")
reopened = rs.compose("", [], [], [], [], "", now=NOW)
checks["a new reply after a close reopens the deal by itself"] = "💼 Client Follow-up — 6 pending" in reopened and "• Secret Prospect Farm — replied today, waiting on us" in reopened
sys.argv = ["deals.py"]
_d = io.StringIO()
with contextlib.redirect_stdout(_d):
    rc_d = deals.main()
checks["deals.py lists the four open conversations by name (links out are the money's), no address"] = (
    rc_d == 0 and _d.getvalue().startswith("4 clients pending:") and "Other Bistro" in _d.getvalue() and "Void Co" in _d.getvalue()
    and "Secret Prospect Farm" in _d.getvalue() and "@" not in _d.getvalue())
checks["display names from slugs"] = (deals.display_name("the-barn-at-siamjubp-ounc") == "The Barn at Siamjubp Ounc" and deals.display_name("jb-flower-farm-llc") == "JB Flower Farm LLC"
                                      and deals.display_name("void-co") == "Void Co" and deals.display_name("st-james-bbq") == "St James BBQ")
checks["the cool-down that rides on every mailbox is said once; zero-reply buckets only for operators we still write to"] = (
    text.count("Sending slowed") == 1 and "Yahoo:" not in text and "Unresolved" not in text and "Google:" not in text)
checks["TEST-mode payment never counted"] = "Sandbox" not in text and "$1,675" not in text

# reply run: the run line counts replies; a stale marker falls back to --run
r_text = rs.compose("", [], [], [], [], "", title="web-design-agency replies", now=NOW)
checks["reply run: 'N replies sent in this run' (none since the marker here)"] = "• 0 replies sent in this run" in r_text
(sd / "current_run.json").write_text(json.dumps({"name": "daily", "started": ago(hours=9)}))
checks["a marker older than 8h is an earlier run's: the --run words stand in"] = (
    "• fallback words" in rs.compose("fallback words", [], [], [], [], "", now=NOW) and "sent in this run" not in rs.compose("x", [], [], [], [], "", now=NOW))
(sd / "current_run.json").unlink()
checks["no marker, no --run: no run line at all"] = "in this run" not in rs.compose("", [], [], [], [], "", now=NOW)
# the date line is the owner's Pacific day, and so is "today": at 6 PM Pacific (01:00 UTC next day) today's sends still count
if tz_ok:
    eve = rs.compose("", [], [], [], [], "", now=NOW + timedelta(hours=4))
    checks["8 PM Pacific (03:00 UTC Friday): still Sep 17, still 5 outreach emails today"] = eve.startswith("📅 Sep 17, 2026") and "• 5 outreach emails sent today" in eve
    morning = rs.compose("", [], [], [], [], "", now=NOW + timedelta(hours=19))
    checks["the next Pacific morning: a new day, nothing sent yet"] = morning.startswith("📅 Sep 18, 2026") and "• No outreach emails sent today yet" in morning
# every send carried a demo (a demo-tagged cold, a follow-up logged demo: true) → said in one phrase
w("outreach_sent.jsonl", [{"ts": ago(hours=2), "to": "a@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "hey", "sent": True},
                          {"ts": ago(hours=1), "to": "b@x-farm.com", "mode": "followup", "tier": None, "demo": True, "mailbox": "hey", "sent": True}])
checks["every send with a demo: 'every one with a demo · 1 cold · 1 follow-up'"] = (
    "• 2 outreach emails sent today (every one with a demo · 1 cold · 1 follow-up)" in rs.compose("", [], [], [], [], "", now=NOW))
w("outreach_sent.jsonl", [{"ts": ago(hours=2), "to": "a@x-farm.com", "mode": "cold", "tier": "demo", "mailbox": "hey", "sent": True}])
checks["one send: 'with a demo · 1 cold'"] = "• 1 outreach email sent today (with a demo · 1 cold)" in rs.compose("", [], [], [], [], "", now=NOW)
# more than six updates: the rest are counted, never dropped silently
many = rs.compose("", [f"update {i}" for i in range(9)], [], [], [], "", now=NOW)
checks["more than six updates: six shown, '+3 more in the pickup file'"] = "• update 5" in many and "update 6" not in many and "• +3 more in the pickup file" in many

# the gates in plain words, one at a time
G = rs.gate_line
checks["gate words: deferrals halved / opt-outs held / complaints stop / smtp failures / rejections / reply floor"] = (
    G("soft_bounces", "STEP-DOWN", "13 deferrals in 250 sends over 7d (5.2% > 5%) → cap halved") == ("13 emails deferred by receiving servers recently — volume halved", "deferrals")
    and G("opt_outs", "HOLD", "1 opt-out(s) in 7d → holding, follow-ups off this week") == ("1 opt-out this week — volume held, not growing, follow-ups paused", "opt-outs")
    and G("complaints", "STOP", "2 spam complaint(s) in 14d → floor, follow-ups off")[0] == "2 spam complaints in 14 days — sending at the floor, follow-ups paused"
    and G("complaints", "STEP-DOWN", "1 spam complaint in 7d → cap halved, follow-ups off")[0] == "A spam complaint this week — volume halved, follow-ups paused"
    and G("smtp_failures", "HOLD", "6/40 failed in 7d (>10%) → holding") == ("6 of 40 sends failed at the mail host this week — volume held", "send failures")
    and G("rejections", "WARN", "1 receiver(s) rejected us as spam in 48h (their own server) — …") == ("A receiver rejected an email as spam — logged, no slowdown", "")
    and G("reply_floor", "WARN", "0 human responses to the last 100 cold sends aged ≥7d — …") == ("No replies to the last 100 emails yet — the copy or targeting needs a look", "")
    and G("reply_floor", "HOLD", "0 human responses to the last 300 cold sends aged ≥7d → holding") == ("No replies to the last 300 emails — volume held until the copy or targeting changes", "no replies")
    and G("infra", "HOLD", "2 non-reputation SMTP failure(s) in 24h", "mailbox3")[0].startswith("The mailbox3@ mailbox could not send")
    and G("brand_new_gate", "HOLD", "something odd")[0] == "brand_new_gate HOLD: something odd")
checks["SMTP errors come out human: [Errno] text, the quoted 4xx text"] = (
    rs._plain_error("[Errno 104] Connection reset by peer") == "Connection reset by peer"
    and rs._plain_error("(454, b'4.7.0 Account is temporarily unavailable')") == "4.7.0 Account is temporarily unavailable"
    and "@" not in rs._plain_error("(550, b'5.1.1 <owner@secret-prospect.com>: no such user')"))

# a provider hold: everything stops until the owner reads the notice — the one time the report says 🔥
held = dict(RAMP_STATUS, gate_rows=[], mailboxes=[{"id": "hey", "gate_rows": [{"gate": "cooldown", "status": "ACTIVE",
            "detail": "cap 0 PROVIDER HOLD — clear with ramp.py --clear-cooldown — provider notice from abuse desk: account review"}], "blocked_providers": []}])
rs.ramp_status = lambda now=None: held
ph = rs.compose("", [], [], [], [], "", now=NOW)
checks["provider hold: said in Needs Attention, 🔥 Overall names the one command"] = (
    "• Sending stopped — the mail host sent a notice (see Overall)" in ph
    and ph.endswith("🔥 Overall: Sending is stopped until you read the mail host's notice, then run python3 agents/ramp.py --clear-cooldown"))
rs.ramp_status = lambda now=None: RAMP_STATUS
needs = rs.compose("", [], [], [], ["the att.net seed refuses SMTP"], "sign the Reyes contract (link in the pickup file)", now=NOW)
checks["--warn joins Needs Attention; --needs turns Overall into 🔥 Needs you"] = (
    "• the att.net seed refuses SMTP" in needs and needs.endswith("🔥 Overall: Needs you — sign the Reyes contract (link in the pickup file)"))
rs.ramp_status = lambda now=None: None
un = rs.compose("", [], [], [], [], "", now=NOW)
checks["ramp unreadable → says so, never crashes"] = (
    "• Could not read today's sending budget — check the run log" in un
    and un.endswith("⚠️ Overall: The sending budget could not be read — check the run log."))
long = [l for l in rs.compose("", ["y" * 900], [], [], [], "", now=NOW).splitlines() if l.startswith("• yyy")][0]
checks["a runaway line is trimmed with an ellipsis"] = len(long) < 410 and long.endswith("…")

# a deal we answered 8 days ago with no word since is "check-in due"; one check-in sent → counted; two → no longer due
(cd / "quiet-deal").mkdir(); (cd / "quiet-deal" / "outreach.md").write_text("To: pat@quiet-deal.com\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=10), "from": "pat@quiet-deal.com", "prospect": "pat@quiet-deal.com", "subject": "Re: site", "key": "kq"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=8), "to": "pat@quiet-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
qd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["a deal quiet for 8 days after our reply is 'check-in due' in the report"] = (
    qd["quiet-deal"]["check_in_due"] and "• Quiet Deal — waiting on them, our reply 8d ago — check-in due" in rs.compose("", [], [], [], [], "", now=NOW)
    and not qd["other-bistro"]["check_in_due"])
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=3), "to": "pat@quiet-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
qd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["after one check-in: counted, not due again until 4 more quiet days"] = qd["quiet-deal"]["check_ins"] == 1 and not qd["quiet-deal"]["check_in_due"] and "1 check-in sent" in qd["quiet-deal"]["status"]
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=9), "to": "pat@quiet-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=5), "to": "pat@quiet-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
qd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["two check-ins sent: never a third, however quiet"] = qd["quiet-deal"]["check_ins"] >= 2 and not qd["quiet-deal"]["check_in_due"]
# "we have a designer": a revisit date keeps a deal alive past the stale line and replaces the check-in with a dated one
(cd / "designer-deal").mkdir(); (cd / "designer-deal" / "outreach.md").write_text("To: lee@designer-deal.com\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=50), "from": "lee@designer-deal.com", "prospect": "lee@designer-deal.com", "subject": "Re: site", "key": "kd"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=49), "to": "lee@designer-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
checks["50 quiet days with no date: gone from the list"] = "designer-deal" not in {x["slug"] for x in deals.pending_clients(NOW)}
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": ago(days=48), "address": "lee@designer-deal.com", "action": "revisit", "on": (NOW + timedelta(days=20)).date().isoformat(), "why": "designer launch"}) + "\n")
dd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["a revisit date 20 days out: still pending, 'waiting on their designer — revisit <date> (20d)', nothing due"] = (
    dd["designer-deal"]["status"] == f"waiting on their designer — revisit {(NOW + timedelta(days=20)):%b %-d} (20d)" and not dd["designer-deal"]["check_in_due"])
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": ago(days=47), "address": "lee@designer-deal.com", "action": "revisit", "on": (NOW - timedelta(days=1)).date().isoformat(), "why": "moved up"}) + "\n")
dd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["the date came: 'revisit due' in the report, flagged for the mission"] = (
    dd["designer-deal"]["revisit_due"] and dd["designer-deal"]["check_in_due"]
    and f"• Designer Deal — revisit due since {(NOW - timedelta(days=1)):%b %-d} — check their site" in rs.compose("", [], [], [], [], "", now=NOW))
# our §2c reply-mode send on the date IS the revisit: the deal stops reading "revisit due" every run and waits for
# its next date (until 2026-11-08 four sends changed nothing — only a new mark did)
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(hours=3), "to": "lee@designer-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
dd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["a reply-mode send on/after the revisit date counts as the revisit: 'revisited <date> — set the next date', nothing due"] = (
    dd["designer-deal"]["status"].startswith(f"revisited {(NOW - timedelta(days=1)):%b %-d} — set the next date")
    and not dd["designer-deal"]["revisit_due"] and not dd["designer-deal"]["check_in_due"])
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": ago(hours=2), "address": "lee@designer-deal.com", "action": "revisit", "on": (NOW + timedelta(days=21)).date().isoformat(), "why": "still building"}) + "\n")
dd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["…and the next --revisit mark after that send restores 'waiting on their designer — revisit <date>'"] = (
    dd["designer-deal"]["status"] == f"waiting on their designer — revisit {(NOW + timedelta(days=21)):%b %-d} (21d)" and not dd["designer-deal"]["check_in_due"])
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(hours=1), "from": "lee@designer-deal.com", "prospect": "lee@designer-deal.com", "subject": "Re: site", "key": "kd2"}) + "\n")
dd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["their reply after the mark makes it a live conversation again"] = dd["designer-deal"]["status"] == "replied today, waiting on us" and not dd["designer-deal"]["revisit_on"]

# "wait for me": a hold mark keeps the check-in rule quiet until their date, then the normal check-in is due again
(cd / "hold-deal").mkdir(); (cd / "hold-deal" / "outreach.md").write_text("To: chris@hold-deal.com\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=12), "from": "chris@hold-deal.com", "prospect": "chris@hold-deal.com", "subject": "Re: page", "key": "kh"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=11), "to": "chris@hold-deal.com", "mode": "reply", "sent": True, "mailbox": "hey"}) + "\n")
hd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["without a mark, 11 quiet days after our reply is check-in due"] = hd["hold-deal"]["check_in_due"]
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": ago(days=10), "address": "chris@hold-deal.com", "action": "hold", "on": (NOW + timedelta(days=14)).date().isoformat(), "why": "hold till he sends his page list"}) + "\n")
hd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["a hold 14 days out: 'on hold at their request — back <date> (14d)', no check-in due, no revisit date"] = (
    hd["hold-deal"]["status"] == f"on hold at their request — back {(NOW + timedelta(days=14)):%b %-d} (14d)" and not hd["hold-deal"]["check_in_due"]
    and not hd["hold-deal"]["revisit_due"] and not hd["hold-deal"]["revisit_on"] and hd["hold-deal"]["hold_on"]
    and f"• Hold Deal — on hold at their request — back {(NOW + timedelta(days=14)):%b %-d} (14d)" in rs.compose("", [], [], [], [], "", now=NOW))
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": ago(days=9), "address": "chris@hold-deal.com", "action": "hold", "on": (NOW - timedelta(days=1)).date().isoformat(), "why": "moved up"}) + "\n")
hd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["the hold ended yesterday: 'hold ended <date> — waiting on them, our reply 11d ago — check-in due' (§2b, not a site revisit)"] = (
    hd["hold-deal"]["status"] == f"hold ended {(NOW - timedelta(days=1)):%b %-d} — waiting on them, our reply 11d ago — check-in due"
    and hd["hold-deal"]["check_in_due"] and not hd["hold-deal"]["revisit_due"])
# one business, two prospect addresses, a reply from each: ONE deal (keyed per address it was two — double-counted,
# listed twice, --close on one left the other open)
(cd / "two-door-farm").mkdir(); (cd / "two-door-farm" / "outreach.md").write_text("To: front@two-door-farm.com\nAlso: back@two-door-farm.com\n")
for a in ("front@two-door-farm.com", "back@two-door-farm.com"):
    (sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=6), "to": a, "mode": "cold", "sent": True, "mailbox": "hey"}) + "\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(hours=5), "from": "front@two-door-farm.com", "prospect": "front@two-door-farm.com", "subject": "Re: page", "key": "k2d1"}) + "\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(hours=4), "from": "back@two-door-farm.com", "prospect": "back@two-door-farm.com", "subject": "Re: page", "key": "k2d2"}) + "\n")
td = [x for x in deals.pending_clients(NOW) if x["slug"] == "two-door-farm"]
_g = rs.compose("", [], [], [], [], "", now=NOW)
checks["two addresses of one business that both answered are ONE pending deal, listed once, named by the address that wrote last"] = (
    len(td) == 1 and td[0]["address"] == "back@two-door-farm.com" and _g.count("• Two Door Farm — replied today, waiting on us") == 1)
(sd / "deals.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "address": "front@two-door-farm.com", "action": "closed", "why": "declined"}) + "\n")
checks["…and --close on either address closes the deal"] = not [x for x in deals.pending_clients(NOW) if x["slug"] == "two-door-farm"]
# reply intent (the owner, 2026-11-08: positives per 100 sends, not raw replies): the keyword guess, the mission's mark over it,
# the week's line in the report, and the link test's two arms
import check_replies as cr
import experiment as EX
checks["classify_intent: a price question, a yes, a change ask are positive"] = all(cr.classify_intent("Re", b) == "positive" for b in ("How much would this cost?", "Let's do it", "Love it — can you change the hours?", "yes please send the link"))
checks["classify_intent: a decline, already handled, a trust challenge, a removal are negative"] = all(cr.classify_intent("Re", b) == "negative" for b in ("No thank you, we already have a designer.", "Who is this???", "Not interested, please remove me", "We're all set"))
checks["classify_intent: unclear or mixed is neutral"] = cr.classify_intent("Re", "ok") == "neutral" and cr.classify_intent("Re", "We have a guy but how much is it?") == "neutral"
# (2026-11-08 review) negated interest is a decline — the first cut read "not really interested" as POSITIVE
checks["classify_intent: negated interest anywhere in the clause is negative"] = all(cr.classify_intent("Re", b) == "negative" for b in (
    "not really interested", "Not currently interested", "No longer interested", "wouldn't be interested", "we aren't interested", "We weren't interested", "No interest", "I would not be interested",
    "we aren’t interested", "I wouldn’t be interested", "Interested? Not really", "Interested? No.", "I won't ever be interested"))
checks["classify_intent: 'but interested' is interest; a curly-quote 'let’s do it' too"] = all(cr.classify_intent("Re", b) == "positive" for b in (
    "Not sure yet but interested", "not sure about the price but interested", "Let’s do it", "What’s the cost?"))
checks["classify_intent: 'send it', a bare yes (with or without a full stop), a feature or fee question are positive; a family member doing it, a fresh redo, 'spam?', a bare no are negative"] = (
    all(cr.classify_intent("Re", b) == "positive" for b in ("Sure, send it", "Yes", "Yes.", "Yes!", "Sure.", "Does it work on phones?", "Is there a monthly fee?", "Yeah let's talk", "Very interested — call me"))
    and all(cr.classify_intent("Re", b) == "negative" for b in ("Our nephew does it", "We just redid our site", "Is this spam?", "Nope", "No.", "Nope.", "No!")))
checks["classify_intent: OUR subject never feeds the guess while they wrote something (an offer-arm subject must not make every answer positive)"] = (
    cr.classify_intent("Re: a first page for Blue Oak — want the link?", "ok") == "neutral" and cr.classify_intent("Re: Interested in a page for Blue Oak?", "no thanks") == "negative"
    and cr.classify_intent("Re: yes please send it", "") == "positive")
w("replies.jsonl", [{"ts": ago(hours=1), "from": "owner@secret-prospect.com", "prospect": "owner@secret-prospect.com", "subject": "Re: your site", "key": "k1", "unquoted": "How much would this cost?"},
                    {"ts": ago(days=3), "from": "chef@other-bistro.com", "prospect": "chef@other-bistro.com", "subject": "Re: menu page", "key": "k2", "unquoted": "ok"},
                    {"ts": ago(days=2), "from": "a@x-farm.com", "prospect": "a@x-farm.com", "subject": "Re", "key": "k4", "unquoted": "No thanks, we have a guy", "opted_out": False}])
_ov0 = cr.intent_overrides()
checks["intent_of: the stored text is read when no mark exists"] = cr.intent_of({"prospect": "owner@secret-prospect.com", "unquoted": "How much would this cost?"}, _ov0) == "positive"
cr.mark_intent("chef@other-bistro.com", "positive", "asked for the menu page to be finished")
checks["--intent: the mission's mark wins over the keyword guess"] = cr.intent_of({"prospect": "chef@other-bistro.com", "unquoted": "ok"}) == "positive"
checks["intent_of: an opt-out is negative even after a positive mark on the address (a later STOP never reads positive)"] = cr.intent_of(
    {"prospect": "chef@other-bistro.com", "from": "chef@other-bistro.com", "opted_out": True, "intent": "negative", "unquoted": "STOP"}) == "negative"
checks["intent_of: the intent logged at scan time is read when no mark exists"] = cr.intent_of({"prospect": "nobody@nowhere.test", "intent": "negative", "unquoted": ""}, _ov0) == "negative"
w("outreach_sent.jsonl", [{"ts": ago(days=4), "to": "owner@secret-prospect.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "variant": "offer", "slug": "secret-prospect-farm"},
                          {"ts": ago(days=4), "to": "chef@other-bistro.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "variant": "link"},
                          {"ts": ago(days=4), "to": "a@x-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "variant": "link"},
                          {"ts": ago(days=3), "to": "quiet@x-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "variant": "offer"},
                          {"ts": ago(days=2), "to": "a@x-farm.com", "mode": "followup", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "nudge": 1},
                          {"ts": ago(days=20), "to": "old@x-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True}])
_ps = EX.positives(NOW, days=7)["all"]
checks["positives: 4 addresses written to this week, 3 replied, 2 positive (the mark counts), 1 negative"] = (_ps["sends"], _ps["replied"], _ps["positive"], _ps["negative"]) == (4, 3, 2, 1)
_lt = EX.link_test()
checks["link test read-out: per arm sends / replied / positive"] = (_lt["arms"]["offer"]["sends"], _lt["arms"]["offer"]["replied"], _lt["arms"]["offer"]["positive"], _lt["arms"]["link"]["sends"], _lt["arms"]["link"]["replied"], _lt["arms"]["link"]["positive"]) == (2, 1, 1, 2, 2, 1) and "too early" in _lt["verdict"]
_st = EX.nudges()
checks["replies by step: a reply after the nudge is credited to nudge 1, the others to the cold email"] = _st["nudge1"]["sends"] == 1 and _st["nudge1"]["replied"] == 1 and _st["cold"]["replied"] == 2
LX.EXP["enabled"] = True                   # the arms line shows only while the test runs
_g = rs.compose("", [], [], [], [], "", now=NOW)
LX.EXP["enabled"] = False
checks["the report carries the week's positives per 100 prospects emailed and the link test's arms"] = (
    "• Replies this week: 3 of 4 prospects emailed (75.0%) — 2 positive (50.0 per 100)" in _g
    and "• Link test: link arm 2 sent · 2 replied · 1 positive | offer arm 2 sent · 1 replied · 1 positive — too early" in _g)
# (2026-11-08 review) one conversation is several reply rows: a prospect counts once per touch, and opt-outs are read by step
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=1), "from": "a@x-farm.com", "prospect": "a@x-farm.com", "subject": "Re", "key": "k5", "unquoted": "ok then"}) + "\n"
                                       + json.dumps({"ts": ago(days=1, hours=1), "from": "a@x-farm.com", "prospect": "a@x-farm.com", "subject": "Re", "key": "k6", "unquoted": "thanks"}) + "\n"
                                       + json.dumps({"ts": ago(days=4), "from": "stop@y-farm.com", "prospect": "stop@y-farm.com", "subject": "Re", "key": "k7", "unquoted": "STOP", "opted_out": True, "intent": "negative"}) + "\n")
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=5), "to": "stop@y-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True}) + "\n")
_st2 = EX.nudges()
checks["replies by step: three answers after one nudge are ONE reply to it, and an opt-out shows under the touch it followed"] = (
    _st2["nudge1"]["replied"] == 1 and _st2["nudge1"]["opted_out"] == 0 and _st2["cold"]["replied"] == 3 and _st2["cold"]["opted_out"] == 1 and _st2["cold"]["reply_pct"] <= 100.0)
# a human-confirmed opt-out (holds.jsonl, no flag on the reply row) counts once, under the touch they last answered;
# a flagged row plus a later nudge and reply still counts once (2026-11-08 review)
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=9), "to": "held@z-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True}) + "\n"
                                             + json.dumps({"ts": ago(days=3), "to": "held@z-farm.com", "mode": "followup", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "nudge": 1}) + "\n"
                                             + json.dumps({"ts": ago(days=8), "to": "twice@z-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True}) + "\n"
                                             + json.dumps({"ts": ago(days=4), "to": "twice@z-farm.com", "mode": "followup", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True, "nudge": 1}) + "\n")
(sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=2), "from": "held@z-farm.com", "prospect": "held@z-farm.com", "subject": "Re", "key": "k8", "unquoted": "please no more"}) + "\n"
                                       + json.dumps({"ts": ago(days=6), "from": "twice@z-farm.com", "prospect": "twice@z-farm.com", "subject": "Re", "key": "k9", "unquoted": "STOP", "opted_out": True}) + "\n"
                                       + json.dumps({"ts": ago(days=2), "from": "twice@z-farm.com", "prospect": "twice@z-farm.com", "subject": "Re", "key": "k10", "unquoted": "actually how much?"}) + "\n")
(sd / "holds.jsonl").open("a").write(json.dumps({"ts": ago(days=1), "address": "held@z-farm.com", "action": "optout"}) + "\n")
_st3 = EX.nudges()
checks["replies by step: a confirmed opt-out with no row flag counts once under the touch last answered; a flagged row counts once even with a later reply to a nudge"] = (
    _st3["nudge1"]["opted_out"] == 1 and _st3["cold"]["opted_out"] == 2 and _st3["nudge1"]["opted_out"] + _st3["cold"]["opted_out"] + _st3["nudge2"]["opted_out"] == 3)
# paid is credited whether or not the prospect ever replied by email (some pay off the link)
_old_paid, _old_idx = EX._paid_slugs, EX._slug_index
EX._paid_slugs, EX._slug_index = (lambda: {"quiet-farm"}), (lambda: {"quiet@x-farm.com": "quiet-farm"})
checks["positives: a paid prospect who never replied still counts as paid"] = EX.positives(NOW, days=7)["all"]["paid"] == 1
EX._paid_slugs, EX._slug_index = _old_paid, _old_idx
ramp.OUT["send_window_utc"]["weekdays"] = [0, 1, 2, 3]            # the live week (the owner, 2026-11-08: no Friday sends)
_fri = datetime(2026, 11, 13, 18, 0, tzinfo=timezone.utc)
checks["a non-sending day prints no 'sends remaining' line"] = (
    "email sends remaining under today's limit" not in rs.compose("", [], [], [], [], "", now=_fri)
    and rs._sending_day(NOW) and not rs._sending_day(_fri))
ramp.OUT["send_window_utc"]["weekdays"] = [0, 1, 2, 3, 4]
# the Google line turns into warnings when a send went outside the list or to an unconfirmed host
ramp.targeting_operators = lambda: ["google"]
(sd / "mx_cache.json").write_text(json.dumps({"x-farm.com": {"operator": "google"}, "msbiz.com": {"operator": "microsoft"}}))
w("outreach_sent.jsonl", [{"ts": ago(hours=2), "to": "a@x-farm.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True},
                          {"ts": ago(hours=2), "to": "b@msbiz.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True},
                          {"ts": ago(hours=1), "to": "c@never-looked.com", "mode": "cold", "tier": "demo", "demo": True, "mailbox": "hey", "sent": True}])
g = rs.compose("", [], [], [], [], "", now=NOW)
checks["a send outside the targeting list and one to an unconfirmed host are flagged, and no 'All … went' line"] = (
    "• 1 of today's 3 sends went to inbox outside the targeting list (microsoft 1) — the rail should have refused them; read the run log" in g
    and "• 1 of today's 3 sends went to inbox whose mail host was never confirmed — the rail refuses these since 2026-10-29; read the run log" in g
    and "went to Google-run" not in g)
ramp.targeting_operators = lambda: ["google", "microsoft"]
(sd / "mx_cache.json").write_text(json.dumps({d: {"operator": "google", "ts": NOW.isoformat()} for d in ("x-farm.com", "secret-prospect.com", "other-bistro.com")}))
# quiet day, empty state: the same six sections, honest defaults
rs.ramp_status = lambda now=None: {"enabled": True, "cap": 8, "used_today": 0, "remaining": 8, "gate_rows": [], "mailboxes": [], "alerts": []}
ramp.targeting_operators = lambda: ["google"]
ramp.by_provider = lambda resolve=False: {}
shutil.rmtree(sd); sd.mkdir()
quiet = rs.compose("", [], [], [], [], "", now=NOW)
checks["quiet day: honest defaults in every section, ✅ Overall in the owner's words"] = quiet == """📅 Sep 17, 2026

✅ Today's Results
• No outreach emails sent today yet
• No payments yet
• Revenue this week: $0

💼 Client Follow-up
• No client conversations open right now

📈 New Opportunities
• Queue: 0 demos built, checked and ready to send (target 60 — 60 short)

⚠️ Needs Attention
• Day closed at 0 of today's 8 sends — 8 unused

🎯 Next Steps
• Continue contacting qualified business leads

⚠️ Overall: Outreach ran under today's target — 0 of 8 sent. No immediate manual intervention required."""
checks["the same quiet state at 18:00 UTC: '8 remaining', ✅ Overall in the owner's words"] = (
    "• 8 email sends remaining under today's limit of 8" in rs.compose("", [], [], [], [], "", now=NOW.replace(hour=18))
    and rs.compose("", [], [], [], [], "", now=NOW.replace(hour=18)).endswith("✅ Overall: Outreach is running. No immediate manual intervention required."))
rs.ramp_status = lambda now=None: {"enabled": True, "cap": 8, "used_today": 8, "remaining": 0, "gate_rows": [], "mailboxes": [], "alerts": []}
checks["a closed day with every send used says so in Today's Results"] = "• Today's full budget used: 8 of 8 sends" in rs.compose("", [], [], [], [], "", now=NOW)
rs.ramp_status = lambda now=None: {"enabled": True, "cap": 8, "used_today": 0, "remaining": 8, "gate_rows": [], "mailboxes": [], "alerts": []}

# --preview prints and sends nothing; without it the text goes through notify.send under the template's title
SENT = []
sys.modules["notify"] = types.SimpleNamespace(send=lambda title, text: SENT.append((title, text)) or True)
sys.argv = ["run_summary.py", "--run", "one send", "--preview"]
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc = rs.main()
checks["--preview: printed under '🤖 WEB DESIGN AGENCY — RUN REPORT', nothing sent, rc 0"] = (
    rc == 0 and _b.getvalue().startswith("🤖 WEB DESIGN AGENCY — RUN REPORT\n📅 ") and SENT == [])
sys.argv = ["run_summary.py", "--update", "a", "--update", "b", "--next", "lead one", "--opportunity", "lead two",
            "--pending", "p1", "--pending", "p2", "--step", "s1", "--step", "s2", "--title", "web-design-agency replies"]
with contextlib.redirect_stdout(io.StringIO()):
    rc = rs.main()
body = SENT[0][1] if SENT else ""
checks["sent through notify as the REPLY REPORT; every list flag repeats, in order; --next still works"] = (
    rc == 0 and len(SENT) == 1 and SENT[0][0] == "WEB DESIGN AGENCY — REPLY REPORT"
    and "• a\n• b\n" in body and "• lead one\n• lead two\n" in body and "• p1\n• p2\n" in body and "• s1\n• s2\n" in body)
checks["header: any title → its name upper-cased, RUN / REPLY / PROSPECTING REPORT"] = (
    rs.header("web-design-agency") == "WEB DESIGN AGENCY — RUN REPORT" and rs.header("web-design-agency replies") == "WEB DESIGN AGENCY — REPLY REPORT"
    and rs.header("web-design-agency prospecting") == "WEB DESIGN AGENCY — PROSPECTING REPORT" and rs.header("") == "WEB DESIGN AGENCY — RUN REPORT")
# a queued demo shows in New Opportunities, and the queue reads the same folders deals does
(cd / "queued-farm").mkdir(); (cd / "queued-farm" / "index.html").write_text('<img src="img/a.jpg" alt="their stand">'); (cd / "queued-farm" / "email-1.txt").write_text("body " * 30 + "https://queued-farm.preview.youragency.com")
(cd / "queued-farm" / "ready.json").write_text(json.dumps({"slug": "queued-farm", "to": "q@queued-farm.com", "url": "https://queued-farm.preview.youragency.com",
    "subject": "s", "body_file": str(cd / "queued-farm" / "email-1.txt"), "queued_at": ago(hours=3)}))
checks["a queued demo is counted in New Opportunities"] = "• Queue: 1 demo built, checked and ready to send (target 60 — 59 short)" in rs.compose("", [], [], [], [], "", now=NOW)
(cd / "queued-farm" / "ready.json").unlink()

# money: a prepared link that was never real money (a live-key test) is voided by client name and vanishes
w("payments_prepared.jsonl", [
    {"ts": ago(days=2), "client": "Reyes Fencing", "slug": "reyes-fencing", "stage": "balance", "amount": "600", "mode": "LIVE", "link_id": "L4", "url": "https://buy.stripe.com/d"},
    {"ts": ago(days=3), "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "balance", "amount": "400", "mode": "LIVE", "link_id": "L2", "url": "https://buy.stripe.com/b"},
    {"ts": ago(days=43), "client": "Live Key Test", "slug": "live-key-test", "stage": "full", "amount": "1200", "mode": "LIVE", "link_id": "L9", "url": "https://buy.stripe.com/z"}])
w("payments_events.jsonl", [
    {"ts": ago(days=2), "paid_at": ago(days=2), "event": "paid", "link_id": "L2", "client": "Dana Hollis", "slug": "hollis-organic-farm", "stage": "balance", "amount": 400.0, "mode": "LIVE"}])
import check_payments as cp
before = rs.money_lines(NOW)
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    rc_v = cp.mark("live key test", "void")
    rc_v2 = cp.mark("Live Key Test", "void")      # nothing unpaid left by that name
    rc_v3 = cp.mark("L2", "void")                 # paid — refused
after = rs.money_lines(NOW)
checks["--void by client name: out of the links-out total and Client Follow-up; a paid link cannot be voided; twice = nothing left"] = (
    rc_v == 0 and "VOIDED L9" in _b.getvalue() and before[0]["out"] == 1800 and after[0]["out"] == 600
    and any("Live Key Test" in c and "--void if never real" in c for c in before[1])
    and not any("Live Key Test" in c for c in after[1]) and rc_v2 == 1 and rc_v3 == 1 and "PAID" in _b.getvalue()
    and "L9" not in {b["link_id"] for b in cp.balance_links()})
# a voided link stays watched: money paid on it is reported as such, never silently delivered on
(sd / "payments_events.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "paid_at": NOW.isoformat(), "event": "paid", "link_id": "L9",
    "client": "Live Key Test", "slug": "live-key-test", "stage": "full", "amount": 1200.0, "mode": "LIVE", "voided": True}) + "\n")
checks["paid on a VOIDED link is named as such in Client Follow-up"] = any("Live Key Test" in c and "VOIDED" in c for c in rs.money_lines(NOW)[1])
# pay when live: a site up on our hosting with nothing paid and no link yet is a Client Follow-up line of its own
w("launches.jsonl", [{"ts": ago(days=3), "slug": "orchard-row", "event": "deployed", "domain": "orchardrow.com", "business": "Orchard Row"},
                     {"ts": ago(days=9), "slug": "gone-farm", "event": "deployed", "domain": "gonefarm.com", "business": "Gone Farm"},
                     {"ts": ago(days=1), "slug": "gone-farm", "event": "released", "domain": "gonefarm.com"}])
_ml = rs.money_lines(NOW)[1]
checks["Client Follow-up names a site up and unpaid with no link yet (and how long), never a released one"] = (
    any("Orchard Row" in c and "nothing paid, no link yet" in c and "3d since deploy" in c for c in _ml)
    and not any("Gone Farm" in c for c in _ml) and not any("@" in c for c in _ml))
(sd / "launches.jsonl").write_text("")
# a link whose domain was released for non-payment is closed: not money out, not "--void if never real"
_pp_saved = (sd / "payments_prepared.jsonl").read_text(); _pe_saved = (sd / "payments_events.jsonl").read_text()
with (sd / "payments_prepared.jsonl").open("a") as _f:
    _f.write(json.dumps({"ts": ago(days=25), "client": "Rel Farm", "slug": "rel-farm", "stage": "full", "amount": "800", "mode": "LIVE",
                         "link_id": "L_rel", "url": "https://buy.stripe.com/r", "after_live": True}) + "\n")
_out_open = rs.money_lines(NOW)[0]["out"]
with (sd / "payments_events.jsonl").open("a") as _f:
    _f.write(json.dumps({"ts": ago(days=1), "event": "released", "link_id": "L_rel", "slug": "rel-farm"}) + "\n")
_m_rel, _c_rel = rs.money_lines(NOW)
checks["a released link is closed: out of money out and out of Client Follow-up"] = (
    _m_rel["out"] == _out_open - 800 and not any("Rel Farm" in c for c in _c_rel))
(sd / "payments_prepared.jsonl").write_text(_pp_saved); (sd / "payments_events.jsonl").write_text(_pe_saved)
import prepare_payment as pp
checks["prepare_payment: a voided link no longer blocks a fresh one for that client"] = pp.existing_links("live-key-test") == []
(sd / "payments_prepared.jsonl").write_text("")
(sd / "payments_prepared.jsonl").open("a").write(json.dumps({"ts": ago(days=1), "client": "Care Only", "slug": "care-only",
    "stage": "care", "amount": "75", "mode": "LIVE", "link_id": "L11", "url": "https://buy.stripe.com/r"}) + "\n")
checks["only a care link out: counted as a link, never as dollars out"] = "• 1 payment link out" in rs.compose("", [], [], [], [], "", now=NOW)

# ── 2026-11-12: "Client Follow-up — 10 pending" over 13 rows, Tdu Bborpupr Farm listed twice ──────────────────────
_rows = ["Tdu Bborpupr Farm — on hold at their request — back Nov 16 (4d)", "Rosa's Kitchen — on hold at their request — back Nov 13 (1d)",
         "Dana Hollis — paid $400, delivering", "The Juniper Apple — waiting on their designer — revisit Nov 30 (18d)"]
_notes = ["Tdu Bborpupr Farm — talking to his partner, back Nov 16", "Cwvuw Gojzuj — waiting on his page list (hold to Nov 30)",
          "Dana Hollis — change list still coming; monthly care starts after it", "Rosas Kitchen: back Nov 13",
          "Juniper Apple — waiting on their designer", "Hollis — a different Hollis entirely", "cwvuw gojzuj — page list due Friday"]
_f_rows, _f_extra = rs.fold_pending(_rows, _notes)
checks["a --pending about a client already listed is folded into that row (Tdu Bborpupr Farm once, with the run's note)"] = (
    _f_rows[0] == "Tdu Bborpupr Farm — on hold at their request — back Nov 16 (4d) · talking to his partner, back Nov 16"
    and sum("Tdu Bborpupr" in x for x in _f_rows + _f_extra) == 1)
checks["…a delivery row takes the note too; apostrophes, 'the' and a colon do not hide the name; a note it already says adds nothing"] = (
    _f_rows[2] == "Dana Hollis — paid $400, delivering · change list still coming; monthly care starts after it"
    and _f_rows[1] == "Rosa's Kitchen — on hold at their request — back Nov 13 (1d)"         # 'back Nov 13' is already there
    and _f_rows[3] == "The Juniper Apple — waiting on their designer — revisit Nov 30 (18d)")      # the note says nothing new: unchanged
checks["…one shared word is not the same client, and the same new client twice is one row with both notes"] = (
    _f_extra == ["Cwvuw Gojzuj — waiting on his page list (hold to Nov 30) · page list due Friday", "Hollis — a different Hollis entirely"])
# review 2026-11-12: nothing the mission writes is ever dropped — only a NAME folds one line into another
_st_rows, _st_extra = rs.fold_pending([], ["On hold — Rosas Kitchen until Nov 13", "On hold — Hillside Weaving Studio until Nov 30",
                                           "Waiting: Cwvuw Gojzuj page list", "Waiting: Cojece Kernam yes on the $800 quote",
                                           "Nov 16: Tdu Bborpupr Farm back", "Nov 16: TS Sugar Cakes back",
                                           "[address] — asked for a call", "[address] — wants prices"])
checks["status-, date- and address-led notes each stay their own row (none folded, none lost)"] = _st_rows == [] and len(_st_extra) == 8
_ns_rows, _ns_extra = rs.fold_pending(["Tdu Bborpupr Farm — replied today, waiting on us", "Cwvuw Gojzuj — replied today, waiting on us"],
                                      ["Tdu Bborpupr Farm is talking to his partner, back Nov 16", "Cwvuw Gojzuj, waiting on his page list before quoting",
                                       "Tdu Bborpupr Farm"])
checks["a note with no dash keeps its words: the whole line, or the part after 'Name, ' / 'Name (', joins the row"] = (
    _ns_rows == ["Tdu Bborpupr Farm — replied today, waiting on us · Tdu Bborpupr Farm is talking to his partner, back Nov 16",
                 "Cwvuw Gojzuj — replied today, waiting on us · waiting on his page list before quoting"] and _ns_extra == [])
_sq_rows, _sq_extra = rs.fold_pending(["Thesiamjubpcuvzescompany — waiting on them, our reply 2d ago", "TS Sugar Cakes — on hold at their request"],
                                      ["The Siamjubp Cuvzes Co. — both check-ins sent, theirs now", "T.S. Sugar Cakes — back Nov 16"])
checks["a deals.py spelling and the mission's are one client ('Thesiamjubpcuvzescompany' / 'The Siamjubp Cuvzes Co.', 'TS' / 'T.S.')"] = (
    _sq_extra == [] and _sq_rows[0].endswith("· both check-ins sent, theirs now") and _sq_rows[1].endswith("· back Nov 16"))
_al_rows, _al_extra = rs.fold_pending(["Hillside Weaving Studio — on hold at their request — back Nov 30 (18d)"],
                                      ["Cwvuw Gojzuj — waiting on his page list (hold to Nov 30)"], [{"cwvuw gojzuj"}])
# re-review 2026-11-12 (98fe27d): digit-led names, domains, accents, one-word names
_d_rows, _d_extra = rs.fold_pending(["218 Honey — replied today, waiting on us", "5th Stdeah Bar — waiting on them"],
                                    ["218 Honey — wants the wholesale page first", "5th Stdeah Bar: menu first", "500 Ruoz Farms — quoted $800",
                                     "500 Ruoz Farms — back Nov 16", "16 Nov: call back", "11-16: ok"])
checks["a client whose name starts with a number folds (218 Honey, 5th Stdeah Bar); a date never does ('16 Nov:', '11-16:')"] = (
    _d_rows == ["218 Honey — replied today, waiting on us · wants the wholesale page first", "5th Stdeah Bar — waiting on them · menu first"]
    and _d_extra == ["500 Ruoz Farms — quoted $800 · back Nov 16", "16 Nov: call back", "11-16: ok"])
checks["a deals.py domain row and the business name are one client (embercoffee.com / Ember Coffee)"] = (
    rs.fold_pending(["embercoffee.com — replied today, waiting on us"], ["Ember Coffee — wants the menu page first"])
    == (["embercoffee.com — replied today, waiting on us · wants the menu page first"], []))
checks["accents fold and a one-word client takes a dash-less note that starts with its name"] = (
    rs.fold_pending(["Panaderia Lupita — replied today, waiting on us", "Muwgpi — replied today, waiting on us"],
                    ["Panadería Lupita — quiere la página del menú primero", "Muwgpi wants the lunch menu on the home page"])
    == (["Panaderia Lupita — replied today, waiting on us · quiere la página del menú primero",
         "Muwgpi — replied today, waiting on us · Muwgpi wants the lunch menu on the home page"], []))
checks["the contact's own name (an alias from outreach.md) folds into the business row"] = (
    _al_extra == [] and _al_rows[0].endswith("· waiting on his page list (hold to Nov 30)"))
checks["_same_client: word-for-word prefix of two words or more, never a single word"] = (
    rs._same_client("tdu bborpupr", "tdu bborpupr farm") and not rs._same_client("hollis", "hollis organic farm")
    and not rs._same_client("dana hollis", "hollis organic farm") and not rs._same_client("", "x"))
# 2026-11-12 16:00: "38 with a demo, 2 without" — the 2 were the link test's OFFER arm (demo built, the link offered)
w("outreach_sent.jsonl", [
    {"ts": ago(hours=3), "to": "a1@x-farm.com", "mode": "cold", "demo": True, "variant": "link", "mailbox": "hey", "sent": True},
    {"ts": ago(hours=3), "to": "a2@x-farm.com", "mode": "cold", "demo": True, "mailbox": "hey", "sent": True},
    {"ts": ago(hours=2), "to": "a3@x-farm.com", "mode": "cold", "demo": False, "variant": "offer", "mailbox": "sales", "sent": True},
    {"ts": ago(hours=2), "to": "a4@x-farm.com", "mode": "cold", "demo": False, "variant": "offer", "mailbox": "sales", "sent": True}])
_off = rs.compose("", [], [], [], [], "", now=NOW)
checks["offer-arm sends read as offered in the link test, not as sent without a demo"] = (
    "• 4 outreach emails sent today (2 with a demo, 2 offering it in the link test · 4 cold)" in _off)
w("outreach_sent.jsonl", [{"ts": ago(hours=2), "to": f"n{i}@x-farm.com", "mode": "followup", "demo": False, "mailbox": "hey", "sent": True} for i in range(3)])
checks["a day with no demo at all says what the sends were without: '3 without a demo'"] = (
    "• 3 outreach emails sent today (3 without a demo · 3 follow-ups)" in rs.compose("", [], [], [], [], "", now=NOW))
w("outreach_sent.jsonl", [
    {"ts": ago(hours=3), "to": "a1@x-farm.com", "mode": "cold", "demo": True, "variant": "link", "mailbox": "hey", "sent": True},
    {"ts": ago(hours=3), "to": "a2@x-farm.com", "mode": "cold", "demo": True, "mailbox": "hey", "sent": True},
    {"ts": ago(hours=2), "to": "a3@x-farm.com", "mode": "cold", "demo": False, "variant": "offer", "mailbox": "sales", "sent": True},
    {"ts": ago(hours=2), "to": "a4@x-farm.com", "mode": "cold", "demo": False, "variant": "offer", "mailbox": "sales", "sent": True}])
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(hours=1), "to": "a5@x-farm.com", "mode": "cold", "demo": False,
                                                          "mailbox": "hey", "sent": True}) + "\n")
checks["…and a send that really carried no demo is still named as one"] = (
    "• 5 outreach emails sent today (2 with a demo, 2 offering it in the link test, 1 without · 5 cold)" in rs.compose("", [], [], [], [], "", now=NOW))
# ── who to call (2026-11-17: 10 of 11 quotes stalled by email alone; the report said "nothing needs you") ─────────
import deals as _D
_D._now = lambda: NOW
for _f in ("replies.jsonl", "outreach_sent.jsonl", "deals.jsonl", "payments_prepared.jsonl", "payments_events.jsonl"):
    (sd / _f).write_text("")
def _deal(slug, addr, replied_days, our_days=(), thread="", phone=""):
    (cd / slug).mkdir(exist_ok=True)
    (cd / slug / "outreach.md").write_text(f"# {slug}\n\nTo: {addr}\n")
    (cd / slug / "thread.md").write_text(thread)
    if phone:
        (cd / slug / "demo.json").write_text(json.dumps({"name": slug, "sections": [{"type": "story"}, {"type": "visit", "phone": phone}]}))
    (sd / "replies.jsonl").open("a").write(json.dumps({"ts": ago(days=replied_days), "from": addr, "prospect": addr, "subject": "Re: site", "key": slug}) + "\n")
    for d in our_days:
        (sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=d), "to": addr, "mode": "reply", "mailbox": "hey", "sent": True}) + "\n")
Q = "## our reply\nThe page as you saw it is $800, once.\n"
_deal("quoted-quiet", "a@quoted-quiet.com", 8, (7, 2), Q, "(812) 555-0142")           # answered, one check-in, quiet 2d
_deal("quoted-spent", "b@quoted-spent.com", 20, (19, 14, 9), Q)                        # both check-ins sent
_deal("quoted-cold", "c@quoted-cold.com", 62, (62,), "They asked the price; we said $1,200 for four pages.")  # past the 45-day line
_deal("quoted-held", "d@quoted-held.com", 5, (5,), Q, "(605) 555-0101")                # asked us to wait
_deal("quoted-ours", "e@quoted-ours.com", 0, (), Q)                                    # their reply is waiting on US
_deal("not-quoted", "f@not-quoted.com", 6, (5,), "They said the page looks nice. Their pies are $12.")
_deal("has-designer", "g@has-designer.com", 6, (5,), Q)
(sd / "deals.jsonl").write_text(
    json.dumps({"ts": ago(days=4), "address": "d@quoted-held.com", "action": "hold", "on": (NOW + timedelta(days=5)).date().isoformat(), "why": "back after the fair"}) + "\n"
    + json.dumps({"ts": ago(days=4), "address": "g@has-designer.com", "action": "revisit", "on": (NOW + timedelta(days=9)).date().isoformat(), "why": "their designer"}) + "\n")
_calls = rs.call_list(NOW)
_names = [c["name"] for c in _calls]
checks["call list: a quote on the table, the next word theirs, not on hold — the never-followed-up one FIRST, then those a call can still reach, then the spent"] = (
    _names == ["Quoted Cold", "Quoted Quiet", "Quoted Spent"] and _calls[1]["phone"] == "(812) 555-0142" and _calls[2]["phone"] == "")
(cd / "quoted-cold" / "outreach.md").write_text("# quoted-cold\n\nTo: c@quoted-cold.com\nStudio 916-555-0199 (their contact page), founded 2003, ZIP 95814.\n")
checks["…a folder with no spec gives the number our notes recorded — a phone, never a year, a ZIP or an address"] = (
    rs.call_list(NOW)[0]["phone"] == "916-555-0199" and not rs.PHONE_RE.search("since 2003, ZIP 95814-1234, v1.202.555.0100x")
    and rs.PHONE_RE.search("call (530) 555-0142 today").group(0) == "(530) 555-0142")
checks["…each says why email is done: one check-in sent / both sent, the machine will not write again / never followed up"] = (
    _calls[1]["why"] == "quiet 2d, 1 check-in sent" and "both check-ins sent, quiet 9d — the machine will not write again" == _calls[2]["why"]
    and _calls[0]["why"] == "quiet 62d and never followed up")
checks["…not: a hold they asked for, a reply waiting on us, 'we have a designer', a thread with no price in it"] = (
    not {"Quoted Held", "Quoted Ours", "Has Designer", "Not Quoted"} & set(_names))
_ct = rs.compose("", [], [], [], [], "", now=NOW)
checks["the report names them under Needs Attention and the Overall line asks for the calls"] = (
    "• 📞 Call Quoted Quiet (812) 555-0142 — quoted, quiet 2d, 1 check-in sent" in _ct
    and "• 📞 Call Quoted Cold 916-555-0199 — quoted, quiet 62d and never followed up" in _ct
    and _ct.splitlines()[-1].endswith(" 3 quoted deals need a call from you — email has done what it can.")
    and "No immediate manual intervention required" not in _ct and not rs.ADDR_RE.search(_ct))
_rsave = rs.ramp_status
rs.ramp_status = lambda now=None: {"enabled": True, "cap": 60, "used_today": 60, "remaining": 0, "gate_rows": [], "mailboxes": []}
checks["…on a clean, full day the line reads '📞 Overall: Outreach is running. 3 quoted deals need a call from you'"] = (
    rs.compose("", [], [], [], [], "", now=NOW).splitlines()[-1]
    == "📞 Overall: Outreach is running. 3 quoted deals need a call from you — email has done what it can.")
rs.ramp_status = _rsave
(sd / "deals.jsonl").write_text(
    json.dumps({"ts": ago(days=4), "address": "d@quoted-held.com", "action": "hold", "on": (NOW - timedelta(days=1)).date().isoformat(), "why": "back"}) + "\n"
    + json.dumps({"ts": ago(days=4), "address": "g@has-designer.com", "action": "revisit", "on": (NOW + timedelta(days=9)).date().isoformat(), "why": "their designer"}) + "\n")
checks["a hold that has ended puts the deal on the call list"] = "Quoted Held" in [c["name"] for c in rs.call_list(NOW)]
_o = io.StringIO()
sys.argv = ["run_summary.py", "--calls"]
rs._now = lambda: NOW
with contextlib.redirect_stdout(_o):
    _rc = rs.main()
checks["--calls prints the lines for the pickup file and CALLS=n, sends nothing, no address"] = (
    _rc == 0 and "📞 Call Quoted Held (605) 555-0101 — quoted, quiet 5d" in _o.getvalue() and "CALLS=4" in _o.getvalue()
    and not rs.ADDR_RE.search(_o.getvalue()))
checks["QUOTE_RE: a tier price is a quote; their own $12 pies and a bare year are not"] = (
    all(rs.QUOTE_RE.search(x) for x in ("$800", "$ 800", "$1,200", "$2000", "is $3,500 for")) and not any(rs.QUOTE_RE.search(x) for x in ("$12", "$75/mo", "$99", "800 dollars", "since 1972")))
# pay when live (2026-11-18): a yes is deployed BEFORE any payment link exists and stays linkless until the site
# works on their domain. While it is in delivery it is the launch's business — never "check-in due", never a call
_deal("in-delivery", "h@in-delivery.com", 8, (7, 2), Q, "(530) 555-0177")
checks["pay when live: before any deploy, a quoted quiet deal is still a call"] = "In Delivery" in [c["name"] for c in rs.call_list(NOW)]
(sd / "launches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
    {"ts": ago(days=6), "slug": "in-delivery", "event": "deployed", "project": "in-delivery-site", "domain": "in-delivery.com"},
    {"ts": ago(days=6), "slug": "in-delivery", "event": "attached", "project": "in-delivery-site", "domain": "in-delivery.com"})))
_pd = {x["slug"]: x for x in deals.pending_clients(NOW)}
checks["pay when live: once its site is on their domain (no link yet) it is not a pending deal, never 'check-in due', never a call"] = (
    "in-delivery" not in _pd and "In Delivery" not in [c["name"] for c in rs.call_list(NOW)] and "quoted-quiet" in _pd)
(sd / "launches.jsonl").write_text(json.dumps({"ts": ago(days=6), "slug": "in-delivery", "event": "deployed",
                                               "project": "in-delivery-site"}) + "\n")
checks["…deployed with NO domain yet (waiting on them to buy one) it stays a deal: no launch row follows it up, so a quiet one is a call"] = (
    "in-delivery" in {x["slug"] for x in deals.pending_clients(NOW)} and "In Delivery" in [c["name"] for c in rs.call_list(NOW)])
(sd / "launches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
    {"ts": ago(days=9), "slug": "in-delivery", "event": "attached", "domain": "in-delivery.com"},
    {"ts": ago(days=1), "slug": "in-delivery", "event": "released", "domain": "in-delivery.com"})))
checks["…and a launch that ended (released) does not hide the deal either"] = "in-delivery" in {x["slug"] for x in deals.pending_clients(NOW)}
# …even with its after-live link on file: a released link is dead, like a voided one
_pp0 = (sd / "payments_prepared.jsonl").read_text() if (sd / "payments_prepared.jsonl").exists() else ""
_pe0 = (sd / "payments_events.jsonl").read_text() if (sd / "payments_events.jsonl").exists() else ""
with (sd / "payments_prepared.jsonl").open("a") as _f:
    _f.write(json.dumps({"ts": ago(days=20), "client": "In Delivery", "slug": "in-delivery", "stage": "full", "amount": "800",
                         "mode": "LIVE", "link_id": "L_indel", "url": "https://buy.stripe.com/i", "after_live": True}) + "\n")
checks["…an open after-live link keeps the deal off the list (the money side follows it)"] = (
    "in-delivery" not in {x["slug"] for x in deals.pending_clients(NOW)})
with (sd / "payments_events.jsonl").open("a") as _f:
    _f.write(json.dumps({"ts": ago(days=1), "event": "released", "link_id": "L_indel", "slug": "in-delivery"}) + "\n")
checks["…a released client who writes back is a deal again, even with the released link on file"] = (
    "in-delivery" in {x["slug"] for x in deals.pending_clients(NOW)})
with (sd / "payments_events.jsonl").open("a") as _f:
    _f.write(json.dumps({"ts": NOW.isoformat(), "paid_at": NOW.isoformat(), "event": "paid", "link_id": "L_indel", "slug": "in-delivery",
                         "client": "In Delivery", "stage": "full", "amount": 800.0, "mode": "LIVE", "released": True}) + "\n")
checks["paid on a RELEASED link: Client Follow-up says nothing is delivered until the owner decides, never 'delivering'"] = any(
    "In Delivery" in c and "RELEASED" in c and "delivering" not in c for c in rs.money_lines(NOW)[1])
(sd / "payments_prepared.jsonl").write_text(_pp0); (sd / "payments_events.jsonl").write_text(_pe0)
(sd / "launches.jsonl").write_text(json.dumps({"ts": ago(days=6), "slug": "in-delivery", "event": "planned",
                                               "domain": "in-delivery.com"}) + "\n")
checks["…a launch only planned (never deployed) does not hide the deal"] = "in-delivery" in {x["slug"] for x in deals.pending_clients(NOW)}
(sd / "launches.jsonl").write_text("")
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
