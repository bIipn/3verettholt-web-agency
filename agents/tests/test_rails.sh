#!/usr/bin/env bash
# Rail tests for the new reply engine — isolated state dir, no SMTP, all dry-run.
set -u
cd "$(dirname "$0")/../.."
export CLAWBOT_STATE_DIR="$(mktemp -d)"
rm -rf "$CLAWBOT_STATE_DIR"; mkdir -p "$CLAWBOT_STATE_DIR"
# one mailbox (hey@) on a scratch config: the rails are the subject here, not the live
# three-mailbox Workspace roster (a real --send refuses while CLAWBOT_CONFIG is set)
BASE_CFG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" <<'PYCFG'
import sys, yaml
c = yaml.safe_load(open("agents/config.yaml"))
c["outreach"]["cold_outreach"] = True   # these rails send cold; the live switch is off since 2026-12-08 (§ cold switch)
c["outreach"]["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name",
                               "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"}]
c["outreach"]["seed"]["enabled"] = True   # §18 exercises --seed itself; the live config has the probe OFF since 2026-10-04
# the rails below send plain cold bodies; the live "every cold email carries a demo" rail has its own section (§20)
c["outreach"]["tiers"] = {"demo_share": 0.5, "audit_first": True}
# the schedule and the link test these sections were written under (the live Mon–Thu 14/16/18 window is test_ramp.sh §LW;
# the link test's arms are §LT below)
c["outreach"]["send_window_utc"] = {"weekdays": [0, 1, 2, 3, 4], "start_hour": 15, "end_hour": 23}
c["outreach"]["ramp"]["run_hours_utc"] = [15, 18, 21]
c["outreach"]["follow_up"]["max_followups"] = 1
c["outreach"].setdefault("experiments", {}).setdefault("link_in_first", {})["enabled"] = False
yaml.safe_dump(c, open(sys.argv[1], "w"))
# the live state, for the one case that proves the sender refuses --seed on its own
import copy
off = copy.deepcopy(c); off["outreach"]["seed"]["enabled"] = False
yaml.safe_dump(off, open(sys.argv[1] + ".off", "w"))
# the targeting rail (the owner 2026-10-28, google only) has its own section; the base carries no rail
tgt = copy.deepcopy(c); tgt["outreach"]["targeting"] = {"operators": ["google"]}
yaml.safe_dump(tgt, open(sys.argv[1] + ".tgt", "w"))
c["outreach"]["targeting"] = {"operators": []}
yaml.safe_dump(c, open(sys.argv[1], "w"))
PYCFG
export CLAWBOT_CONFIG="$BASE_CFG"
export RAMP_NOW=2026-09-17T16:05:00+00:00   # Thursday, inside the send window — deterministic
P=0; F=0
t() { # t <name> <expected-grep> <inverse(0/1)> -- cmd...
  local name="$1" want="$2" inv="$3"; shift 3; shift # skip --
  local out; out="$("$@" 2>&1)"
  if [[ "$inv" == 1 ]]; then
    if ! grep -q "$want" <<<"$out"; then echo "PASS: $name"; P=$((P+1)); else echo "FAIL: $name — found unwanted '$want'"; echo "$out" | head -6; F=$((F+1)); fi
  else
    if grep -q "$want" <<<"$out"; then echo "PASS: $name"; P=$((P+1)); else echo "FAIL: $name — missing '$want'"; echo "$out" | head -8; F=$((F+1)); fi
  fi
}

