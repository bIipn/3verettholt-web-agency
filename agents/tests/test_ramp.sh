#!/usr/bin/env bash
# Ramp + follow-up rail tests — isolated state dir, dry-run only, clock via RAMP_NOW.
# Numbers follow config.yaml (panel-merged v2): tiers 5/6/8/10/13/16/20, smoothing
# max(best7+2, ceil(1.5×best7)) floor 2, gate_floor 2, follow-ups from day 28 + 20 cold sends.
set -u
cd "$(dirname "$0")/../.."
export CLAWBOT_STATE_DIR="$(mktemp -d)"
# The numbers below were written for ONE mailbox (hey@, anchored 2026-08-19). The live
# config carries three Google Workspace users since 2026-09-18, so the suite runs on a
# scratch copy with that single mailbox; section X writes its own two-mailbox copy.
BASE_CFG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" <<'PYCFG'
import sys, yaml
c = yaml.safe_load(open("agents/config.yaml"))
c["outreach"]["cold_outreach"] = True   # these rails send cold; the live switch is off since 2026-12-08 (§ cold switch)
c["outreach"]["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name",
                               "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"}]
# the placement rail is under test in S/U/T/Y/Z/W: the live config has the probe and the warm-up
# OFF since 2026-10-04 (section OFF below covers that state)
c["outreach"]["seed"]["enabled"] = True; c["outreach"]["warmup"]["enabled"] = True
c["outreach"]["targeting"] = {"operators": []}   # the targeting rail has its own sections (TG here, test_rails.sh)
# the two-tier budget (demo + audit) these sections were written for; the live demo-only split has section DM
c["outreach"]["tiers"] = {"demo_share": 0.5, "audit_first": True}; c["outreach"]["ramp"]["max_demos_per_run"] = 3
# the schedule, the follow-up count and the link test these sections were written under; the live values
# (Mon–Thu 14/16/18 UTC, two nudges, the link test) have their own sections (LW, F2, and test_rails.sh §LT)
c["outreach"]["send_window_utc"] = {"weekdays": [0, 1, 2, 3, 4], "start_hour": 15, "end_hour": 23}
c["outreach"]["ramp"]["run_hours_utc"] = [15, 18, 21]
c["outreach"]["follow_up"]["max_followups"] = 1; c["outreach"]["follow_up"]["share_of_cap"] = 0.4
c["outreach"].setdefault("experiments", {}).setdefault("link_in_first", {})["enabled"] = False
yaml.safe_dump(c, open(sys.argv[1], "w"))
PYCFG
export CLAWBOT_CONFIG="$BASE_CFG"
P=0; F=0
reset() { rm -rf "$CLAWBOT_STATE_DIR"; mkdir -p "$CLAWBOT_STATE_DIR"; }
seed() { local f="$CLAWBOT_STATE_DIR/$1"; shift; for j in "$@"; do printf '%s\n' "$j" >> "$f"; done; }
sent() { # sent <ts> <to> [mode] [sent:true/false] [error] [mid]
  local ts=$1 to=$2 mode=${3:-cold} ok=${4:-true} err=${5:-} mid=${6:-<m-$RANDOM@x>}
  printf '{"ts":"%s","epoch":1.0,"to":"%s","subject":"Original %s","mode":"%s","message_id":"%s","sent":%s%s}\n' \
    "$ts" "$to" "$to" "$mode" "$mid" "$ok" "$( [[ -n "$err" ]] && printf ',"error":"%s"' "$err" )" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
}
t() { # t <name> <grep-E> <inverse 0/1> -- cmd...
  local name="$1" want="$2" inv="$3"; shift 4
  local out; out="$("$@" 2>&1)"
  if grep -qE "$want" <<<"$out"; then [[ $inv == 0 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — found unwanted /$want/"; echo "$out" | head -8; F=$((F+1)); }
  else [[ $inv == 1 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — missing /$want/"; echo "$out" | head -14; F=$((F+1)); }; fi
}
R() { python3 agents/ramp.py; }
fill20() { for i in $(seq 1 20); do sent 2026-08-25T16:$(printf %02d $i):00+00:00 fill$i@x.com; done; }   # 20 old cold sends (too stale to follow up)

echo "## A. empty state, day 13 (2026-09-01, Tue) → tier 5, floor 2, 1 demo per run"
reset; export RAMP_NOW=2026-09-01T16:05:00+00:00
t "A cap = floor 2" "EFFECTIVE COLD CAP TODAY: 2" 0 -- R
t "A decision line: 2 cold, 1 demo, 0 audits (2 runs left)" "DECISION cold_remaining=2 followups_allowed=0 demos_this_run=1 audits_this_run=0 cap=2 used=0" 0 -- R

echo "## B. day 14 sparse history → tier 6, smoothed best(1)+2 = 3"
reset; sent 2026-08-29T16:10:00+00:00 p1@x.com; sent 2026-08-31T16:10:00+00:00 p2@x.com; sent 2026-09-01T16:10:00+00:00 p3@x.com
export RAMP_NOW=2026-09-02T16:05:00+00:00
t "B tier 6" '"tier_cap": 6' 0 -- python3 agents/ramp.py --json
t "B smoothed 3" "EFFECTIVE COLD CAP TODAY: 3" 0 -- R

echo "## C. day 17, 5 sends yesterday → tier 6 reached; last run of day → 3 demos"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T20:05:00+00:00
t "C cap 6" "EFFECTIVE COLD CAP TODAY: 6" 0 -- R
t "C demos capped at 3, rest audits" "demos_this_run=3 audits_this_run=3" 0 -- R

echo "## J. growth is earned: day 45 tier 16 but best7=4 → 6 (never doubles)"
reset; for i in 1 2 3 4; do sent 2026-10-02T16:1$i:00+00:00 j$i@x.com; done
export RAMP_NOW=2026-10-03T16:05:00+00:00
t "J tier 16" '"tier_cap": 16' 0 -- python3 agents/ramp.py --json
t "J cap 6 = max(4+2, ceil(6))" "EFFECTIVE COLD CAP TODAY: 6" 0 -- R
reset; for i in $(seq 1 10); do sent 2026-10-02T16:$(printf %02d $i):00+00:00 j$i@x.com; done
t "J best 10 → 15 (×1.5 beats +2)" "EFFECTIVE COLD CAP TODAY: 15" 0 -- R

echo "## D. cool-down is written at EVENT time by the sender, then restarts from the floor"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
t "D before: cap 6" "EFFECTIVE COLD CAP TODAY: 6" 0 -- R
t "D 'User unknown' 550 5.1.1 does NOT trip" "cool-down" 1 -- bash -c 'cd agents && python3 -c "import send_email as s; s._trip_if_reputation(\"550 5.1.1 User unknown\")"'
t "D 535 auth failure does NOT trip" "cool-down" 1 -- bash -c 'cd agents && python3 -c "import send_email as s; s._trip_if_reputation(\"535 5.7.8 Authentication credentials invalid\")"'
t "D no cooldown file yet" "until" 1 -- bash -c 'cat "$CLAWBOT_STATE_DIR/ramp_cooldown.json" 2>&1'
t "D 5.7.1 spam rejection trips" "reputation-shaped SMTP rejection" 0 -- bash -c 'cd agents && python3 -c "import send_email as s; s._trip_if_reputation(\"550 5.7.1 Message rejected as spam by recipient\")"'
t "D cooldown cap 2" "EFFECTIVE COLD CAP TODAY: 2" 0 -- R
t "D gate ACTIVE + alert" "cooldown +ACTIVE" 0 -- R
t "D alert line" "COOL-DOWN ACTIVE" 0 -- R
export RAMP_NOW=2026-09-08T16:05:00+00:00
t "D expired after 48h → no longer ACTIVE" "cooldown +ACTIVE" 1 -- R
t "D restarts from the floor (pre-incident volume not proof any more)" "EFFECTIVE COLD CAP TODAY: 2" 0 -- R
t "D smoothing note says so" "counting only sends after" 0 -- R
sent 2026-09-06T16:00:00+00:00 after1@x.com; sent 2026-09-06T16:10:00+00:00 after2@x.com; sent 2026-09-07T16:00:00+00:00 after3@x.com
t "D climbs again from post-incident best (2) → 4" "EFFECTIVE COLD CAP TODAY: 4" 0 -- R
export RAMP_NOW=2026-09-05T16:05:00+00:00
t "D --clear-cooldown lifts an active one" "cool-down cleared" 0 -- python3 agents/ramp.py --clear-cooldown
t "D cleared → not ACTIVE" "cooldown +ACTIVE" 1 -- R

echo "## P. provider hold (cap 0) is monotonic — no gate can raise it, demos 0"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
python3 -c "import sys; sys.path.insert(0,'agents'); import ramp; ramp.trip_cooldown('provider notice test', cap=0, human_clear=True)"
seed bounces.jsonl '{"ts":"2026-09-05T10:00:00+00:00","key":"k1","address":"q1@x.com","kind":"soft"}' '{"ts":"2026-09-04T10:00:00+00:00","key":"k2","address":"q2@x.com","kind":"soft"}'
t "P cap 0 with PROVIDER HOLD" "EFFECTIVE COLD CAP TODAY: 0" 0 -- R
t "P provider hold named" "PROVIDER HOLD" 0 -- R
t "P soft-bounce halving still shows but cannot raise it" "soft_bounces +STEP-DOWN" 0 -- R
t "P decision: nothing to build" "demos_this_run=0" 0 -- R
t "P cold refused at 0" "daily cold budget reached \(0/0" 0 -- python3 agents/send_email.py --to new@x.com --subject s --body b

echo "## E. infra failures (24h) → HOLD at proven level; rate gate needs n≥10"
reset; for i in 1 2 3 4; do sent 2026-09-04T16:1$i:00+00:00 h$i@x.com; done
sent 2026-09-04T17:00:00+00:00 f1@x.com cold false "connection timed out"; sent 2026-09-04T17:05:00+00:00 f2@x.com cold false "connection timed out"
export RAMP_NOW=2026-09-05T16:05:00+00:00
t "E infra HOLD" "infra +HOLD" 0 -- R
t "E held at proven 4" "EFFECTIVE COLD CAP TODAY: 4" 0 -- R
t "E rate gate not judged at n=6" "smtp_failures +ok" 0 -- R
reset; for i in $(seq 1 8); do sent 2026-09-02T16:0$((i%10)):00+00:00 h$i@x.com; done
sent 2026-09-02T17:00:00+00:00 f1@x.com cold false "connection timed out"; sent 2026-09-02T17:05:00+00:00 f2@x.com reply false "connection timed out"
t "E 2/10 failures (a reply counts) → smtp_failures HOLD" "smtp_failures +HOLD" 0 -- R
t "E but not infra (older than 24h)" "infra +HOLD" 1 -- R

echo "## K. hard-bounce backstop: 1 in 7d ok, 2 → HOLD; rate only at n≥20"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
seed bounces.jsonl '{"ts":"2026-09-04T18:00:00+00:00","key":"b1","address":"q1@x.com","kind":"hard"}'
t "K one hard bounce → gate ok" "bounces +ok" 0 -- R
seed bounces.jsonl '{"ts":"2026-09-04T19:00:00+00:00","key":"b2","address":"q2@x.com","kind":"hard"}'
t "K two hard bounces → HOLD" "bounces +HOLD" 0 -- R
t "K held at proven 5 (not halved: n<20)" "EFFECTIVE COLD CAP TODAY: 5" 0 -- R

echo "## K3. bounces older than 7 days no longer halve, even inside the last-20 sample"
reset; export RAMP_NOW=2026-09-12T16:05:00+00:00
for i in 1 2 3; do sent 2026-09-04T16:0$i:00+00:00 old$i@x.com; done
seed bounces.jsonl '{"ts":"2026-09-04T18:00:00+00:00","key":"o1","address":"old1@x.com","kind":"hard"}' '{"ts":"2026-09-04T18:00:00+00:00","key":"o2","address":"old2@x.com","kind":"hard"}' '{"ts":"2026-09-04T18:00:00+00:00","key":"o3","address":"old3@x.com","kind":"hard"}'
for d in 07 08 09 10 11; do for i in 1 2 3 4; do sent 2026-09-${d}T16:1$i:00+00:00 ok${d}$i@x.com; done; done
t "K3 8-day-old bounces in the sample → ok" "bounces +ok" 0 -- R
t "K3 not halved" "STEP-DOWN" 1 -- R

echo "## K2. bounce RATE judges the last 20 sends: 3 early bounces + 20 clean sends since → clear"
reset; export RAMP_NOW=2026-09-10T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-08-29T16:0$i:00+00:00 early$i@x.com; done
seed bounces.jsonl '{"ts":"2026-08-30T10:00:00+00:00","key":"e1","address":"early1@x.com","kind":"hard"}' '{"ts":"2026-08-30T10:00:00+00:00","key":"e2","address":"early2@x.com","kind":"hard"}' '{"ts":"2026-08-30T10:00:00+00:00","key":"e3","address":"early3@x.com","kind":"hard"}'
for d in 03 04 07 08 09; do for i in 1 2 3 4; do sent 2026-09-${d}T16:1$i:00+00:00 clean${d}$i@x.com; done; done
t "K2 last-20 window: 0 bounces among the last 20 → ok" "bounces +ok +0 hard bounces in the last 20 sends" 0 -- R
t "K2 not halved" "STEP-DOWN" 1 -- R
reset; for i in 1 2 3 4 5 6; do sent 2026-09-08T16:0$i:00+00:00 early$i@x.com; done
seed bounces.jsonl '{"ts":"2026-09-08T18:00:00+00:00","key":"e1","address":"early1@x.com","kind":"hard"}' '{"ts":"2026-09-08T18:00:00+00:00","key":"e2","address":"early2@x.com","kind":"hard"}'
for i in $(seq 1 14); do sent 2026-09-09T16:$(printf %02d $i):00+00:00 more$i@x.com; done
t "K2 2/20 recent → STEP-DOWN" "bounces +STEP-DOWN" 0 -- R

echo "## L. soft bounces: 1 in 24h → HOLD, 2 in 7d → halved"
reset; for i in 1 2 3 4 5 6; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
seed bounces.jsonl '{"ts":"2026-09-05T10:00:00+00:00","key":"s1","address":"q1@x.com","kind":"soft"}'
t "L one deferral → HOLD" "soft_bounces +HOLD" 0 -- R
seed bounces.jsonl '{"ts":"2026-09-01T10:00:00+00:00","key":"s2","address":"q2@x.com","kind":"soft"}'
t "L two deferrals in 7d → STEP-DOWN" "soft_bounces +STEP-DOWN" 0 -- R
t "L cap 3" "EFFECTIVE COLD CAP TODAY: 3" 0 -- R

echo "## M. opt-out backstop: 2 in 7d → HOLD + follow-ups SUSPENDED"
reset; fill20; for i in 1 2 3 4 5; do sent 2026-09-12T16:1$i:00+00:00 q$i@x.com; done
sent 2026-09-10T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"
export RAMP_NOW=2026-09-16T16:05:00+00:00
seed replies.jsonl '{"ts":"2026-09-13T00:00:00+00:00","key":"o1","from":"q1@x.com","subject":"STOP","opted_out":true,"body":"stop"}' \
                   '{"ts":"2026-09-14T00:00:00+00:00","key":"o2","from":"q2@x.com","subject":"unsubscribe","opted_out":true,"body":"unsubscribe"}'
t "M opt_outs HOLD" "opt_outs +HOLD" 0 -- R
t "M follow-ups suspended" "SUSPENDED by a gate" 0 -- R
t "M followup send refused as suspended" "SUSPENDED" 0 -- python3 agents/send_email.py --followup --to a@x.com --body x

echo "## N. spam complaint → halve + follow-ups off; 2 → floor"
reset; for i in 1 2 3 4 5 6; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
seed complaints.jsonl '{"ts":"2026-09-05T09:00:00+00:00","key":"c1","address":"q1@x.com"}'
t "N one complaint → STEP-DOWN" "complaints +STEP-DOWN" 0 -- R
t "N cap 3 after one complaint" "EFFECTIVE COLD CAP TODAY: 3" 0 -- R
seed complaints.jsonl '{"ts":"2026-09-03T09:00:00+00:00","key":"c2","address":"q2@x.com"}'
t "N two → STOP at floor 2" "complaints +STOP" 0 -- R
t "N cap 2" "EFFECTIVE COLD CAP TODAY: 2" 0 -- R

echo "## Q. reply-rate floor: 0 of 100 aged cold sends → WARN and the volume still climbs; 0 of 300 → HOLD; one responder clears"
reset; for i in $(seq 1 30); do sent 2026-09-20T16:$(printf %02d $((i%60))):00+00:00 z$i@x.com; done
for i in 1 2 3; do sent 2026-09-29T16:1$i:00+00:00 y$i@x.com; done
export RAMP_NOW=2026-09-30T16:05:00+00:00
t "Q 30 aged sends are not judged (a HOLD at 30 kept the ramp at the floor for weeks)" "reply_floor +ok +30/100 aged sends read by a human" 0 -- R
t "Q …and nothing is held" "reply_floor +HOLD" 1 -- R
for i in $(seq 31 100); do sent 2026-09-20T17:$(printf %02d $((i%60))):00+00:00 z$i@x.com; done
t "Q 100 aged sends, 0 responders → WARN, not HOLD" "reply_floor +WARN +0 human responses to the last 100 cold sends" 0 -- R
t "Q …the alert names the copy and the targeting, never the seed probe" "COPY or TARGETING needs work" 0 -- R
t "Q …and never says to run the seed probe" "run the seed probe" 1 -- R
t "Q …and the cap still climbs (best 3 → 5, day 42 tier 16)" "EFFECTIVE COLD CAP TODAY: 5" 0 -- R
for i in $(seq 101 300); do sent 2026-09-18T$(printf '%02d:%02d' $((10 + (i-101)/60)) $(((i-101)%60))):00+00:00 z$i@x.com; done
t "Q 300 aged sends, 0 responders → HOLD at proven volume" "reply_floor +HOLD +0 human responses to the last 300 cold sends" 0 -- R
t "Q …cap held at best7 (3)" "EFFECTIVE COLD CAP TODAY: 3" 0 -- R
seed replies.jsonl '{"ts":"2026-09-22T00:00:00+00:00","key":"r1","from":"z3@x.com","subject":"Re","opted_out":false,"body":"how much"}'
t "Q one human responder clears it" "reply_floor +ok +1 responder" 0 -- R
t "Q …and the cap climbs again" "EFFECTIVE COLD CAP TODAY: 5" 0 -- R

echo "## S. seed placement: SPAM holds until a LATER probe lands in the inbox"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-25T16:05:00+00:00
seed placement.jsonl '{"ts":"2026-09-08T13:30:00+00:00","sent_ts":"2026-09-08T13:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"t1","result":"spam"}'
t "S 17-day-old SPAM verdict still holds" "placement +SPAM" 0 -- R
t "S held at ZERO (spam is never worth feeding)" "EFFECTIVE COLD CAP TODAY: 0 " 0 -- R
seed placement.jsonl '{"ts":"2026-09-24T13:30:00+00:00","sent_ts":"2026-09-22T13:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"t2","result":"inbox"}'
t "S later inbox verdict lifts the SPAM verdict" "placement +SPAM" 1 -- R
t "S one clean probe → WARMING, still 0 (inbox_streak 2)" "placement +WARMING" 0 -- R
t "S still 0 while warming" "EFFECTIVE COLD CAP TODAY: 0 " 0 -- R
seed placement.jsonl '{"ts":"2026-09-25T13:30:00+00:00","sent_ts":"2026-09-23T13:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"t3","result":"inbox"}'
t "S two clean probes in a row → open" "placement +(WARMING|SPAM)" 1 -- R
t "S cap back above 0" "EFFECTIVE COLD CAP TODAY: 0 " 1 -- R
seed placement.jsonl '{"ts":"2026-09-25T10:00:00+00:00","sent_ts":"2026-09-15T13:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"t0","result":"missing"}'
t "S a late give-up on an OLDER probe does not override the newer inbox verdict" "placement +SPAM|placement +WARN" 1 -- R

echo "## O. ramp crash falls CLOSED (min(static 5, floor 2) = 2), loudly"
reset; sent 2026-09-01T15:00:00+00:00 t1@x.com; sent 2026-09-01T15:05:00+00:00 t2@x.com
export RAMP_NOW=2026-09-01T16:05:00+00:00
t "O budget 2 via fail-closed floor + warning" "ramp.py errored.*fell closed to 2" 0 -- bash -c 'cd agents && python3 -c "
import ramp
def boom(*a, **k): raise RuntimeError(\"boom\")
ramp.effective_cap = boom
import send_email as s
print(s.preflight(\"new@x.com\")); print(s.WARNINGS)"'
t "O refused at 2/2" "daily cold budget reached \(2/2 today via fail-closed floor" 0 -- bash -c 'cd agents && python3 -c "
import ramp
def boom(*a, **k): raise RuntimeError(\"boom\")
ramp.effective_cap = boom
import send_email as s
print(s.preflight(\"new@x.com\"))"'
printf '[]\n' >> "$CLAWBOT_STATE_DIR/bounces.jsonl"
t "O a stray non-dict line in a log does not crash the ramp" "EFFECTIVE COLD CAP TODAY" 0 -- R

echo "## F. follow-up eligibility (day 28 = 2026-09-16 Wed, 20+ cold sends)"
reset; fill20; export RAMP_NOW=2026-09-16T16:05:00+00:00
sent 2026-09-10T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"
sent 2026-09-14T16:00:00+00:00 b@x.com
sent 2026-09-10T16:00:00+00:00 c@x.com; sent 2026-09-10T16:00:00+00:00 d@x.com; sent 2026-09-10T16:00:00+00:00 e@x.com; sent 2026-09-10T16:00:00+00:00 f@x.com
sent 2026-09-10T16:00:00+00:00 g@x.com; sent 2026-08-24T16:00:00+00:00 h@x.com
seed replies.jsonl '{"ts":"2026-09-11T00:00:00+00:00","key":"c@x.com|<r1>","from":"c@x.com","subject":"Re","opted_out":false,"message_id":"<r1>","body":"how much"}' \
                   '{"ts":"2026-09-11T00:00:00+00:00","key":"d@x.com|<r2>","from":"d@x.com","subject":"STOP","opted_out":true,"message_id":"<r2>","body":"unsubscribe"}'
seed bounces.jsonl '{"ts":"2026-09-11T00:00:00+00:00","key":"mailer-daemon@x|<b1>","address":"e@x.com","kind":"hard","subject":"Undeliverable"}'
seed holds.jsonl '{"ts":"2026-09-11T00:00:00+00:00","address":"g@x.com","action":"hold","reason":"test"}'
sent 2026-09-15T16:00:00+00:00 f@x.com followup
t "F candidates = a only" '"to": "a@x.com"' 0 -- python3 agents/ramp.py --json
t "F b not a candidate" '"to": "b@x.com"' 1 -- python3 agents/ramp.py --json
t "F h (23d) not a candidate" '"to": "h@x.com"' 1 -- python3 agents/ramp.py --json
t "F decision reserves 1 follow-up" "followups_allowed=1" 0 -- R
python3 agents/ramp.py --no-nudge a@x.com --why "they fixed the cert" >/dev/null
t "F a no-nudge mark: the thread is no candidate and reserves nothing" "followups_allowed=0" 0 -- R
t "F …and the rail refuses the nudge" "marked no-nudge" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
rm -f "$CLAWBOT_STATE_DIR/no_nudge.jsonl"
t "F the reservation is back once the mark is gone" "followups_allowed=1" 0 -- R
t "F followup a dry-run OK" "FOLLOW-UP \(nudge 1 of" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "just floating this back up"
t "F threads on our original" "In-Reply-To <mid-a@youragency.com>" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F subject Re: original" "Subject: Re: Original a@x.com" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F footer still CAN-SPAM" "123 Main St, Springfield, ST 00000" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F footer: text or call, text first" "^Text or call 555-010-0199$" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F footer drops the mass-mail line, keeps STOP" "You received this because" 1 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F List-Unsubscribe on follow-up" "List-Unsubscribe: <mailto:hey@youragency.com\?subject=STOP>" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F too soon refused" "delay_days" 0 -- python3 agents/send_email.py --followup --to b@x.com --body "x"
t "F replier refused" "replied" 0 -- python3 agents/send_email.py --followup --to c@x.com --body "x"
t "F opt-out refused" "opted out" 0 -- python3 agents/send_email.py --followup --to d@x.com --body "x"
t "F bounced refused" "bounced" 0 -- python3 agents/send_email.py --followup --to e@x.com --body "x"
t "F second followup refused" "already received" 0 -- python3 agents/send_email.py --followup --to f@x.com --body "x"
t "F held refused" "HELD" 0 -- python3 agents/send_email.py --followup --to g@x.com --body "x"
t "F stale refused" "too stale" 0 -- python3 agents/send_email.py --followup --to h@x.com --body "x"
t "F never-emailed refused" "no successful cold send" 0 -- python3 agents/send_email.py --followup --to nobody@x.com --body "x"
export RAMP_NOW=2026-09-14T16:05:00+00:00
t "F domain too young (day 26) refused" "domain youragency.com age 26d \(oldest mailbox hey\) < follow_up.enable_after_day 28" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
reset; export RAMP_NOW=2026-09-16T16:05:00+00:00
sent 2026-09-10T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"
t "F too few cold sends refused" "only 1 cold sends on record" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"

echo "## X. two mailboxes: own anchors, own caps, domain clamp, auto-pick, thread ownership"
reset; export RAMP_NOW=2026-09-17T16:05:00+00:00
export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"
mkcfg() { python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1]))        # the base copy: the old schedule, one nudge, the link test off (see the top)
o = c["outreach"]
o["mailboxes"] = [
  {"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"},
  {"id": "owner", "address": "owner@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": ""},
]
o["domain_daily_cap"] = 7
o["seed"]["enabled"] = True; o["warmup"]["enabled"] = True
o["targeting"] = {"operators": []}
o["tiers"] = {"demo_share": 0.5, "audit_first": True}; o["ramp"]["max_demos_per_run"] = 3
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
}
mkcfg
for i in 1 2 3 4 5 6; do sent 2026-09-16T16:1$i:00+00:00 y$i@x.com; done          # hey: best 6 → 9 → tier 10 (day 29) → 9
t "X hey day 29 cap before clamp 9" "MAILBOX hey .*→ cap [0-9]+" 0 -- R
t "X owner day 0 (no anchor, no sends) floor 2" "MAILBOX owner .*day 0 · tier 5 .*→ smoothed 2" 0 -- R
t "X domain clamp 9+2=11 > 7 → scaled" "domain_cap +CLAMP" 0 -- R
t "X total = 7" "EFFECTIVE COLD CAP TODAY: 7" 0 -- R
t "X per-mailbox lines" "MAILBOX id=owner remaining=1 cap=1 used=0" 0 -- R
t "X cold auto-picks the mailbox with most budget (hey)" "\[mailbox hey\]" 0 -- python3 agents/send_email.py --to new@x.com --subject s --body b
t "X --from owner honored" "\[mailbox owner\]" 0 -- python3 agents/send_email.py --from owner --to new@x.com --subject s --body b
t "X --from unknown refused" "no such mailbox" 0 -- python3 agents/send_email.py --from nope --to new@x.com --subject s --body b
printf '{"ts":"2026-09-11T16:00:00+00:00","epoch":1.0,"to":"own@x.com","subject":"Original own","mode":"cold","message_id":"<mid-own@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
seed replies.jsonl '{"ts":"2026-09-12T10:00:00+00:00","key":"own@x.com|<ro>","from":"own@x.com","prospect":"own@x.com","subject":"Re: Original own","opted_out":false,"message_id":"<ro>","body":"how much"}'
t "X reply goes from the mailbox that started the thread" "\[mailbox owner\]" 0 -- python3 agents/send_email.py --reply --to own@x.com --body x
t "X --from hey on owner's thread refused" "belongs to mailbox owner" 0 -- python3 agents/send_email.py --reply --from hey --to own@x.com --body x
t "X domain cap rail in send_email" "domain_daily_cap reached" 0 -- bash -c 'for i in 1 2 3 4 5 6 7; do printf "{\"ts\":\"2026-09-17T15:0%s:00+00:00\",\"epoch\":1.0,\"to\":\"d%s@x.com\",\"subject\":\"s%s\",\"mode\":\"cold\",\"message_id\":\"<d%s@x>\",\"mailbox\":\"hey\",\"sent\":true}\n" $i $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done; python3 agents/send_email.py --from owner --to new2@x.com --subject s2 --body b2'
t "X real send refused under CLAWBOT_CONFIG" "CLAWBOT_CONFIG \(test config\) is set" 0 -- python3 agents/send_email.py --from owner --to new3@x.com --subject s3 --body b3 --send
# follow-up share is of the TOTAL budget, not the sending mailbox's slice (owner cap 1, total 7 → share 2)
reset; mkcfg; fill20; export RAMP_NOW=2026-10-01T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done
printf '{"ts":"2026-09-25T16:00:00+00:00","epoch":1.0,"to":"fa@x.com","subject":"Original fa","mode":"cold","message_id":"<mid-fa@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
for i in $(seq 1 19); do printf '{"ts":"2026-08-25T16:%02d:00+00:00","epoch":1.0,"to":"ev%s@x.com","subject":"s","mode":"cold","message_id":"<ev%s@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
t "X follow-up from the small mailbox allowed (share of total)" "FOLLOW-UP \(nudge 1 of" 0 -- python3 agents/send_email.py --followup --to fa@x.com --body x
# a seed record from another mailbox never takes over a thread
seed replies.jsonl '{"ts":"2026-10-01T10:00:00+00:00","key":"y1@x.com|<ry>","from":"y1@x.com","prospect":"y1@x.com","subject":"Re: Original y1@x.com","opted_out":false,"message_id":"<ry>","body":"hi"}'
printf '{"ts":"2026-10-01T11:00:00+00:00","epoch":1.0,"to":"y1@x.com","subject":"seed","mode":"seed","message_id":"<sd@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "X seed record does not take thread ownership" "\[mailbox hey\]" 0 -- python3 agents/send_email.py --reply --to y1@x.com --body x
# a thread owned by a mailbox that is no longer configured is refused, never moved to the primary
printf '{"ts":"2026-09-26T16:00:00+00:00","epoch":1.0,"to":"orph@x.com","subject":"Original orph","mode":"cold","message_id":"<mid-orph@youragency.com>","mailbox":"gone","from":"gone@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
seed replies.jsonl '{"ts":"2026-09-27T10:00:00+00:00","key":"orph@x.com|<rr>","from":"orph@x.com","prospect":"orph@x.com","subject":"Re","opted_out":false,"message_id":"<rr>","body":"hi"}'
t "X orphan mailbox thread refused" "no longer in config" 0 -- python3 agents/send_email.py --reply --to orph@x.com --body x
t "X orphan sends not charged to the primary" "MAILBOX hey .*best day in last 7 = 6" 0 -- R
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## Y. follow-ups are per mailbox: a warming 2nd mailbox never silences the established one"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"; mkcfg; fill20; export RAMP_NOW=2026-10-01T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done
sent 2026-09-25T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"                  # hey's thread, ripe
printf '{"ts":"2026-09-25T16:00:00+00:00","epoch":1.0,"to":"fa@x.com","subject":"Original fa","mode":"cold","message_id":"<mid-fa@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
for i in $(seq 1 19); do printf '{"ts":"2026-08-25T16:%02d:00+00:00","epoch":1.0,"to":"ev%s@x.com","subject":"s","mode":"cold","message_id":"<ev%s@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
seed placement.jsonl '{"ts":"2026-09-30T13:30:00+00:00","sent_ts":"2026-09-30T13:00:00+00:00","mailbox":"owner","seed":"me@gmail.com","token":"w1","result":"spam"}'
t "Y owner landed in SPAM (cap 0, warming)" "placement +SPAM" 0 -- R
t "Y follow-ups NOT suspended for the domain" "SUSPENDED by a gate" 1 -- R
t "Y status names the gated mailbox and its waiting thread" "suspended from owner \(1 thread\(s\) waiting there\)" 0 -- R
t "Y hey's thread still offered" '"to": "a@x.com"' 0 -- python3 agents/ramp.py --json
t "Y owner's thread held back, not offered" '"to": "fa@x.com"' 1 -- python3 agents/ramp.py --json
fuj() { python3 agents/ramp.py --json | python3 -c 'import json,sys; d=json.load(sys.stdin); print("GATED=" + ",".join(d["followups_suspended_mailboxes"]), "GLOBAL=" + str(d["followups_suspended"]))'; }
t "Y json lists the gated mailbox, global flag off" "GATED=owner GLOBAL=False" 0 -- fuj
t "Y follow-up from hey allowed" "FOLLOW-UP \(nudge 1 of" 0 -- python3 agents/send_email.py --followup --to a@x.com --body x
t "Y follow-up from the gated mailbox refused" "FOLLOW-UP \(nudge 1 of" 1 -- python3 agents/send_email.py --followup --to fa@x.com --body x
seed placement.jsonl '{"ts":"2026-09-30T13:31:00+00:00","sent_ts":"2026-09-30T13:01:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"w2","result":"spam"}'
t "Y every mailbox gated → SUSPENDED for real" "SUSPENDED by a gate" 0 -- R
t "Y hey's follow-up now refused by name" "follow-ups from mailbox hey are SUSPENDED|daily cold budget reached \(0/0" 0 -- python3 agents/send_email.py --followup --to a@x.com --body x
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## Z. a mailbox gated to 0 AFTER it sent never eats the healthy mailbox's budget"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"; mkcfg; export RAMP_NOW=2026-10-01T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done                       # hey: best7 6 → cap 7 (clamped)
for i in 1 2 3; do sent 2026-10-01T15:1$i:00+00:00 t$i@x.com; done                             # hey used 3 today
printf '{"ts":"2026-10-01T15:20:00+00:00","epoch":1.0,"to":"w1@x.com","subject":"s","mode":"cold","message_id":"<w1@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "Z before the gate: 4 used, 3 remaining" "used 4 .* remaining 3" 0 -- R
seed placement.jsonl '{"ts":"2026-10-01T15:40:00+00:00","sent_ts":"2026-10-01T15:30:00+00:00","mailbox":"owner","seed":"me@gmail.com","token":"z1","result":"spam"}'
t "Z owner gated to 0 with 1 send already on the clock" "MAILBOX owner .*→ cap 0 · used 1 · remaining 0" 0 -- R
t "Z hey keeps its own 4 (not 3: owner's send is not hey's)" "MAILBOX hey .*· used 3 · remaining 4" 0 -- R
t "Z total remaining = hey's 4" "used 4 .* remaining 4" 0 -- R
t "Z DECISION spends hey's real budget" "cold_remaining=4 " 0 -- R
for i in 1 2 3 4; do sent 2026-10-01T15:3$i:00+00:00 u$i@x.com; done                           # hey spends the rest: used 7
t "Z cap 7 · used 8 with a slot NOT left (hey is done)" "cold_remaining=0 .*cap=7 used=8 over_cap=1" 0 -- R
t "Z the header says why used can exceed cap" "1 of those send\(s\) came from a mailbox gated since" 0 -- R
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## W. follow-ups ride on the DOMAIN's age: a thread opened by a day-old mailbox still gets its nudge"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"; mkcfg; fill20; export RAMP_NOW=2026-10-01T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done                       # hey (day 43) carries the history
printf '{"ts":"2026-09-25T16:00:00+00:00","epoch":1.0,"to":"young@x.com","subject":"Original young","mode":"cold","message_id":"<mid-young@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "W owner is 6 days old" "MAILBOX owner .*day 6 " 0 -- R
t "W its thread is a follow-up candidate (domain age 43d, 27 domain cold sends)" '"to": "young@x.com"' 0 -- python3 agents/ramp.py --json
t "W the nudge goes, from owner, threaded on its own original" "FOLLOW-UP \(nudge 1 of" 0 -- python3 agents/send_email.py --followup --to young@x.com --body x
t "W …and stays on the mailbox that opened the thread" "\[mailbox owner\]" 0 -- python3 agents/send_email.py --followup --to young@x.com --body x
seed placement.jsonl '{"ts":"2026-10-01T13:30:00+00:00","sent_ts":"2026-10-01T13:00:00+00:00","mailbox":"owner","seed":"me@gmail.com","token":"w9","result":"spam"}'
t "W but a spam-held young mailbox still may not nudge" "FOLLOW-UP \(nudge 1 of" 1 -- python3 agents/send_email.py --followup --to young@x.com --body x
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## V. who runs their mail: the MX record decides the bucket, counts never rates"
reset; export RAMP_NOW=2026-10-01T16:05:00+00:00
sent 2026-09-20T16:00:00+00:00 a@gmail.com
sent 2026-09-20T16:01:00+00:00 b@googlemail.com
sent 2026-09-20T16:02:00+00:00 c@att.net
sent 2026-09-20T16:03:00+00:00 d@sbcglobal.net
sent 2026-09-20T16:04:00+00:00 e@aol.com
sent 2026-09-20T16:05:00+00:00 f@pacbell.net
sent 2026-09-20T16:06:00+00:00 g@theirfarm.com
sent 2026-09-20T16:07:00+00:00 h@gmail.com seed          # a seed probe is not a prospect
sent 2026-09-20T16:08:00+00:00 i@gmail.com cold false "auth failed"   # a failed send is not a prospect
seed replies.jsonl '{"ts":"2026-09-21T00:00:00+00:00","key":"r1","from":"a@gmail.com","prospect":"a@gmail.com","subject":"Re","opted_out":false,"body":"how much"}'
seed bounces.jsonl '{"ts":"2026-09-21T00:00:00+00:00","key":"b1","address":"c@att.net","kind":"hard","subject":"Undeliverable"}'
P_() { python3 agents/ramp.py --providers; }
t "V consumer domains bucket without any lookup: att/sbcglobal/aol/pacbell are yahoo" "yahoo +4 sent · 0 replied · 1 hard-bounced" 0 -- P_
t "V google counts googlemail, not the seed and not the failed send" "google +2 sent · 1 replied" 0 -- P_
t "V a business domain is UNRESOLVED, never lumped into a junk bucket" "unresolved \(no MX lookup yet\) +1 sent" 0 -- P_
t "V …and it says how to resolve it" "1 address\(es\) not looked up yet" 0 -- P_
t "V under 30 sends: counts only, no rate claimed" "counts only, a rate there would be noise" 0 -- P_
t "V no zero-reply warning while the sample is thin" "zero replies" 1 -- P_
# the MX cache is what a resolved domain looks like: a farm on Google Workspace is GOOGLE, not "their own domain"
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"theirfarm.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-10-01T00:00:00+00:00"}}
JSON
t "V a business domain on Google Workspace counts as google once resolved" "google +3 sent · 1 replied" 0 -- P_
t "V …and nothing is left unresolved" "not looked up yet" 1 -- P_
for i in $(seq 1 30); do sent 2026-09-2${i:0:1}T17:$(printf %02d $((i%60))):00+00:00 z$i@yahoo.com; done
t "V past 30 sends with no reply, it says so and names the fix" "yahoo: 34 sends, zero replies" 0 -- P_
t "V …and what a seed inbox there would settle" "A seed inbox on yahoo is the only thing" 0 -- P_
PJ1_() { python3 agents/ramp.py --providers --json | python3 -c '
import json, sys
for k, v in sorted(json.load(sys.stdin)["providers"].items()):
    print("%s=%d/%d/%d" % (k, v["sent"], v["replied"], v["bounced"]))
'; }
t "V --json carries the same counts for the health row" "yahoo=34/0/1" 0 -- PJ1_
t "V --json keeps google separate" "google=3/1/0" 0 -- PJ1_
# operator_from_mx: the mapping itself, including the two honest non-answers
MXPY_() { python3 -c '
import sys; sys.path.insert(0, "agents")
import ramp
for hosts in (["aspmx.l.google.com"], ["x.mail.protection.outlook.com"], ["mta5.am0.yahoodns.net"],
              ["ff-ip4-mx-vip1.prodigy.net"], ["mx.turbify.net"], ["smtp.secureserver.net"],
              ["mx.privateemail.com"], ["mail.theirfarm.com"], [], None):
    print("%s -> %s" % (hosts, ramp.operator_from_mx(hosts)))
'; }
t "V MX mapping: workspace, 365, yahoo, AT&T prodigy, turbify, godaddy, namecheap" "prodigy.net.\] -> yahoo" 0 -- MXPY_
t "V MX mapping: an unrecognised MX is THEIR OWN SERVER, not a guess" "theirfarm.com.\] -> their own server" 0 -- MXPY_
t "V MX mapping: no MX and no answer are different facts" "\[\] -> no MX \(takes no mail\)" 0 -- MXPY_
t "V MX mapping: a failed lookup stays unresolved" "None -> unresolved" 0 -- MXPY_

echo "## U. in spam at one operator: refuse THAT operator's prospects, keep the rest"
reset; export RAMP_NOW=2026-10-01T16:05:00+00:00
export SEED_INBOXES="me@gmail.com|imap.gmail.com|pw;me2@yahoo.com|imap.mail.yahoo.com|pw"
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done
seed placement.jsonl '{"ts":"2026-10-01T13:00:00+00:00","sent_ts":"2026-10-01T12:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"g1","result":"inbox"}'                      '{"ts":"2026-10-01T13:05:00+00:00","sent_ts":"2026-10-01T12:05:00+00:00","mailbox":"hey","seed":"me2@yahoo.com","token":"y1","result":"spam"}'
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"theirfarm.com": {"mx": ["mta5.am0.yahoodns.net"], "operator": "yahoo", "ts": "2026-10-01T00:00:00+00:00"},
 "goodfarm.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-10-01T00:00:00+00:00"}}
JSON
t "U placement PARTIAL, not SPAM" "placement +PARTIAL" 0 -- R
t "U the budget survives" "EFFECTIVE COLD CAP TODAY: 0 " 1 -- R
t "U a yahoo-hosted business domain is refused" "is in SPAM at yahoo" 0 -- python3 agents/send_email.py --to owner@theirfarm.com --subject s --body b
t "U an att.net address is refused too (same filter)" "is in SPAM at yahoo" 0 -- python3 agents/send_email.py --to owner@att.net --subject s --body b
t "U a google-hosted prospect still goes" "DRY-RUN" 0 -- python3 agents/send_email.py --to owner@goodfarm.com --subject s2 --body b2
t "U an operator we have never looked up is allowed, not guessed at" "DRY-RUN" 0 -- python3 agents/send_email.py --to owner@never-seen.com --subject s3 --body b3
t "U a REPLY to a yahoo client is never blocked — they wrote to us" "is in SPAM at yahoo" 1 -- bash -c 'printf "{\"ts\":\"2026-09-28T16:00:00+00:00\",\"epoch\":1.0,\"to\":\"owner@theirfarm.com\",\"subject\":\"Original\",\"mode\":\"cold\",\"message_id\":\"<m1@youragency.com>\",\"sent\":true}\n" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; printf "{\"ts\":\"2026-09-29T10:00:00+00:00\",\"key\":\"k1\",\"from\":\"owner@theirfarm.com\",\"prospect\":\"owner@theirfarm.com\",\"subject\":\"Re\",\"opted_out\":false,\"message_id\":\"<r1>\",\"body\":\"how much\"}\n" >> "$CLAWBOT_STATE_DIR/replies.jsonl"; python3 agents/send_email.py --reply --to owner@theirfarm.com --body x'
seed placement.jsonl '{"ts":"2026-10-01T14:00:00+00:00","sent_ts":"2026-10-01T13:30:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"g2","result":"spam"}'
t "U in spam at BOTH → cold sends 0" "EFFECTIVE COLD CAP TODAY: 0 " 0 -- R
t "U …and it says it is the domain, not one operator" "every seeded operator" 0 -- R
unset SEED_INBOXES

echo "## T. a send nobody could read is not evidence the copy is wrong (while the probe is on)"
reset; export RAMP_NOW=2026-10-01T16:05:00+00:00
export SEED_INBOXES="me@gmail.com|imap.gmail.com|pw;me2@yahoo.com|imap.mail.yahoo.com|pw"
for i in $(seq 1 90); do sent 2026-09-20T$(printf '%02d:%02d' $((10 + i/60)) $((i%60))):00+00:00 y$i@yahoo.com; done
for i in $(seq 1 15); do sent 2026-09-20T17:$(printf %02d $((i%60))):00+00:00 g$i@gmail.com; done
t "T with no placement verdict, all 105 count → the floor judges: WARN" "reply_floor +WARN" 0 -- R
seed placement.jsonl '{"ts":"2026-10-01T13:00:00+00:00","sent_ts":"2026-10-01T12:00:00+00:00","mailbox":"hey","provider":"google","result":"inbox","token":"g1"}'                      '{"ts":"2026-10-01T13:05:00+00:00","sent_ts":"2026-10-01T12:05:00+00:00","mailbox":"hey","provider":"yahoo","result":"spam","token":"y1"}'
t "T yahoo in spam → its 90 sends leave the sample, 15 left, not judged" "15/100 aged sends read by a human" 0 -- R
t "T …and it says why they were dropped" "90 send\(s\) to yahoo left out — we are in their spam" 0 -- R
t "T the floor stops WARNing on evidence nobody saw" "reply_floor +WARN" 1 -- R
unset SEED_INBOXES

echo "## G/H/I. budget sharing (day 29 = 2026-09-17 Thu, tier 10)"
reset; fill20; export RAMP_NOW=2026-09-17T16:05:00+00:00
for i in 1 2 3 4 5 6 7; do sent 2026-09-16T16:1$i:00+00:00 y$i@x.com; done          # yesterday 7 → allows 11 → tier 10
sent 2026-09-11T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"
t "G cap 10" "EFFECTIVE COLD CAP TODAY: 10" 0 -- R
for i in $(seq 1 10); do sent 2026-09-17T15:0$((i%10)):00+00:00 t$i@x.com; done     # today: budget used
t "G cold refused at budget" "daily cold budget reached \(10/10" 0 -- python3 agents/send_email.py --to new@x.com --subject s --body b
t "G followup refused at budget" "budget reached" 0 -- python3 agents/send_email.py --followup --to a@x.com --body x
reset; fill20; for i in 1 2 3 4 5 6 7; do sent 2026-09-16T16:1$i:00+00:00 y$i@x.com; done
sent 2026-09-11T16:00:00+00:00 a@x.com cold true "" "<mid-a@youragency.com>"
for i in 1 2 3 4; do sent 2026-09-17T15:0$i:00+00:00 fu$i@x.com followup; done        # 4 of floor(10*0.4)=4 share used
t "H followup share exhausted" "share_of_cap" 0 -- python3 agents/send_email.py --followup --to a@x.com --body x
t "H cold still allowed (4/10 used)" "DRY-RUN" 0 -- python3 agents/send_email.py --to fresh@x.com --subject s --body b
seed replies.jsonl '{"ts":"2026-09-17T10:00:00+00:00","key":"a@x.com|<ra>","from":"a@x.com","subject":"Re: Original a@x.com","opted_out":false,"message_id":"<ra>","body":"looks great"}'
for i in $(seq 5 10); do sent 2026-09-17T15:1$((i%10)):00+00:00 t$i@x.com; done
t "I reply mode ignores cold budget" "DRY-RUN" 0 -- python3 agents/send_email.py --reply --to a@x.com --body "It's \$900"
t "I reply+followup exclusive" "mutually exclusive" 0 -- python3 agents/send_email.py --reply --followup --to a@x.com --body x
echo "## OFF. seed probes off (the live config since 2026-10-04): old verdicts gate nothing, nothing is blocked, no test mail"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1]))
c["outreach"]["seed"]["enabled"] = False; c["outreach"]["warmup"]["enabled"] = False
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
export RAMP_NOW=2026-10-01T16:05:00+00:00
export SEED_INBOXES="me@gmail.com|imap.gmail.com|pw;me2@yahoo.com|imap.mail.yahoo.com|pw"
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done
seed placement.jsonl '{"ts":"2026-10-01T13:00:00+00:00","sent_ts":"2026-10-01T12:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"g1","result":"inbox"}'                      '{"ts":"2026-10-01T13:05:00+00:00","sent_ts":"2026-10-01T12:05:00+00:00","mailbox":"hey","seed":"me2@yahoo.com","token":"y1","result":"spam"}'
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"theirfarm.com": {"mx": ["mta5.am0.yahoodns.net"], "operator": "yahoo", "ts": "2026-10-01T00:00:00+00:00"}}
JSON
t "OFF the placement row reads off, status ok (an ok row is not printed by the summary; the json has it)" '"detail": "seed probes off \(outreach.seed.enabled: false\)' 0 -- python3 agents/ramp.py --json
t "OFF …and nothing placement-shaped is flagged" "placement +(SPAM|WARMING|PARTIAL|WARN)" 1 -- R
t "OFF the budget is intact (best 6 → 9)" "EFFECTIVE COLD CAP TODAY: 9" 0 -- R
t "OFF a Yahoo-run prospect is written to again" "DRY-RUN" 0 -- python3 agents/send_email.py --to owner@theirfarm.com --subject s --body b
t "OFF …no placement refusal" "is in SPAM at" 1 -- python3 agents/send_email.py --to owner@att.net --subject s2 --body b2
seed placement.jsonl '{"ts":"2026-10-01T14:00:00+00:00","sent_ts":"2026-10-01T13:30:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"g2","result":"spam"}'
t "OFF spam at every seeded operator still zeroes nothing" "EFFECTIVE COLD CAP TODAY: 9" 0 -- R
t "OFF json carries no blocked operator" '"blocked_providers": \[\]' 0 -- python3 agents/ramp.py --json
t "OFF seed_probe --send --force sends nothing" "seed probes OFF" 0 -- python3 agents/seed_probe.py --send --force
t "OFF warmup --tick --force sends nothing, tends nothing" "warm-up off" 0 -- python3 agents/warmup.py --tick --force
seed placement.jsonl '{"ts":"2026-10-01T15:00:00+00:00","mailbox":"hey","seed":"me@gmail.com","token":"old-pending","result":"pending","warm":true}'
t "OFF the gate's seed check logs in to no inbox (an old pending note is left as history)" "no seed inbox is read; 1 old pending probe\(s\) left as history" 0 -- python3 agents/seed_probe.py --check
t "OFF warmup --status --brief says so (the health row reads it)" "^warm-up off" 0 -- python3 agents/warmup.py --status --brief
for i in $(seq 1 100); do sent 2026-09-20T$(printf '%02d:%02d' $((10 + i/60)) $((i%60))):00+00:00 yo$i@att.net; done
t "OFF the reply floor counts the Yahoo-run sends (nothing is 'unseen' with the probe off)" "reply_floor +WARN +0 human responses to the last 100" 0 -- R
t "OFF …no send is left out of the sample" "left out" 1 -- R
t "OFF …and the WARN says why placement is not suspected" "placement assumed good — seed probes are off" 0 -- R
t "OFF the providers report asks for no seed inbox" "Seed probes are off: weigh it" 0 -- python3 agents/ramp.py --providers
t "OFF …never the old advice" "A seed inbox on" 1 -- python3 agents/ramp.py --providers
export CLAWBOT_CONFIG="$BASE_CFG"; unset SEED_INBOXES

echo "## RJ. a spam-shaped bounce from a small receiver is one opinion; two distinct receivers (or one gatekeeper) trip the cool-down"
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"bigcorp.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-09-01T00:00:00+00:00"},
 "smallshop.com": {"mx": ["mail.smallshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
 "othershop.com": {"mx": ["mail.othershop.com"], "operator": "cpanel host (bluehost/hostgator/…)", "ts": "2026-09-01T00:00:00+00:00"},
 "fifthshop.com": {"mx": ["mail.fifthshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
 "sixthshop.com": {"mx": ["mail.sixthshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
 "newtoday.com": {"mx": ["mail.newtoday.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"}}
JSON
RJ() { H="${2:-}" python3 -c "import os, sys; sys.path.insert(0,'agents'); import ramp; ok, why = ramp.rejection_should_trip('$1', hint=os.environ.get('H', '')); print(f'trip={ok} {why}')"; }
seed bounces.jsonl '{"ts":"2026-09-05T10:00:00+00:00","key":"rj1","address":"owner@smallshop.com","kind":"hard","status":"5.0.0","diagnostic":"smtp; 550 Rejected due to high probability of spam"}'
t "RJ one small receiver → rejections WARN, named by operator" "rejections +WARN +1 receiver\(s\) rejected us as spam in 48h \(their own server\)" 0 -- R
t "RJ …nothing cooled: cap unchanged (6)" "EFFECTIVE COLD CAP TODAY: 6" 0 -- R
t "RJ …the alert says so" "logged, no cool-down" 0 -- R
t "RJ the rule: that one does not trip" "trip=False one receiver's opinion \(their own server\)" 0 -- RJ owner@smallshop.com
t "RJ the rule: a gatekeeper's rejection trips at once" "trip=True google is a gatekeeper" 0 -- RJ ann@bigcorp.com
t "RJ reading the rule wrote no cool-down" "until" 1 -- bash -c 'cat "$CLAWBOT_STATE_DIR/ramp_cooldown.json" 2>&1'
seed bounces.jsonl '{"ts":"2026-09-05T10:30:00+00:00","key":"rj1b","address":"sales@smallshop.com","kind":"hard","status":"5.0.0","diagnostic":"smtp; 550 Rejected due to high probability of spam"}'
t "RJ the same receiver twice is still one receiver" "trip=False one receiver" 0 -- RJ sales@smallshop.com
seed bounces.jsonl '{"ts":"2026-09-05T11:00:00+00:00","key":"rj2","address":"info@othershop.com","kind":"hard","status":"5.7.1","diagnostic":"smtp; 550 5.7.1 Message rejected as spam"}'
t "RJ a second distinct receiver inside 48h trips" "trip=True 2 distinct receivers rejected us as spam inside 48h" 0 -- RJ info@othershop.com
seed bounces.jsonl '{"ts":"2026-09-05T12:00:00+00:00","key":"rj3","address":"nobody@thirdshop.com","kind":"hard","status":"5.1.1","diagnostic":"smtp; 550 5.1.1 User unknown"}'
t "RJ a plain user-unknown bounce is not a rejection (still 2)" "2 receiver\(s\) rejected us as spam" 0 -- R
seed bounces.jsonl '{"ts":"2026-09-02T12:00:00+00:00","key":"rj4","address":"old@fourthshop.com","kind":"hard","status":"5.7.1","diagnostic":"smtp; 550 5.7.1 blocked as spam"}'
t "RJ a rejection older than the window does not count (still 2)" "2 receiver\(s\) rejected us as spam" 0 -- R
t "RJ the gate row carries no prospect address" "rejections +WARN .*@" 1 -- R
t "RJ threshold met with nothing cooling → the row says so, not 'one receiver's opinion'" "rejections +WARN +2 receiver\(s\).*cleared or never tripped" 0 -- R
# the remote's own words name a gatekeeper the MX cache has not met (a prospect first written to today)
t "RJ a Google rejection is known by its '- gsmtp' even for an uncached domain" "trip=True google is a gatekeeper" 0 -- RJ owner@newtoday.com "5.7.1 smtp;550-5.7.1 Our system has detected that this message is likely unsolicited mail - gsmtp"
t "RJ …and Microsoft by protection.outlook.com" "trip=True microsoft is a gatekeeper" 0 -- RJ owner@newtoday.com "5.7.1 smtp;550 5.7.1 Service unavailable, Client host blocked using Spamhaus [AM5EUR02FT026.eop-EUR02.prod.protection.outlook.com]"
t "RJ a small host's words name no gatekeeper (it is the third receiver, not a gatekeeper)" "trip=True 3 distinct receivers" 0 -- RJ owner@newtoday.com "5.0.0 smtp; 550 Rejected due to high probability of spam"
# deferrals (4.7.x / 421) are reputation-shaped too: they count toward the receivers
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T16:05:00+00:00
cp "$CLAWBOT_STATE_DIR/../mx_cache.json" "$CLAWBOT_STATE_DIR/mx_cache.json" 2>/dev/null || true
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"fifthshop.com": {"mx": ["mail.fifthshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"},
 "sixthshop.com": {"mx": ["mail.sixthshop.com"], "operator": "their own server", "ts": "2026-09-01T00:00:00+00:00"}}
JSON
seed bounces.jsonl '{"ts":"2026-09-05T10:00:00+00:00","key":"d1","address":"a@fifthshop.com","kind":"soft","status":"4.7.1","action":"delayed","diagnostic":"smtp; 421 4.7.1 blocked using spam list"}'
t "RJ one deferral from a small receiver is one receiver" "trip=False one receiver" 0 -- RJ a@fifthshop.com
t "RJ …and the row counts it" "rejections +WARN +1 receiver\(s\)" 0 -- R
seed bounces.jsonl '{"ts":"2026-09-05T11:00:00+00:00","key":"d2","address":"b@sixthshop.com","kind":"soft","status":"4.7.0","action":"delayed","diagnostic":"smtp; 451 4.7.0 rejected: spam / reputation"}'
t "RJ a second receiver's deferral trips like a hard rejection" "trip=True 2 distinct receivers" 0 -- RJ b@sixthshop.com
# an unattributed DSN is keyed by the host that sent it: two notices from one host are one receiver
reset; for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
seed bounces.jsonl '{"ts":"2026-09-05T10:00:00+00:00","key":"u1","address":"","kind":"hard","status":"5.7.1","reporter":"MAILER-DAEMON@mail.onehost.com","diagnostic":"smtp; 550 5.7.1 blocked as spam"}' '{"ts":"2026-09-05T10:30:00+00:00","key":"u2","address":"","kind":"hard","status":"5.7.1","reporter":"MAILER-DAEMON@mail.onehost.com","diagnostic":"smtp; 550 5.7.1 blocked as spam"}'
t "RJ two unattributed notices from one host are one receiver" "trip=False one receiver" 0 -- RJ ""
t "RJ …the row says 1" "rejections +WARN +1 receiver\(s\)" 0 -- R
# a cool-down reason never carries a prospect address (it reaches the Telegram WARN line)
python3 -c "import sys; sys.path.insert(0,'agents'); import ramp; st = ramp.trip_cooldown('DSN reputation signal: 5.7.1 <owner@prospect.com>: Recipient address rejected: spam'); print('REASON=' + st['reason'])" > "$CLAWBOT_STATE_DIR/reason.txt"
t "RJ the cool-down reason is scrubbed of addresses" "REASON=DSN reputation signal: 5.7.1 <<addr>>: Recipient address rejected: spam" 0 -- cat "$CLAWBOT_STATE_DIR/reason.txt"

echo "## HR. the hourly rail is per mailbox (six people, six clocks), with a rail on the domain's sum"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"; mkcfg
python3 - <<'PY'
import os, yaml
c = yaml.safe_load(open(os.environ["CLAWBOT_CONFIG"])); o = c["outreach"]
o["domain_daily_cap"] = 60; o["domain_max_per_hour"] = 8
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
export RAMP_NOW=2026-10-01T16:05:00+00:00
EP="$(python3 -c 'from datetime import datetime; import os; print(datetime.fromisoformat(os.environ["RAMP_NOW"]).timestamp())')"
hr() { # hr <mailbox> <n> <minutes-ago> — n sends from that mailbox, that many minutes ago (plus a few seconds each)
  local mb=$1 n=$2 ago=$3 i
  for i in $(seq 1 "$n"); do
    printf '{"ts":"%s","epoch":%s,"to":"hr-%s-%s-%s@x.com","subject":"s","mode":"cold","message_id":"<hr%s%s%s@x>","mailbox":"%s","from":"%s@youragency.com","sent":true}\n' \
      "$RAMP_NOW" "$(python3 -c "print($EP - $ago*60 - $i)")" "$mb" "$ago" "$i" "$mb" "$ago" "$i" "$mb" "$mb" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
  done; }
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done     # hey: best 6 → cap 9
hr hey 6 10
t "HR hey: 6 in the hour → refused, by name" "hourly rail: 6 sends in the last 60 min from hey \(max_per_hour 6 per mailbox\)" 0 -- python3 agents/send_email.py --from hey --to n1@x.com --subject s1 --body b1
t "HR …and the refusal says it is a wait and how long (the oldest of the six ages out in ~50 min)" "a WAIT, not a skip: the oldest ages out in (49|50) min" 0 -- python3 agents/send_email.py --from hey --to n1@x.com --subject s1 --body b1
t "HR owner: its own clock is clean → sends" "DRY-RUN" 0 -- python3 agents/send_email.py --from owner --to n2@x.com --subject s2 --body b2
t "HR a cold send with no --from picks around the stopped mailbox" "\[mailbox owner\]" 0 -- python3 agents/send_email.py --to n3@x.com --subject s3 --body b3
t "HR …and is not refused" "DRY-RUN" 0 -- python3 agents/send_email.py --to n3@x.com --subject s3 --body b3
hr owner 2 5
t "HR domain rail: 8 across the domain in the hour → owner refused too" "domain hourly rail: 8 sends in the last 60 min across youragency.com \(domain_max_per_hour 8\)" 0 -- python3 agents/send_email.py --from owner --to n4@x.com --subject s4 --body b4
cat > "$CLAWBOT_STATE_DIR/pace.py" <<'PY'
import json, os, sys, time; sys.path.insert(0, "agents")
import send_email as se
# the pacing clock is time.time(): hey sent a minute ago, owner an hour ago (real epochs)
with open(os.path.join(os.environ["CLAWBOT_STATE_DIR"], "outreach_sent.jsonl"), "a") as f:
    f.write(json.dumps({"ts": "2026-10-01T16:04:00+00:00", "epoch": time.time() - 60, "to": "p1@x.com", "subject": "s", "mode": "cold",
                        "message_id": "<p1@x>", "mailbox": "hey", "from": "hey@youragency.com", "sent": True}) + "\n")
    f.write(json.dumps({"ts": "2026-10-01T15:05:00+00:00", "epoch": time.time() - 3600, "to": "p2@x.com", "subject": "s", "mode": "cold",
                        "message_id": "<p2@x>", "mailbox": "owner", "from": "owner@youragency.com", "sent": True}) + "\n")
waits = []
se.time.sleep = lambda s: waits.append(s)
se.random.randint = lambda a, b: 0
se._pace("owner"); ev = sum(waits); waits.clear()
se._pace("hey"); hy = sum(waits); waits.clear()
se._pace(); dom = sum(waits)
print(f"owner_wait={int(ev)} hey_wait_positive={hy > 0} domain_wait_positive={dom > 0}")
PY
t "HR pacing is per mailbox: owner does not wait for hey's send a minute ago (the domain-wide clock would)" "owner_wait=0 hey_wait_positive=True domain_wait_positive=True" 0 -- python3 "$CLAWBOT_STATE_DIR/pace.py"
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## VOL. at volume the RATES judge: 4 hard bounces in 250 sends is 1.6%, not a hold (2026-10-27)"
vol250() { local d i; for d in 21 22 23 24 25; do for i in $(seq 1 50); do sent 2026-10-${d}T$(printf '%02d:%02d' $((15 + i/50)) $((i%50))):00+00:00 v${d}x$i@x.com; done; done; }
hb() { seed bounces.jsonl "$(printf '{"ts":"2026-10-25T18:00:00+00:00","key":"hb%s","address":"v25x%s@x.com","kind":"hard"}' "$1" "$1")"; }
sb() { seed bounces.jsonl "$(printf '{"ts":"%s","key":"sb%s","address":"v24x%s@x.com","kind":"soft"}' "${2:-2026-10-26T10:00:00+00:00}" "$1" "$1")"; }
oo() { seed replies.jsonl "$(printf '{"ts":"2026-10-26T00:00:00+00:00","key":"oo%s","from":"v23x%s@x.com","prospect":"v23x%s@x.com","subject":"STOP","opted_out":true,"body":"stop"}' "$1" "$1" "$1")"; }
reset; export CLAWBOT_CONFIG="$BASE_CFG"; export RAMP_NOW=2026-10-27T16:05:00+00:00; vol250
t "VOL 250 clean sends in 7d → cap 20 (day 69, tier 20)" "EFFECTIVE COLD CAP TODAY: 20" 0 -- R
for i in 1 2 3 4; do hb $i; done
t "VOL 4 hard bounces in 250 sends (1.6%) → ok, not the small-number backstop" "bounces +ok +4 hard bounces in the last 250 sends" 0 -- R
t "VOL …cap stays 20" "EFFECTIVE COLD CAP TODAY: 20" 0 -- R
for i in 5 6 7; do hb $i; done
t "VOL 7 of 250 (2.8%) → HOLD at proven volume, not a halving" "bounces +HOLD +7/250 sends in 7d hard-bounced" 0 -- R
for i in $(seq 8 13); do hb $i; done
t "VOL 13 of 250 (5.2%) → STEP-DOWN" "bounces +STEP-DOWN +13/250" 0 -- R
t "VOL …cap halved to 10" "EFFECTIVE COLD CAP TODAY: 10" 0 -- R
reset; vol250
sb 1 2026-10-27T10:00:00+00:00
t "VOL one deferral inside 24h at volume → ok (the 24h hold is for small numbers)" "soft_bounces +ok +1 deferral" 0 -- R
for i in 2 3; do sb $i; done
t "VOL 3 deferrals in 250 (1.2%) → ok" "soft_bounces +ok +3 deferral" 0 -- R
for i in 4 5 6 7; do sb $i; done
t "VOL 7 deferrals in 250 (2.8%) → HOLD" "soft_bounces +HOLD +7 deferrals in 250" 0 -- R
for i in $(seq 8 13); do sb $i; done
t "VOL 13 deferrals in 250 (5.2%) → STEP-DOWN" "soft_bounces +STEP-DOWN +13 deferrals in 250" 0 -- R
reset; vol250
for i in 1 2; do oo $i; done
t "VOL 2 opt-outs in 250 sends (0.8%) → ok, follow-ups on" "opt_outs +ok" 0 -- R
t "VOL …follow-ups not suspended" "SUSPENDED by a gate" 1 -- R
for i in $(seq 3 7); do oo $i; done
t "VOL 7 opt-outs in 250 (2.8%) → HOLD, follow-ups off" "opt_outs +HOLD +7 opt-outs in 250" 0 -- R
t "VOL …suspended" "SUSPENDED by a gate" 0 -- R
# the small-number rule is untouched: 5 sends, 2 hard bounces → HOLD (section K says the same)
reset; for i in 1 2 3 4 5; do sent 2026-10-26T16:1$i:00+00:00 q$i@x.com; done
seed bounces.jsonl '{"ts":"2026-10-26T18:00:00+00:00","key":"k1","address":"q1@x.com","kind":"hard"}' '{"ts":"2026-10-26T19:00:00+00:00","key":"k2","address":"q2@x.com","kind":"hard"}'
t "VOL small numbers keep the absolute backstop (2 of 5 → HOLD)" "bounces +HOLD +2 hard bounce\(s\) in 7d" 0 -- R

echo "## RL. a temporary 4xx from the mail HOST rests that mailbox (cap 0, 6h) and never cools the domain"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"; mkcfg
python3 - <<'PY'
import os, yaml
c = yaml.safe_load(open(os.environ["CLAWBOT_CONFIG"])); c["outreach"]["domain_daily_cap"] = 60
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
export RAMP_NOW=2026-10-01T16:05:00+00:00
for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done                        # hey: best 6 → 9
printf '{"ts":"2026-10-01T15:35:00+00:00","epoch":1.0,"to":"ch@x.com","subject":"s","mode":"followup","message_id":"<ch@x>","mailbox":"hey","from":"hey@youragency.com","sent":false,"error":"(454, b'\''4.7.0 Account is temporarily unavailable.'\'')"}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "RL hey rests: relay HOLD" "relay +HOLD +the mail host answered a temporary 4xx 1 time\(s\) in 6h" 0 -- R
t "RL …at cap 0" "MAILBOX hey .*→ cap 0 ·" 0 -- R
t "RL owner is untouched (floor 2)" "MAILBOX owner .*→ cap 2 ·" 0 -- R
t "RL no domain cool-down" "cooldown +ACTIVE" 1 -- R
t "RL the alert says what to do if it repeats" "resting 6h; if it repeats tomorrow, check that account at the host" 0 -- R
t "RL a cold send goes from owner" "\[mailbox owner\]" 0 -- python3 agents/send_email.py --to n1@x.com --subject s --body b
t "RL the resting mailbox's follow-ups wait, the other's do not" "suspended from hey" 0 -- R
export RAMP_NOW=2026-10-01T22:05:00+00:00
t "RL after relay_hold_hours the mailbox is back" "relay +HOLD" 1 -- R
t "RL …cap 9 again" "MAILBOX hey .*→ cap 9 ·" 0 -- R
export RAMP_NOW=2026-10-01T16:05:00+00:00
cat > "$CLAWBOT_STATE_DIR/rl.py" <<'PY'
import json, os, sys; sys.path.insert(0, "agents")
import send_email as se
se._trip_if_reputation("(454, b'4.7.0 Account is temporarily unavailable.')", "hey")
p = os.path.join(os.environ["CLAWBOT_STATE_DIR"], "ramp_cooldown.json")
print("COOLDOWN_FILE=" + str(os.path.exists(p)))
se._trip_if_reputation("(550, b'5.7.1 Message rejected due to spam content')", "hey")
print("REASON=" + json.load(open(p))["reason"])
PY
t "RL the sender's rule: a 454 writes no cool-down, a 550 5.7.1 does (reason tidied)" "no domain cool-down.*COOLDOWN_FILE=False.*REASON=SMTP: 550 5.7.1 Message rejected due to spam content" 0 -- bash -c 'python3 "$CLAWBOT_STATE_DIR/rl.py" | tr "\n" " "'
# a cool-down the OLD rule wrote for a relay 4xx (the one on the box from 2026-10-26) is read as nothing
export CLAWBOT_CONFIG="$BASE_CFG"      # reset wipes the scratch two-mailbox config; the single-mailbox base serves here
reset; for i in 1 2 3 4 5 6; do sent 2026-09-30T16:1$i:00+00:00 y$i@x.com; done
python3 - <<'PY'
import sys; sys.path.insert(0, "agents"); import ramp
ramp.trip_cooldown("SMTP: (454, b'4.7.0 Account is temporarily unavailable.')", mailbox="hey")
PY
t "RL a legacy relay-4xx cool-down is not active" "cooldown +ACTIVE" 1 -- R
t "RL …and not a restart point: best 6 → 9" "MAILBOX hey .*→ cap 9 ·" 0 -- R
python3 - <<'PY'
import sys; sys.path.insert(0, "agents"); import ramp
ramp.trip_cooldown("SMTP: 550 5.7.1 Message rejected due to spam content", mailbox="hey")
PY
t "RL a real 5xx trip inside the window keeps the cool-down active" "cooldown +ACTIVE" 0 -- R
t "RL …cap 2" "EFFECTIVE COLD CAP TODAY: 2" 0 -- R
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## TG. targeting: who runs their mail decides (the owner 2026-10-28: google only) — the CLI and the per-mailbox table"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["targeting"] = {"operators": ["google"]}
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
export RAMP_NOW=2026-10-28T16:05:00+00:00
cat > "$CLAWBOT_STATE_DIR/mx_cache.json" <<'JSON'
{"goodfarm.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-10-01T00:00:00+00:00"},
 "msbiz.com": {"mx": ["msbiz-com.mail.protection.outlook.com"], "operator": "microsoft", "ts": "2026-10-01T00:00:00+00:00"},
 "ownbox.com": {"mx": ["mail.ownbox.com"], "operator": "their own server", "ts": "2026-10-01T00:00:00+00:00"}}
JSON
t "TG --operator: a Google-run address is ALLOWED" "owner@goodfarm.com +google +ALLOWED" 0 -- python3 agents/ramp.py --operator owner@goodfarm.com
t "TG --operator: Microsoft is SKIP, by name, with the reason" "owner@msbiz.com +microsoft +SKIP +owner@msbiz.com is on microsoft; cold sends go only to google" 0 -- python3 agents/ramp.py --operator owner@msbiz.com
t "TG --operator: a consumer address needs no lookup (att.net → yahoo → SKIP)" "joe@att.net +yahoo +SKIP" 0 -- python3 agents/ramp.py --operator joe@att.net
t "TG --operator: gmail.com is Google" "joe@gmail.com +google +ALLOWED" 0 -- python3 agents/ramp.py --operator joe@gmail.com
t "TG --operator exits 1 when any address is a SKIP" "SKIP" 0 -- bash -c 'python3 agents/ramp.py --operator owner@goodfarm.com owner@ownbox.com; echo "rc=$?"'
t "TG …rc=1" "rc=1" 0 -- bash -c 'python3 agents/ramp.py --operator owner@goodfarm.com owner@ownbox.com >/dev/null; echo "rc=$?"'
t "TG --providers names the rail" "targeting: cold sends go only to google" 0 -- bash -c 'printf "{\"ts\":\"2026-10-20T16:00:00+00:00\",\"epoch\":1.0,\"to\":\"a@goodfarm.com\",\"subject\":\"s\",\"mode\":\"cold\",\"message_id\":\"<a@x>\",\"mailbox\":\"hey\",\"from\":\"hey@youragency.com\",\"sent\":true}\n" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; python3 agents/ramp.py --providers'
# which of OUR mailboxes the answers come back to
printf '{"ts":"2026-10-20T16:05:00+00:00","epoch":1.0,"to":"b@goodfarm.com","subject":"s","mode":"cold","message_id":"<b@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
printf '{"ts":"2026-10-20T16:10:00+00:00","epoch":1.0,"to":"c@goodfarm.com","subject":"s","mode":"cold","message_id":"<c@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
seed replies.jsonl '{"ts":"2026-10-22T10:00:00+00:00","key":"r-b","from":"b@goodfarm.com","prospect":"b@goodfarm.com","subject":"Re","opted_out":false,"message_id":"<rb>","body":"how much"}'
t "TG the per-mailbox table: owner 2 sent · 1 replied" "WHICH OF OUR MAILBOXES THE ANSWERS COME BACK TO" 0 -- python3 agents/ramp.py --providers
t "TG …owner's row" "owner +2 sent · 1 replied" 0 -- python3 agents/ramp.py --providers
t "TG …hey's row" "hey +1 sent · 0 replied" 0 -- python3 agents/ramp.py --providers
# the ramp offers only the threads a nudge can reach: a Microsoft thread and threads whose operator was never
# looked up are held by targeting, never candidates (2026-10-29: 16 slots sat reserved for 13 refusable nudges)
printf '{"ts":"2026-10-20T16:20:00+00:00","epoch":1.0,"to":"owner@msbiz.com","subject":"s","mode":"cold","message_id":"<ms@x>","mailbox":"hey","from":"hey@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
for i in $(seq 1 20); do printf '{"ts":"2026-10-20T17:%02d:00+00:00","epoch":1.0,"to":"p%s@never-looked-up-%s.com","subject":"s","mode":"cold","message_id":"<p%s@x>","mailbox":"hey","from":"hey@youragency.com","sent":true}\n' "$i" "$i" "$i" "$i" >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
t "TG follow-up candidates: the Google-run threads and the 20 not-yet-looked-up ones are offered (the real send looks them up); b replied" '"waiting": 22' 0 -- python3 agents/ramp.py --json
t "TG …only the thread the cache KNOWS is Microsoft is held by targeting" '"held_by_targeting": 1' 0 -- python3 agents/ramp.py --json
t "TG …and the human line says so" "1 held by targeting \(non-google mail" 0 -- python3 agents/ramp.py
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## DM. every cold email carries a demo (tiers.audit_first: false, the live config since 2026-10-28)"
reset; export CLAWBOT_CONFIG="$(mktemp -d)/config.yaml"      # outside the state dir: reset wipes that
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["tiers"] = {"demo_share": 1.0, "audit_first": False}
c["outreach"]["ramp"]["max_demos_per_run"] = 12
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
for i in 1 2 3 4 5; do sent 2026-09-04T16:1$i:00+00:00 q$i@x.com; done
export RAMP_NOW=2026-09-05T20:05:00+00:00
t "DM last run of the day: every cold slot is a demo, none an audit" "demos_this_run=6 audits_this_run=0" 0 -- R
export RAMP_NOW=2026-09-05T15:05:00+00:00
t "DM first run: the day's 6 split over 3 runs → 2 demos, 0 audits" "demos_this_run=2 audits_this_run=0" 0 -- R
# 150 sends over the last three days (too fresh to nudge, so no follow-up share is reserved)
reset; for d in 24 25 26; do for i in $(seq 1 50); do sent 2026-10-${d}T$(printf '%02d:%02d' $((15 + i/50)) $((i%50))):00+00:00 v${d}x$i@x.com; done; done
export RAMP_NOW=2026-10-27T15:05:00+00:00
t "DM at volume, first run: the day's 20 over 3 runs → 7 demos, 0 audits" "demos_this_run=7 audits_this_run=0" 0 -- R
export RAMP_NOW=2026-10-27T21:05:00+00:00
t "DM last run with 20 left: the per-run demo cap (12) binds, the rest waits — never an audit" "demos_this_run=12 audits_this_run=0" 0 -- R
t "DM a cold body without a demo link is refused by the sender" "every cold email carries a demo" 0 -- python3 agents/send_email.py --to new@x.com --subject s --body "Hi, your cert expired."
t "DM a body with our demo link goes" "DRY-RUN" 0 -- python3 agents/send_email.py --to new2@x.com --subject s2 --body "Built you this: https://new2.preview.youragency.com"
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## PZ. a mailbox rested from cold sends (mailboxes[].cold: false) — cap 0, a 'paused' row, the other mailbox sends"
reset; export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); o = c["outreach"]
o["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19", "cold": False},
                  {"id": "owner", "address": "owner@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-08-19"}]
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
export RAMP_NOW=2026-10-27T16:05:00+00:00
t "PZ the rested mailbox shows a paused row" "gate paused +INFO +cold sends paused by config" 0 -- python3 agents/ramp.py
t "PZ …and cap 0" '"id": "hey",[^}]*"cap": 0' 0 -- bash -c 'python3 agents/ramp.py --json | tr -d "\n" | sed "s/  */ /g"'
t "PZ …so a cold send never picks it" "mailbox hey" 1 -- python3 agents/send_email.py --to pz@x.com --subject "A page for PZ" --body "Hi Pat, quick one about pz.com."
t "PZ …and still goes from another" "DRY-RUN" 0 -- python3 agents/send_email.py --to pz@x.com --subject "A page for PZ" --body "Hi Pat, quick one about pz.com."
# (2026-11-08 review) a rested mailbox sends no nudges either: its ripe threads are counted apart, never "waiting"
fill20
for i in $(seq 1 10); do printf '{"ts":"2026-10-26T17:%02d:00+00:00","epoch":1.0,"to":"e%s@x.com","subject":"s","mode":"cold","message_id":"<pe%s@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
sent 2026-10-23T16:00:00+00:00 pzr@x.com cold true "" "<pzr@youragency.com>"      # a ripe thread the RESTED mailbox (hey) opened
printf '{"ts":"2026-10-22T16:30:00+00:00","epoch":1.0,"to":"pze@x.com","subject":"s","mode":"cold","message_id":"<pze@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"
t "PZ the rested mailbox's ripe thread is counted apart: no nudge, it ages out" "1 ripe thread\(s\) owned by a RESTED mailbox \(hey, mailboxes\[\]\.cold: false\) get no nudge and age out at max_age_days" 0 -- R
t "PZ …the json says which" '"held_by_rested_mailbox": 1' 0 -- python3 agents/ramp.py --json
t "PZ …not as a gated mailbox's waiting thread" "waiting there" 1 -- R
t "PZ …while the active mailbox's thread is offered" "followups_allowed=1" 0 -- R
t "PZ …the sender names the rest, not a budget" "mailbox hey is RESTED from cold sends and nudges" 0 -- python3 agents/send_email.py --followup --to pzr@x.com --body "x"
t "PZ …never 'budget reached \(0/0\)'" "daily cold budget reached" 1 -- python3 agents/send_email.py --followup --to pzr@x.com --body "x"
t "PZ …and the paused row says so" "gets NO nudge and ages out" 0 -- R
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## FB. a nudge is charged to the thread's OWN mailbox: an owner out of budget reserves nothing, an owner with one slot reserves one"
reset; export CLAWBOT_CONFIG="$(mktemp -d)/config.yaml"      # outside the state dir: reset wipes that
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); o = c["outreach"]
o["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"},
                  {"id": "owner", "address": "owner@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-08-19"}]