# 1. cold dry-run passes rails, prints footer + dry-run notice
t "cold dry-run works" "DRY-RUN" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi there"
t "cold footer has address" "Springfield, ST 00000" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
# the signature block (the owner, 2026-11-18): name / "Text or call <phone>" / the P.O. Box / the opt-out line —
# text first, because calls from numbers he does not know go to voicemail
t "cold footer has the P.O. Box" "123 Main St, Springfield, ST 00000" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
t "cold footer: text or call, text first" "^Text or call 555-010-0199$" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
t "cold footer keeps the STOP line" "^Reply STOP and I won't email you again.$" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
t "cold footer drops the mass-mail line" "You received this because" 1 -- python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
FOOT_BLOCK() { python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi" | grep -A4 '^—$' | tr '\n' '|'; }
t "cold footer order: name / phone / address / opt-out" "^—|Your Name|Text or call 555-010-0199|123 Main St, Springfield, ST 00000|Reply STOP" 0 -- FOOT_BLOCK
NOPHONE_CFG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" "$NOPHONE_CFG" <<'PYNP'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["phone"] = ""
yaml.safe_dump(c, open(sys.argv[2], "w"))
PYNP
t "no phone set: the line is left out cleanly" "Text or call" 1 -- env CLAWBOT_CONFIG="$NOPHONE_CFG" python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
NOPHONE_BLOCK() { CLAWBOT_CONFIG="$NOPHONE_CFG" python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi" | grep -A2 '^—$' | tr '\n' '|'; }
t "…name then address, no blank line between" "^—|Your Name|123 Main St, Springfield, ST 00000|" 0 -- NOPHONE_BLOCK

# 2. reply mode refused when the address never replied
t "reply refused for non-replier" "never replied to us" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "hey"

# seed: a real cold send + an inbound reply
cat > "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" <<'EOF'
{"ts": "2026-08-18T20:00:00+00:00", "epoch": 1787421600.0, "to": "owner@testwinery.com", "subject": "A new website for Test Winery", "mode": "cold", "message_id": "<orig-123@youragency.com>", "sent": true}
EOF
cat > "$CLAWBOT_STATE_DIR/replies.jsonl" <<'EOF'
{"ts": "2026-08-19T01:00:00+00:00", "key": "owner@testwinery.com|<their-456@mail.com>", "from": "owner@testwinery.com", "subject": "Re: A new website for Test Winery", "opted_out": false, "message_id": "<their-456@mail.com>", "date": "Tue, 18 Aug 2026 18:00:00 -0700", "body": "This looks great, how much would it cost?"}
EOF

# 3. cold follow-up to a replier refused, pointed at --reply
t "cold to replier refused" "answer the .*--reply" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "checking in" --body "bump"
# 4. cold dedup still refuses a second cold send (dedup message also fine)
t "cold dedup refuses" "REFUSED" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "checking in" --body "bump"

# 5. reply mode now allowed: threads, subject auto-Re:, both mids in output
t "reply dry-run allowed" "DRY-RUN" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "It's \$900 all-in."
t "reply auto subject" "Subject: Re: A new website for Test Winery" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"
t "reply threads on inbound mid" "In-Reply-To <their-456@mail.com>" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"
t "reply footer conversational" "reply STOP" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"
REPLY_BLOCK() { python3 agents/send_email.py --reply --to owner@testwinery.com --body "x" | grep -A4 '^—$' | tr '\n' '|'; }
t "reply footer: name / text or call / P.O. Box / the reply opt-out" "^—|Your Name|Text or call 555-010-0199|123 Main St, Springfield, ST 00000|If you'd rather not hear from me again, just reply STOP.|" 0 -- REPLY_BLOCK

# 6. pending: the reply is pending until a reply-mode send is logged after it
t "pending count 1" "^1$" 0 -- python3 agents/check_replies.py --pending --count
echo '{"ts": "2026-08-19T02:00:00+00:00", "epoch": 1787443200.0, "to": "owner@testwinery.com", "subject": "Re: A new website for Test Winery", "mode": "reply", "message_id": "<our-789@youragency.com>", "in_reply_to": "<their-456@mail.com>", "sent": true}' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "pending count 0 after answer" "^0$" 0 -- python3 agents/check_replies.py --pending --count

# 7. opt-out: hard refusal in BOTH modes
cat >> "$CLAWBOT_STATE_DIR/replies.jsonl" <<'EOF'
{"ts": "2026-08-19T03:00:00+00:00", "key": "angry@diner.com|<x@y>", "from": "angry@diner.com", "subject": "STOP", "opted_out": true, "message_id": "<x@y>", "date": "", "body": "unsubscribe"}
EOF
t "optout refused cold" "opted out" 0 -- python3 agents/send_email.py --to angry@diner.com --subject "hi" --body "hi"
t "optout refused reply" "opted out" 0 -- python3 agents/send_email.py --reply --to angry@diner.com --body "hi"
t "optout never pending" "^0$" 0 -- python3 agents/check_replies.py --pending --count

# 8. caps are separate: 5 cold today blocks cold but NOT reply
for i in 1 2 3 4 5; do
  echo "{\"ts\": \"$RAMP_NOW\", \"epoch\": 1.0, \"to\": \"p$i@x.com\", \"subject\": \"s\", \"mode\": \"cold\", \"message_id\": \"<c$i@x>\", \"sent\": true}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
done
t "cold cap reached" "daily cold budget reached" 0 -- python3 agents/send_email.py --to new@biz.com --subject "s" --body "b"
t "reply unaffected by cold cap" "daily cold budget" 1 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"

# 10. test hooks can never widen production: a real --send refuses under a temp
#     state dir and under the RAMP_NOW test clock (before SMTP is ever touched)
t "real send refused: temp state dir" "CLAWBOT_STATE_DIR points at a temp dir" 0 -- python3 agents/send_email.py --to fresh@biz.com --subject "s" --body "b" --send
t "real send refused: RAMP_NOW set" "RAMP_NOW (test clock) is set" 0 -- env RAMP_NOW=2026-12-01T16:05:00+00:00 python3 agents/send_email.py --to fresh@biz.com --subject "s" --body "b" --send

# 11. send window: cold/follow-up only on weekday business hours (UTC); replies any time
t "window: Saturday cold refused" "outside the send window" 0 -- env RAMP_NOW=2026-09-19T16:05:00+00:00 python3 agents/send_email.py --to w1@biz.com --subject "s" --body "b"
t "window: 03:00 UTC cold refused" "outside the send window" 0 -- env RAMP_NOW=2026-09-17T03:00:00+00:00 python3 agents/send_email.py --to w1@biz.com --subject "s" --body "b"
t "window: 03:00 UTC reply allowed" "outside the send window" 1 -- env RAMP_NOW=2026-09-17T03:00:00+00:00 python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"
t "window: FORCE_HOURS=1 (human) allows" "outside the send window" 1 -- env RAMP_NOW=2026-09-17T03:00:00+00:00 FORCE_HOURS=1 python3 agents/send_email.py --to w1@biz.com --subject "s" --body "b"

# 12. content uniqueness (cold only, 14d): same subject or same opener refused
rm -f "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
NOWTS="$RAMP_NOW"
NOWEP="$(python3 -c 'from datetime import datetime; import os; print(datetime.fromisoformat(os.environ["RAMP_NOW"]).timestamp())')"
echo "{\"ts\": \"$NOWTS\", \"epoch\": $(python3 -c "print($NOWEP-86400)"), \"to\": \"u1@x.com\", \"subject\": \"A new website for Blue Oak Cafe\", \"mode\": \"cold\", \"message_id\": \"<u1@x>\", \"sent\": true, \"body_hash\": \"$(python3 -c 'import sys; sys.path.insert(0,"agents"); import send_email as s; print(s._body_hash("Hi Maria, I rebuilt your homepage around the patio photos."))')\"}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "unique: same subject refused" "subject already used" 0 -- python3 agents/send_email.py --to u2@x.com --subject "a new website for blue oak cafe" --body "Different opener entirely for a different owner."
t "unique: same opener refused" "opening 200 chars identical" 0 -- python3 agents/send_email.py --to u2@x.com --subject "Something else" --body "Hi Maria, I rebuilt your homepage around the patio photos."
t "unique: fresh subject+opener allowed" "DRY-RUN" 0 -- python3 agents/send_email.py --to u2@x.com --subject "Something else" --body "Hi Tom, your menu page is the star now."
t "unique: does not apply to replies" "already used" 1 -- python3 agents/send_email.py --reply --to owner@testwinery.com --subject "A new website for Blue Oak Cafe" --body "Hi Maria, I rebuilt your homepage around the patio photos."

# 13. List-Unsubscribe header on cold, not on replies
t "List-Unsubscribe on cold" "List-Unsubscribe: <mailto:hey@youragency.com?subject=STOP>" 0 -- python3 agents/send_email.py --to u3@x.com --subject "Hey there" --body "Hi Sam, quick one."
t "no List-Unsubscribe on reply" "List-Unsubscribe" 1 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"

# 14. hourly rail across all modes: 6 sends in the last 60 min → refuse cold AND reply
for i in 1 2 3 4 5 6; do
  echo "{\"ts\": \"$NOWTS\", \"epoch\": $(python3 -c "print($NOWEP-600-$i)"), \"to\": \"hr$i@x.com\", \"subject\": \"s$i\", \"mode\": \"cold\", \"message_id\": \"<h$i@x>\", \"sent\": true}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
done
t "hourly rail refuses cold" "hourly rail: 6 sends in the last 60 min" 0 -- python3 agents/send_email.py --to u4@x.com --subject "Hi" --body "Hi Sam, quick one."
t "hourly rail refuses reply too" "hourly rail" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"

# 15. reply per-address cap: 3 replies to one person today → 4th refused
rm -f "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
for i in 1 2 3; do
  echo "{\"ts\": \"$NOWTS\", \"epoch\": 1.0, \"to\": \"owner@testwinery.com\", \"subject\": \"Re\", \"mode\": \"reply\", \"message_id\": \"<rp$i@x>\", \"sent\": true}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
done
t "reply per-address cap" "reply_per_address_daily reached" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"

# 16. held address refused in every mode; --held lists it; human clears it
echo '{"ts": "2026-08-19T04:00:00+00:00", "address": "owner@testwinery.com", "action": "hold", "reason": "test"}' >> "$CLAWBOT_STATE_DIR/holds.jsonl"
t "held refused reply" "is HELD" 0 -- python3 agents/send_email.py --reply --to owner@testwinery.com --body "x"
t "held refused cold" "is HELD" 0 -- python3 agents/send_email.py --to owner@testwinery.com --subject "s" --body "b"
t "held count 1" "^1$" 0 -- python3 agents/check_replies.py --held --count
t "held not pending" "^0$" 0 -- python3 agents/check_replies.py --pending --count
t "clear-hold" "hold cleared" 0 -- python3 agents/check_replies.py --clear-hold owner@testwinery.com
t "held count 0 after clear" "^0$" 0 -- python3 agents/check_replies.py --held --count

# 17. tiers: detected from a demo link, or explicit
t "tier demo detected from link" "tier demo" 0 -- python3 agents/send_email.py --to t1@x.com --subject "Your page" --body "I built you this: https://blue-oak-preview.vercel.app — take a look."
t "tier demo detected from first-party link" "tier demo" 0 -- python3 agents/send_email.py --to t1@x.com --subject "Your page" --body "Preview: https://blue-oak.preview.youragency.com"
t "tier audit when no link" "tier audit" 0 -- python3 agents/send_email.py --to t1@x.com --subject "Your page" --body "Your site's certificate expired on Aug 13."
t "tier explicit wins" "tier audit" 0 -- python3 agents/send_email.py --tier audit --to t1@x.com --subject "Your page" --body "https://x-preview.vercel.app"

# 18. seed mode: no dedup, no budget, still the footer + hourly rail; never with --reply; ONLY to SEED_INBOXES
export SEED_INBOXES="owner@testwinery.com|imap.gmail.com|pw"
t "seed mode dry-run" "SEED (placement probe)" 0 -- python3 agents/send_email.py --seed --to owner@testwinery.com --subject "A quick look" --body "seed body ref: seed-hey-1"
t "seed keeps CAN-SPAM footer" "123 Main St, Springfield, ST 00000" 0 -- python3 agents/send_email.py --seed --to owner@testwinery.com --subject "A quick look" --body "x"
t "seed ignores dedup/budget" "REFUSED" 1 -- python3 agents/send_email.py --seed --to owner@testwinery.com --subject "A quick look" --body "x"
t "seed+reply refused" "cannot be combined" 0 -- python3 agents/send_email.py --seed --reply --to owner@testwinery.com --body "x"
t "seed to a non-seed address refused" "not in SEED_INBOXES" 0 -- env -u SEED_INBOXES python3 agents/send_email.py --seed --to owner@testwinery.com --subject "A quick look" --body "x"
t "seed to a SEED_INBOXES address allowed" "SEED (placement probe)" 0 -- env SEED_INBOXES="me@gmail.com|imap.gmail.com|pw" python3 agents/send_email.py --seed --to me@gmail.com --subject "A quick look" --body "x"
t "seed refused by the SENDER while the probe is off (the rail is here, not in the callers)" "seed probes are OFF (outreach.seed.enabled: false" 0 -- env CLAWBOT_CONFIG="$BASE_CFG.off" SEED_INBOXES="me@gmail.com|imap.gmail.com|pw" python3 agents/send_email.py --seed --to me@gmail.com --subject "A quick look" --body "x"
t "…and nothing else about it is printed as if it would go" "SEED (placement probe)" 1 -- env CLAWBOT_CONFIG="$BASE_CFG.off" SEED_INBOXES="me@gmail.com|imap.gmail.com|pw" python3 agents/send_email.py --seed --to me@gmail.com --subject "A quick look" --body "x"
t "unknown --from on a reply refused" "no such mailbox" 0 -- python3 agents/send_email.py --reply --from nope --to owner@testwinery.com --body "x"

# 19. targeting: cold sends and follow-ups go only to the operators that answer (google); replies never blocked
rm -f "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" "$CLAWBOT_STATE_DIR/holds.jsonl" "$CLAWBOT_STATE_DIR/replies.jsonl"
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"goodfarm.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-10-01T00:00:00+00:00"},
 "msbiz.com": {"mx": ["msbiz-com.mail.protection.outlook.com"], "operator": "microsoft", "ts": "2026-10-01T00:00:00+00:00"}}
JSON
TG="env CLAWBOT_CONFIG=$BASE_CFG.tgt"
t "targeting: a Google-run prospect goes" "DRY-RUN" 0 -- $TG python3 agents/send_email.py --to owner@goodfarm.com --subject "Your site" --body "Hi Pat, quick one."
t "targeting: a Microsoft-run prospect is refused, by name" "targeting: owner@msbiz.com is on microsoft; cold sends go only to google" 0 -- $TG python3 agents/send_email.py --to owner@msbiz.com --subject "Your site" --body "Hi Pat, quick one."
t "targeting: a consumer Yahoo address is refused without a lookup" "targeting: joe@att.net is on yahoo" 0 -- $TG python3 agents/send_email.py --to joe@att.net --subject "Your site" --body "Hi Joe, quick one."
t "targeting: a gmail.com owner is Google" "DRY-RUN" 0 -- $TG python3 agents/send_email.py --to joe@gmail.com --subject "Your site" --body "Hi Joe, quick one."
t "targeting: an operator nobody has looked up is allowed on a dry run, with the warning" "targeting: who runs this address's mail is not known yet — the real send looks it up" 0 -- $TG python3 agents/send_email.py --to owner@never-seen.com --subject "Your site" --body "Hi Sam, quick one."
t "targeting: …and not refused" "DRY-RUN" 0 -- $TG python3 agents/send_email.py --to owner@never-seen.com --subject "Your site" --body "Hi Sam, quick one."
cat > "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" <<'EOF'
{"ts": "2026-08-20T20:00:00+00:00", "epoch": 1787421600.0, "to": "owner@msbiz.com", "subject": "A new website for MS Biz", "mode": "cold", "message_id": "<ms-1@youragency.com>", "sent": true}
EOF
echo '{"ts": "2026-08-21T04:00:00+00:00", "key": "owner@msbiz.com|<ms-r1>", "from": "owner@msbiz.com", "prospect": "owner@msbiz.com", "subject": "Re: A new website for MS Biz", "opted_out": false, "message_id": "<ms-r1>", "body": "how much?"}' >> "$CLAWBOT_STATE_DIR/replies.jsonl"
t "targeting: a REPLY to a Microsoft-run prospect who wrote to us is never blocked" "targeting:" 1 -- $TG python3 agents/send_email.py --reply --to owner@msbiz.com --body "Hi — it is \$800."
t "targeting: …and goes" "DRY-RUN" 0 -- $TG python3 agents/send_email.py --reply --to owner@msbiz.com --body "Hi — it is \$800."
t "targeting: a follow-up to a Microsoft-run thread is refused (one more note into a bucket that never answers)" "targeting: owner@msbiz.com is on microsoft" 0 -- $TG python3 agents/send_email.py --followup --to owner@msbiz.com --body "x"
t "targeting: an empty list is no rail (the base config)" "targeting:" 1 -- python3 agents/send_email.py --to owner@msbiz.com --subject "Your site" --body "Hi Pat, quick one."
# a REAL send looks the operator up and refuses one public DNS could not name — Google only means confirmed
# Google (2026-10-29). Called at the preflight level: the CLI refuses real sends under the test hooks first.
python3 - "$CLAWBOT_STATE_DIR/mx_cache.json" <<'PYMX'
import json, sys
p = sys.argv[1]; c = json.load(open(p)); c["dns-down.example"] = {"mx": None, "operator": "unresolved", "ts": "2026-10-29T00:00:00+00:00"}
json.dump(c, open(p, "w"))
PYMX
STRICT_PY='import sys; sys.path.insert(0, "agents"); import verify_mailbox, lib.dns
verify_mailbox.own_deliverable = lambda a, probe_now=False: {"verdict": "ACCEPTED"}   # no network in a test: our own
verify_mailbox.probe = lambda a: {"verdict": "ACCEPTED", "address": a}               # mailbox, their mailbox and
lib.dns.domain_accepts_mail = lambda d: True                                           # their domain all answer
import send_email as S
for to in sys.argv[1:]:
    rs = S.preflight(to, subject="Your site", body="Hi Pat, quick one. https://x-farm.preview.youragency.com", real=True)
    print(to, "|", " || ".join(r for r in rs if r.startswith("targeting")) or "no targeting refusal")'