o["domain_daily_cap"] = 60
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
fill20
for i in $(seq 1 10); do sent 2026-10-27T16:$(printf %02d $i):00+00:00 h$i@x.com; done        # hey: best7 10 → smoothed 15 (tier 20 at day 70)
for i in $(seq 1 10); do printf '{"ts":"2026-10-27T17:%02d:00+00:00","epoch":1.0,"to":"e%s@x.com","subject":"s","mode":"cold","message_id":"<e%s@x>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
sent 2026-10-23T16:00:00+00:00 ripe1@x.com cold true "" "<r1@youragency.com>"                 # two ripe threads, both hey's
sent 2026-10-23T16:30:00+00:00 ripe2@x.com cold true "" "<r2@youragency.com>"
export RAMP_NOW=2026-10-28T16:05:00+00:00
t "FB both ripe threads are eligible" '"waiting": 2' 0 -- python3 agents/ramp.py --json
t "FB with budget on hey, two nudges are reserved" "followups_allowed=2" 0 -- R
for i in $(seq 1 15); do sent 2026-10-28T15:$(printf %02d $i):00+00:00 t$i@x.com; done        # hey spends its whole cap before this run
t "FB hey's cap is spent" "MAILBOX id=hey remaining=0 cap=15 used=15" 0 -- R
t "FB …so its threads reserve nothing: followups_allowed=0, every remaining slot is cold" "DECISION cold_remaining=15 followups_allowed=0" 0 -- R
t "FB …the json says why" '"held_by_budget": 2' 0 -- python3 agents/ramp.py --json
t "FB …and the human line says so" "2 more than their own mailbox can send today" 0 -- R
reset; fill20
for i in $(seq 1 10); do sent 2026-10-27T16:$(printf %02d $i):00+00:00 h$i@x.com; done
sent 2026-10-23T16:00:00+00:00 ripe1@x.com cold true "" "<r1@youragency.com>"
sent 2026-10-23T16:30:00+00:00 ripe2@x.com cold true "" "<r2@youragency.com>"
for i in $(seq 1 14); do sent 2026-10-28T15:$(printf %02d $i):00+00:00 t$i@x.com; done        # one slot left on hey
t "FB one slot left on the owner: two ripe threads reserve ONE, not two" "followups_allowed=1" 0 -- R
t "FB …one held by budget" '"held_by_budget": 1' 0 -- python3 agents/ramp.py --json
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## LR. the day's last run: nudges and cold sends share the remainder, and the DECISION says so"
reset; fill20
for i in $(seq 1 10); do sent 2026-10-27T16:$(printf %02d $i):00+00:00 h$i@x.com; done
sent 2026-10-23T16:00:00+00:00 ripe1@x.com cold true "" "<r1@youragency.com>"
export RAMP_NOW=2026-10-28T16:05:00+00:00
t "LR not the last run: the nudge is set aside first, no NOTE" "NOTE last run of the day" 1 -- R
t "LR …cold_remaining = remaining - 1" "DECISION cold_remaining=14 followups_allowed=1" 0 -- R
export RAMP_NOW=2026-10-28T21:05:00+00:00
t "LR last run: K is the whole remainder" "DECISION cold_remaining=15 followups_allowed=1" 0 -- R
t "LR …and the NOTE line says the nudge and the cold sends SHARE the 15" "NOTE last run of the day: the 1 nudge\(s\) and the cold sends SHARE the 15 slot" 0 -- R
t "LR …json flag" '"last_run_shared": true' 0 -- python3 agents/ramp.py --json