t "targeting: a REAL send to an operator DNS could not name is refused (never sent on a guess)" "owner@dns-down.example | targeting: could not confirm who runs dns-down.example's mail" 0 -- $TG python3 -c "$STRICT_PY" owner@dns-down.example
t "targeting: …a REAL send to a confirmed Google prospect is not" "owner@goodfarm.com | no targeting refusal" 0 -- $TG python3 -c "$STRICT_PY" owner@goodfarm.com
t "targeting: --operator says SKIP for an operator DNS could not name (it predicts the real send)" "SKIP" 0 -- $TG python3 agents/ramp.py --operator owner@dns-down.example
t "targeting: --operator still ALLOWS a confirmed Google prospect" "ALLOWED" 0 -- $TG python3 agents/ramp.py --operator owner@goodfarm.com
# --providers --since: did every cold email and follow-up since the switch go where the rail says?
cat > "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" <<'EOF'
{"ts": "2026-10-27T20:00:00+00:00", "to": "owner@msbiz.com", "mode": "cold", "sent": true}
{"ts": "2026-10-28T20:08:00+00:00", "to": "owner@goodfarm.com", "mode": "cold", "sent": true}
{"ts": "2026-10-29T18:06:00+00:00", "to": "joe@gmail.com", "mode": "followup", "sent": true}
{"ts": "2026-10-29T18:07:00+00:00", "to": "nobody@goodfarm.com", "mode": "cold", "sent": false}
EOF
t "providers --since: only sends since then are counted (the pre-switch Microsoft one is not)" "2 prospect(s) written to since 2026-10-28T19:30 UTC" 0 -- $TG python3 agents/ramp.py --providers --since 2026-10-28T19:30
t "providers --since: all on google → the rail held" "all 2 on google — the targeting rail held" 0 -- $TG python3 agents/ramp.py --providers --since 2026-10-28T19:30
echo '{"ts": "2026-10-29T18:10:00+00:00", "to": "owner@msbiz.com", "mode": "followup", "sent": true}' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
echo '{"ts": "2026-10-29T18:11:00+00:00", "to": "owner@dns-down.example", "mode": "cold", "sent": true}' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "providers --since: a send outside the list is named, with its operator" "outside the targeting list: microsoft 1" 0 -- $TG python3 agents/ramp.py --providers --since 2026-10-28T19:30
t "providers --since: a send whose mail host was never confirmed is counted, with how to look it up" "1 whose mail host was never confirmed" 0 -- $TG python3 agents/ramp.py --providers --since 2026-10-28T19:30
t "providers --since: a malformed time is refused plainly" "give a UTC time like" 0 -- $TG python3 agents/ramp.py --providers --since yesterday