echo "## F2. follow_up.max_followups: one nudge is the rule; 2 allows a second, second_delay_days after the first"
reset; fill20; export RAMP_NOW=2026-10-28T16:05:00+00:00
sent 2026-10-16T16:00:00+00:00 a@x.com cold true "" "<mid-a2@youragency.com>"               # cold 12d ago (inside max_age 21)
sent 2026-10-21T16:00:00+00:00 a@x.com followup                                              # its one nudge, 7d ago
t "F2 default (1): the thread had its one nudge" "already received its one follow-up \(max_followups=1\)" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F2 …and is no candidate" '"to": "a@x.com"' 1 -- python3 agents/ramp.py --json
export CLAWBOT_CONFIG="$CLAWBOT_STATE_DIR/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["follow_up"]["max_followups"] = 2; c["outreach"]["follow_up"]["second_delay_days"] = 6
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
t "F2 max_followups 2: seven days after the first nudge the thread is a candidate again" '"to": "a@x.com"' 0 -- python3 agents/ramp.py --json
t "F2 …and the second nudge is allowed, named as such" "FOLLOW-UP \(nudge 2 of 2" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
t "F2 …the candidate list says which nudge" "a@x.com .*nudge 2 of 2" 0 -- R
sent 2026-10-26T16:00:00+00:00 b@x.com cold true "" "<mid-b2@youragency.com>"
sent 2026-10-22T16:00:00+00:00 c@x.com cold true "" "<mid-c2@youragency.com>"
sent 2026-10-26T16:00:00+00:00 c@x.com followup                                              # first nudge 2d ago: the second waits
t "F2 a first nudge two days ago: the second waits second_delay_days" "the first follow-up was 2.0d ago; follow_up.second_delay_days is 6" 0 -- python3 agents/send_email.py --followup --to c@x.com --body "x"
# first nudges go before second ones: b never nipbiz (cold 6d ago), a waiting for its second — one slot offers b
sent 2026-10-22T16:00:00+00:00 b2@x.com cold true "" "<mid-b3@youragency.com>"
t "F2 priority: the never-nipbiz thread is offered before the second nudge" '"to": "b2@x.com"' 0 -- bash -c 'python3 agents/ramp.py --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps(d[\"follow_up\"][\"candidates\"][:1]))"'
t "F2 …and the json carries nudges_sent" '"nudges_sent": 0' 0 -- python3 agents/ramp.py --json
sent 2026-10-27T16:00:00+00:00 a@x.com followup                                              # a second nudge on record
t "F2 two nudges on record: never a third" "already received its 2 follow-ups \(max_followups=2\)" 0 -- python3 agents/send_email.py --followup --to a@x.com --body "x"
sent 2026-10-22T16:00:00+00:00 f@x.com cold true "" "<mid-f2@youragency.com>"
sent 2026-10-26T16:00:00+00:00 f@x.com followup false "451 try later"                        # a nudge that never left
t "F2 a FAILED first nudge is not counted: the next attempt is nudge 1 of 2" "FOLLOW-UP \(nudge 1 of 2" 0 -- python3 agents/send_email.py --followup --to f@x.com --body "x"
t "F2 …with no second_delay_days wait" "second_delay_days" 1 -- python3 agents/send_email.py --followup --to f@x.com --body "x"
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## LW. the live window (the owner, 2026-11-08): Monday to Thursday, 14:00 through 19:59 UTC, runs at 14/16/18"
reset; export CLAWBOT_CONFIG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); live = yaml.safe_load(open("agents/config.yaml"))["outreach"]
c["outreach"]["send_window_utc"] = live["send_window_utc"]; c["outreach"]["ramp"]["run_hours_utc"] = live["ramp"]["run_hours_utc"]
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
t "LW the live config says Mon–Thu, 14:00 through 19:59, runs 14/16/18" "weekdays.*\[0, 1, 2, 3\].*start_hour.*14.*end_hour.*19.*run_hours.*\[14, 16, 18\]" 0 -- bash -c 'python3 -c "import yaml; o=yaml.safe_load(open(\"agents/config.yaml\"))[\"outreach\"]; print(\"weekdays\", o[\"send_window_utc\"][\"weekdays\"], \"start_hour\", o[\"send_window_utc\"][\"start_hour\"], \"end_hour\", o[\"send_window_utc\"][\"end_hour\"], \"run_hours\", o[\"ramp\"][\"run_hours_utc\"])"'
t "LW a Friday cold send is outside the window" "outside the send window" 0 -- env RAMP_NOW=2026-11-13T16:05:00+00:00 python3 agents/send_email.py --to lw1@x.com --subject s --body "Built you this: https://lw1.preview.youragency.com"
t "LW …Thursday 14:05 is inside" "outside the send window" 1 -- env RAMP_NOW=2026-11-12T14:05:00+00:00 python3 agents/send_email.py --to lw1@x.com --subject s --body "Built you this: https://lw1.preview.youragency.com"
t "LW …Thursday 20:05 is outside (the old 21:00 run's hour)" "outside the send window" 0 -- env RAMP_NOW=2026-11-12T20:05:00+00:00 python3 agents/send_email.py --to lw1@x.com --subject s --body "Built you this: https://lw1.preview.youragency.com"
t "LW …a reply goes any time" "outside the send window" 1 -- env RAMP_NOW=2026-11-13T16:05:00+00:00 python3 agents/send_email.py --reply --to lw1@x.com --body x
export RAMP_NOW=2026-11-12T14:05:00+00:00
t "LW runs left at 14:05 Thursday: three" '"runs_remaining_today": 3' 0 -- python3 agents/ramp.py --json
export RAMP_NOW=2026-11-12T18:05:00+00:00
t "LW …at 18:05: the last run" '"runs_remaining_today": 1' 0 -- python3 agents/ramp.py --json
export CLAWBOT_CONFIG="$BASE_CFG"