# 20. every cold email carries a demo (outreach.tiers.audit_first: false — the live config since 2026-10-28)
python3 - "$BASE_CFG" <<'PYD'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["tiers"] = {"demo_share": 1.0, "audit_first": False, "demo_check_hours": 24}
yaml.safe_dump(c, open(sys.argv[1] + ".demo", "w"))
PYD
DM="env CLAWBOT_CONFIG=$BASE_CFG.demo"
rm -f "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" "$CLAWBOT_STATE_DIR/replies.jsonl" "$CLAWBOT_STATE_DIR/holds.jsonl" "$CLAWBOT_STATE_DIR/demo_checks.jsonl"
# the live-page check: a demo link goes only after check_demo.py passed it inside demo_check_hours (the owner, 2026-10-30)
t "demo check: a cold body with our demo link but no DEMO_OK on record is refused" "has no passing check in the last 24h" 0 -- $DM python3 agents/send_email.py --to d0@x.com --subject "A new page for Blue Oak" --body "Hi Sam, I built you this: https://blue-oak.preview.youragency.com"
python3 - "$CLAWBOT_STATE_DIR" <<'PYREC'
import json, sys, datetime
now = datetime.datetime.now(datetime.timezone.utc)
rows = [{"ts": (now - datetime.timedelta(hours=1)).isoformat(), "url": "https://blue-oak.preview.youragency.com", "host": "blue-oak.preview.youragency.com", "ok": True, "problems": [], "links": 9, "images": 6},
        {"ts": (now - datetime.timedelta(hours=1)).isoformat(), "url": "https://f1-farm.preview.youragency.com", "host": "f1-farm.preview.youragency.com", "ok": True, "problems": [], "links": 5, "images": 3},
        {"ts": (now - datetime.timedelta(hours=2)).isoformat(), "url": "https://stale.preview.youragency.com", "host": "stale.preview.youragency.com", "ok": False, "problems": ["the photo img/a.jpg does not load (HTTP 404)"], "links": 5, "images": 3},
        {"ts": (now - datetime.timedelta(hours=30)).isoformat(), "url": "https://old.preview.youragency.com", "host": "old.preview.youragency.com", "ok": True, "problems": [], "links": 5, "images": 3}]