echo "## LV. the live roster (2026-11-08): hey@ alone at cap 20, share 0.7, two nudges — the day's M is spread over the runs like K"
reset; export CLAWBOT_CONFIG="$(mktemp -d)/config.yaml"
python3 - "$BASE_CFG" <<'PY'
import os, sys, yaml
c = yaml.safe_load(open(sys.argv[1])); o = c["outreach"]; live = yaml.safe_load(open("agents/config.yaml"))["outreach"]
o["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19"},
                  {"id": "owner", "address": "owner@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-09-18", "cold": False},
                  {"id": "mailbox3", "address": "mailbox3@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_3", "anchor_date": "2026-09-18", "cold": False}]
o["domain_daily_cap"] = 60; o["max_per_hour"] = 6
o["send_window_utc"] = live["send_window_utc"]; o["ramp"]["run_hours_utc"] = live["ramp"]["run_hours_utc"]; o["ramp"]["max_demos_per_run"] = 20
o["tiers"] = {"demo_share": 1.0, "audit_first": False}
o["follow_up"]["max_followups"] = 2; o["follow_up"]["second_delay_days"] = 6; o["follow_up"]["share_of_cap"] = 0.7
yaml.safe_dump(c, open(os.environ["CLAWBOT_CONFIG"], "w"))
PY
fill20
for i in $(seq 1 18); do sent 2026-11-10T15:$(printf %02d $i):00+00:00 lvw$i@x.com; done        # 18 two days back: smoothing clears tier 20
for i in $(seq 1 30); do sent 2026-11-06T16:$(printf %02d $i):00+00:00 lv$i@x.com cold true "" "<lv$i@youragency.com>"; done   # 30 ripe hey threads
for i in 1 2 3 4 5; do printf '{"ts":"2026-11-06T17:%02d:00+00:00","epoch":1.0,"to":"lve%s@x.com","subject":"s","mode":"cold","message_id":"<lve%s@youragency.com>","mailbox":"owner","from":"owner@youragency.com","sent":true}\n' $i $i $i >> "$CLAWBOT_STATE_DIR/outreach_sent.jsonl"; done
export RAMP_NOW=2026-11-12T14:05:00+00:00
t "LV cap 20 (hey alone), 14 nudge slots, 6 cold: the first of three runs plans 5 nudges and 2 demos" "DECISION cold_remaining=6 followups_allowed=14 demos_this_run=2 audits_this_run=0 cap=20 used=0 followups_this_run=5" 0 -- R
t "LV …the human line says so" "follow-ups: 14 allowed today · 5 this run · 30 eligible" 0 -- R
t "LV …lists them" "^    - lv[0-9]+@x.com .*nudge 1 of 2" 0 -- R
t "LV …five exactly" "count=5" 0 -- bash -c 'python3 agents/ramp.py | grep -c "nudge 1 of 2" | sed "s/^/count=/"'
t "LV …and says the rest are for the later runs" "9 more of today's 14 are for the later run\(s\)" 0 -- R
t "LV …the json carries this run's count and still lists all 14" '"this_run": 5.*candidates=14' 0 -- bash -c 'python3 agents/ramp.py --json | python3 -c "import json,sys; d=json.load(sys.stdin)[\"follow_up\"]; print(json.dumps({\"this_run\": d[\"this_run\"]}), \"candidates=%d\" % len(d[\"candidates\"]))"'
t "LV the rested mailboxes' five ripe threads get no nudge, by name" "5 ripe thread\(s\) owned by a RESTED mailbox \(owner," 0 -- R
t "LV no NOTE about the hourly rail: 7 sends fit a run" "sends planned this run" 1 -- R
export RAMP_NOW=2026-11-12T18:05:00+00:00
t "LV the last run takes every nudge left and the whole remainder" "DECISION cold_remaining=20 followups_allowed=14 demos_this_run=20 audits_this_run=0 cap=20 used=0 followups_this_run=14" 0 -- R
t "LV …and the NOTE says one mailbox cannot physically send the 20 left in a run (nudges and K share them) — wait, never skip" "NOTE 20 sends planned this run from 1 cold mailbox\(es\) \(hey\): the hourly rail \(max_per_hour 6 per mailbox\) lets about 12 leave" 0 -- R
for i in $(seq 1 6); do sent 2026-11-12T14:$(printf %02d $i):00+00:00 lv$i@x.com followup; done     # 6 nudges and 6 cold already out today
for i in $(seq 1 6); do sent 2026-11-12T15:$(printf %02d $i):00+00:00 lvc$i@x.com; done
t "LV last run with 8 slots left: the 8 nudges and the cold SHARE them, the plan is 8 ≤ 12 — no hourly NOTE" "sends planned this run" 1 -- R
t "LV …DECISION reads the shared remainder" "DECISION cold_remaining=8 followups_allowed=8 demos_this_run=8 audits_this_run=0 cap=20 used=12 followups_this_run=8" 0 -- R
export CLAWBOT_CONFIG="$BASE_CFG"

unset RAMP_NOW
echo "----"; echo "passed=$P failed=$F"; [[ $F -eq 0 ]]