open(sys.argv[1] + "/demo_checks.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in rows))
PYREC
t "demo check: a demo whose newest check FAILED is refused" "has no passing check in the last 24h" 0 -- $DM python3 agents/send_email.py --to d0@x.com --subject "A new page for Stale" --body "Hi Sam, I built you this: https://stale.preview.youragency.com"
t "demo check: a DEMO_OK older than 24h does not count" "has no passing check in the last 24h" 0 -- $DM python3 agents/send_email.py --to d0@x.com --subject "A new page for Old" --body "Hi Sam, I built you this: https://old.preview.youragency.com"
t "demo rail: a cold body without a demo link is refused" "every cold email carries a demo" 0 -- $DM python3 agents/send_email.py --to d1@x.com --subject "Your site" --body "Hi Sam, your certificate expired."
t "demo rail: --tier audit cannot claim around it" "every cold email carries a demo" 0 -- $DM python3 agents/send_email.py --tier audit --to d2@x.com --subject "Your site 2" --body "Hi Sam, one more."
t "demo rail: a cold body WITH our demo link goes" "DRY-RUN" 0 -- $DM python3 agents/send_email.py --to d3@x.com --subject "A new page for Blue Oak" --body "Hi Sam, I built you this: https://blue-oak.preview.youragency.com"
t "demo rail: …tier demo" "tier demo" 0 -- $DM python3 agents/send_email.py --to d3@x.com --subject "A new page for Blue Oak" --body "Hi Sam, I built you this: https://blue-oak.preview.youragency.com"
t "demo rail: a link that is not a demo of ours does not count" "every cold email carries a demo" 0 -- $DM python3 agents/send_email.py --to d4@x.com --subject "Your site 4" --body "Hi Sam, see https://blueoak.com/menu"
cat > "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" <<'EOF'
{"ts": "2026-08-20T20:00:00+00:00", "epoch": 1787421600.0, "to": "r1@x.com", "subject": "A new website for R1", "mode": "cold", "message_id": "<r1-1@youragency.com>", "sent": true}
EOF
echo '{"ts": "2026-08-21T04:00:00+00:00", "key": "r1@x.com|<r1-r>", "from": "r1@x.com", "prospect": "r1@x.com", "subject": "Re: A new website for R1", "opted_out": false, "message_id": "<r1-r>", "body": "how much?"}' >> "$CLAWBOT_STATE_DIR/replies.jsonl"
t "demo rail: a REPLY needs no demo link" "every cold email carries a demo" 1 -- $DM python3 agents/send_email.py --reply --to r1@x.com --body "It's \$800 — want the link?"
t "demo check: a REPLY that floats a demo link needs its DEMO_OK too (an expired preview must never go back out)" "has no passing check in the last 24h" 0 -- $DM python3 agents/send_email.py --reply --to r1@x.com --body "Here it is again: https://old.preview.youragency.com — it's \$800."
t "demo check: …and goes with a fresh one" "DRY-RUN" 0 -- $DM python3 agents/send_email.py --reply --to r1@x.com --body "Here it is again: https://blue-oak.preview.youragency.com — it's \$800."
t "demo rail: …and goes" "DRY-RUN" 0 -- $DM python3 agents/send_email.py --reply --to r1@x.com --body "It's \$800 — want the link?"
# a follow-up is a pitch too: with audit_first off it carries the demo (the owner, 2026-10-29: "a demo for every single pitch")
echo '{"ts": "2026-09-10T20:00:00+00:00", "epoch": 1788000000.0, "to": "f1@x.com", "subject": "A new website for F1", "mode": "cold", "message_id": "<f1-1@youragency.com>", "sent": true}' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "demo rail: a follow-up without a demo link is refused" "every follow-up carries a demo too" 0 -- $DM python3 agents/send_email.py --followup --to f1@x.com --body "Hi Sam — last note from me on this. The offer stands if you want it."
t "demo rail: a follow-up WITH our demo link is not refused by that rail" "every follow-up carries a demo too" 1 -- $DM python3 agents/send_email.py --followup --to f1@x.com --body "Hi Sam — last note. I went ahead and built it: https://f1-farm.preview.youragency.com"
t "demo rail: the two-tier config (audit_first true) still lets a plain nudge through" "every follow-up carries a demo too" 1 -- python3 agents/send_email.py --followup --to f1@x.com --body "Hi Sam — last note from me on this. The offer stands if you want it."
rm -f "$CLAWBOT_STATE_DIR/outreach_sent.jsonl" "$CLAWBOT_STATE_DIR/replies.jsonl"

# 9. pending JSON is parseable and carries the body
python3 - <<'PY'
import json, subprocess, sys
out = subprocess.run(["python3","agents/check_replies.py","--pending"],capture_output=True,text=True).stdout
lines=[l for l in out.splitlines() if l.startswith("{")]
ok = all("body" in json.loads(l) for l in lines)
print("PASS: pending JSON parseable+body" if ok else "FAIL: pending JSON")
PY


echo "## LT. the link test (the owner, 2026-11-08): a LINK arm (§0b, the demo link in the email) and an OFFER arm (§0c, 'want the link?')"
LT_CFG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" "$LT_CFG" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1]))
c["outreach"]["tiers"] = {"demo_share": 1.0, "audit_first": False, "demo_check_hours": 24}
c["outreach"]["experiments"] = {"link_in_first": {"enabled": True, "share_offer": 0.5, "since": "2026-01-01"}}
yaml.safe_dump(c, open(sys.argv[2], "w"))
PY
export CLAWBOT_CONFIG="$LT_CFG"
export CLAWBOT_CLIENTS_DIR="$(mktemp -d)"
read -r OFFER_ADDR LINK_ADDR OFFER2 LINK2 <<<"$(python3 -c '
import sys; sys.path.insert(0, "agents")
from lib import experiment as E
cands = [f"lt{i}@biz.com" for i in range(1, 60)]
off = [a for a in cands if E.arm(a) == "offer"]; lnk = [a for a in cands if E.arm(a) == "link"]
print(off[0], lnk[0], off[1], lnk[1])')"
OFFER_BODY_LT="Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a first page from your own words. Want the link? Reply with a word and I'll send it."
CHECK_TS="$(date -u +%FT%T+00:00)"      # the demo-check age is judged on the real clock, not the test clock
echo "{\"ts\": \"$CHECK_TS\", \"url\": \"https://lt-offer.preview.youragency.com\", \"host\": \"lt-offer.preview.youragency.com\", \"ok\": true, \"problems\": [], \"links\": 8, \"images\": 5}" >> "$CLAWBOT_STATE_DIR/demo_checks.jsonl"
echo "{\"ts\": \"$CHECK_TS\", \"url\": \"https://lt-link.preview.youragency.com\", \"host\": \"lt-link.preview.youragency.com\", \"ok\": true, \"problems\": [], \"links\": 8, \"images\": 5}" >> "$CLAWBOT_STATE_DIR/demo_checks.jsonl"
t "LT --arm says which arm an address is in" "ARM=offer" 0 -- python3 agents/send_queue.py --arm "$OFFER_ADDR"
t "LT …and the other" "ARM=link" 0 -- python3 agents/send_queue.py --arm "$LINK_ADDR"
t "LT offer arm: a body WITH the demo link is refused" "OFFER arm — the first email describes the page" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a page: https://lt-offer.preview.youragency.com. Want the link?"
t "LT offer arm: a body that neither links nor offers is refused" "OFFER arm — the body must offer the page" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. I build pages for farms."
t "LT offer arm: offered but no demo on record is refused (a demo for every pitch holds)" "no queue entry holds this address's demo" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a first page from your own words. Want the link? Reply with a word and I'll send it."
mkdir -p "$CLAWBOT_CLIENTS_DIR/lt-offer"
printf '{"slug": "lt-offer", "to": "%s", "url": "https://lt-offer.preview.youragency.com", "subject": "The hours on ltbiz.com", "body_file": "x", "queued_at": "%s", "arm": "offer"}\n' "$OFFER_ADDR" "$RAMP_NOW" > "$CLAWBOT_CLIENTS_DIR/lt-offer/ready.json"
t "LT offer arm: offered, demo on record and checked → dry-run OK, tier demo, the arm named" "COLD (first touch, tier demo, link-test arm offer)" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a first page from your own words. Want the link? Reply with a word and I'll send it."
t "LT …it is a DRY-RUN" "DRY-RUN" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a first page from your own words. Want the link? Reply with a word and I'll send it."
t "LT link arm: a body without the link is refused, naming the arm" "this address is in the link test's LINK arm" 0 -- python3 agents/send_email.py --to "$LINK_ADDR" --subject "The map on ltbiz.com" --body "Hi Pat — the map on ltbiz.com points at the wrong town. So I built you a first page. Want the link? Reply with a word and I'll send it."
t "LT link arm: the §0b email goes, the arm named" "tier demo, link-test arm link" 0 -- python3 agents/send_email.py --to "$LINK_ADDR" --subject "The map on ltbiz.com" --body "Hi Pat — the map on ltbiz.com points at the wrong town. So I built you a first page: https://lt-link.preview.youragency.com — every button works."
# (2026-11-08 review) the offer arm must not name the demo's host even without https:// — a mail client linkifies it
t "LT offer arm: a body naming the demo's host without https:// is refused" "names the demo's host" 0 -- python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "Hi Pat — the hours link on ltbiz.com opens a page not found. So I built you a first page from your own words — it lives at lt-offer.preview.youragency.com. Want the link? Reply with a word and I'll send it."
# the arm is a RECORD once drafted: editing share_offer never re-arms the entry — the queue and the sender keep agreeing
LT_CFG2="$(mktemp -d)/config.yaml"
python3 - "$LT_CFG" "$LT_CFG2" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["experiments"]["link_in_first"]["share_offer"] = 0.0
yaml.safe_dump(c, open(sys.argv[2], "w"))
PY
t "LT share_offer edited to 0 (the hash now says link for everyone): --arm still says offer, from the entry" "ARM=offer.*drafted under" 0 -- env CLAWBOT_CONFIG="$LT_CFG2" python3 agents/send_queue.py --arm "$OFFER_ADDR"
t "LT …and the sender still takes the §0c email for it" "link-test arm offer" 0 -- env CLAWBOT_CONFIG="$LT_CFG2" python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "$OFFER_BODY_LT"
# a thread already emailed is the arm its email WENT OUT in (the ledger's variant), never a fresh hash
echo "{\"ts\": \"2026-09-10T16:00:00+00:00\", \"epoch\": 1.0, \"to\": \"$OFFER2\", \"subject\": \"s\", \"mode\": \"cold\", \"message_id\": \"<lt-o2@x>\", \"sent\": true, \"demo\": true}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "LT an offer-hash address emailed before the test (no variant on its row) is the LINK arm: its email carried the link" "ARM=link.*on record" 0 -- python3 agents/send_queue.py --arm "$OFFER2"
echo "{\"ts\": \"2026-09-11T16:00:00+00:00\", \"epoch\": 1.0, \"to\": \"$LINK2\", \"subject\": \"s2\", \"mode\": \"cold\", \"message_id\": \"<lt-l2@x>\", \"sent\": true, \"demo\": false, \"variant\": \"offer\"}" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "LT a link-hash address whose row says variant offer is the OFFER arm" "ARM=offer.*on record" 0 -- python3 agents/send_queue.py --arm "$LINK2"
echo "{\"ts\": \"2026-09-12T12:00:00+00:00\", \"key\": \"k-lt2\", \"from\": \"$LINK2\", \"prospect\": \"$LINK2\", \"mailbox\": \"hey\", \"subject\": \"Re: s2\", \"opted_out\": false, \"message_id\": \"<their-lt2@mail.com>\", \"body\": \"sure\", \"unquoted\": \"sure\"}" >> "$CLAWBOT_STATE_DIR/replies.jsonl"
t "LT …and the pending line carries that arm and where it came from" "\"link_test_arm\": \"offer\", \"link_test_arm_from\": \"sent\"" 0 -- python3 agents/check_replies.py --pending
# the test switched off: every email carries the link, whatever an entry recorded — the sender and arm_of agree
LT_CFG3="$(mktemp -d)/config.yaml"
python3 - "$LT_CFG" "$LT_CFG3" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["experiments"]["link_in_first"]["enabled"] = False
yaml.safe_dump(c, open(sys.argv[2], "w"))
PY
t "LT the test off: --arm says so" "the link test is off" 0 -- env CLAWBOT_CONFIG="$LT_CFG3" python3 agents/send_queue.py --arm "$OFFER_ADDR"
t "LT …arm_of forgets the recorded arm too (the queue would hold the §0c entry for its missing link)" "^''$" 0 -- env CLAWBOT_CONFIG="$LT_CFG3" python3 -c 'import sys; sys.path.insert(0, "agents"); import send_queue as Q; print(repr(Q.arm_of(Q.entry_for(sys.argv[1]))))' "$OFFER_ADDR"
t "LT …and the sender wants the link back, naming no arm" "this body has no demo link" 0 -- env CLAWBOT_CONFIG="$LT_CFG3" python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "$OFFER_BODY_LT"
t "LT …(no arm named)" "LINK arm" 1 -- env CLAWBOT_CONFIG="$LT_CFG3" python3 agents/send_email.py --to "$OFFER_ADDR" --subject "The hours on ltbiz.com" --body "$OFFER_BODY_LT"
unset CLAWBOT_CLIENTS_DIR
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## cold switch (outreach.cold_outreach: false, the owner 2026-12-08): no cold email, no nudge — replies still go"
python3 - "$BASE_CFG" "$BASE_CFG.coldoff" <<'PYOFF'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["cold_outreach"] = False
yaml.safe_dump(c, open(sys.argv[2], "w"))
PYOFF
OFF="env CLAWBOT_CONFIG=$BASE_CFG.coldoff"
t "cold off: a cold email is refused, saying why" "cold outreach is OFF .outreach.cold_outreach: false in config.yaml" 0 -- $OFF python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi"
t "cold off: …even with --send" "cold outreach is OFF" 0 -- $OFF python3 agents/send_email.py --to owner@testwinery.com --subject "Your website" --body "Hi" --send
t "cold off: a follow-up nudge is refused" "cold outreach is OFF" 0 -- $OFF python3 agents/send_email.py --followup --to owner@testwinery.com --body "Hi"
t "cold off: a reply is not stopped by the switch" "cold outreach is OFF" 1 -- $OFF python3 agents/send_email.py --reply --to owner@testwinery.com --subject "Re: site" --body "Thanks"
t "the live config has cold outreach off" "^False$" 0 -- python3 -c 'import yaml; print(yaml.safe_load(open("agents/config.yaml"))["outreach"].get("cold_outreach"))'

echo "----"; echo "passed=$P failed=$F"
[[ $F -eq 0 ]]
