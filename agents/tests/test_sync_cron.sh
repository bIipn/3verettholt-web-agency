#!/usr/bin/env bash
# sync_cron.sh — the crontab's CLAWBOT-AGENCY block follows agents/config.yaml: an old-shape block is
# rewritten, lines outside the markers are kept, the cron PATH is kept, a second run changes nothing,
# --check reports. Runs against a file (CLAWBOT_CRONTAB_FILE), never the user's crontab.
set -u
cd "$(dirname "$0")/../.."
P=0; F=0
t() { local name="$1" want="$2" inv="$3"; shift 4; local out; out="$("$@" 2>&1)"
  if grep -qE "$want" <<<"$out"; then [[ $inv == 0 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — found unwanted /$want/"; echo "$out" | head -8; F=$((F+1)); }
  else [[ $inv == 1 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — missing /$want/"; echo "$out" | head -12; F=$((F+1)); }; fi; }
export CLAWBOT_CRONTAB_FILE="$(mktemp)"
export CLAWBOT_CONFIG="$(mktemp -d)/config.yaml"
python3 - "$CLAWBOT_CONFIG" <<'PY'
import sys, yaml
c = yaml.safe_load(open("agents/config.yaml")); o = c["outreach"]
o["cold_outreach"] = True   # sections 1-4 test the full schedule; section 5 turns it off
o["send_window_utc"]["weekdays"] = [0, 1, 2, 3]; o["ramp"]["run_hours_utc"] = [14, 16, 18]
o["prospecting"]["run_hours_utc"] = [23, 2, 5, 8, 11]; o["prospecting"]["cron_minute"] = 30
yaml.safe_dump(c, open(sys.argv[1], "w"))
PY
cat > "$CLAWBOT_CRONTAB_FILE" <<'CRON'
MAILTO=""
0 13 * * * /home/owner/other/job.sh
# >>> CLAWBOT-AGENCY (managed by install_live.sh) >>>
# daily pipeline (old shape)
0 15 * * 1-5 PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin /home/you/agency/agents/deploy/run_mission.sh MISSION.md daily
0 18 * * 1-5 PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin /home/you/agency/agents/deploy/run_mission.sh MISSION.md daily
0 21 * * 1-5 PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin /home/you/agency/agents/deploy/run_mission.sh MISSION.md daily
30 0,3,6,9,12 * * * PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin /home/you/agency/agents/deploy/run_mission.sh PROSPECT_MISSION.md prospect
*/30 * * * * PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin /home/you/agency/agents/deploy/run_reply_check.sh
# <<< CLAWBOT-AGENCY <<<
CRON
echo "## 1. an old-shape block is rewritten from config"
t "1 --check says it differs" "cron differs from config" 0 -- bash agents/deploy/sync_cron.sh --check
t "1 the sync reports the change, old and new" "cron re-synced from config: day runs 14,16,18 UTC on cron days 1,2,3,4 \(was 15 dow 1-5;18 dow 1-5;21 dow 1-5\), night runs 23,2,5,8,11 UTC at :30" 0 -- bash agents/deploy/sync_cron.sh
t "1 the day line" "^0 14,16,18 \* \* 1,2,3,4 PATH=/usr/local/bin:/usr/bin:/bin:/home/owner/.npm-global/bin .*run_mission.sh MISSION.md daily$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 the night line" "^30 23,2,5,8,11 \* \* \* PATH=.*run_mission.sh PROSPECT_MISSION.md prospect$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 the old day lines are gone" "^0 15 \* \* 1-5" 1 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 lines outside the markers are kept" "^0 13 \* \* \* /home/owner/other/job.sh$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 MAILTO kept" '^MAILTO=""$' 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 the reply gate and the watchdog are in the block" "run_reply_check.sh" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "1 exactly one marker pair" "^2$" 0 -- bash -c 'grep -c "CLAWBOT-AGENCY" "$CLAWBOT_CRONTAB_FILE"'
echo "## 2. a second run is a no-op"
BEFORE="$(md5sum < "$CLAWBOT_CRONTAB_FILE")"
t "2 in sync" "cron in sync with config" 0 -- bash agents/deploy/sync_cron.sh
t "2 --quiet says nothing" "." 1 -- bash agents/deploy/sync_cron.sh --quiet
t "2 --check exits 0" "rc=0" 0 -- bash -c 'bash agents/deploy/sync_cron.sh --check >/dev/null; echo rc=$?'
[[ "$BEFORE" == "$(md5sum < "$CLAWBOT_CRONTAB_FILE")" ]] && { echo "PASS: 2 the file is unchanged"; P=$((P+1)); } || { echo "FAIL: 2 the file changed on a no-op"; F=$((F+1)); }
echo "## 3. a config change is picked up on the next sync"
python3 - "$CLAWBOT_CONFIG" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["ramp"]["run_hours_utc"] = [15, 18, 21]; c["outreach"]["send_window_utc"]["weekdays"] = [0, 1, 2, 3, 4]
yaml.safe_dump(c, open(sys.argv[1], "w"))
PY
t "3 re-synced to the new hours" "day runs 15,18,21 UTC on cron days 1,2,3,4,5 \(was 14,16,18 dow 1,2,3,4\)" 0 -- bash agents/deploy/sync_cron.sh --quiet
t "3 the day line follows" "^0 15,18,21 \* \* 1,2,3,4,5 PATH=" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
echo "## 4. an empty crontab gets the block installed"
: > "$CLAWBOT_CRONTAB_FILE"
t "4 installed" "cron installed from config" 0 -- bash agents/deploy/sync_cron.sh
t "4 with this shell's PATH when no block carried one" "PATH=$PATH " 0 -- cat "$CLAWBOT_CRONTAB_FILE"
echo "## 5. cold outreach off (outreach.cold_outreach: false, the owner 2026-12-08): no day or night mission, the rest stays"
python3 - "$CLAWBOT_CONFIG" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["cold_outreach"] = False
yaml.safe_dump(c, open(sys.argv[1], "w"))
PY
bash agents/deploy/sync_cron.sh --quiet >/dev/null
t "5 no day mission line" "^[^#].*run_mission.sh MISSION.md daily" 1 -- cat "$CLAWBOT_CRONTAB_FILE"
t "5 no night prospecting line" "^[^#].*run_mission.sh PROSPECT_MISSION.md prospect" 1 -- cat "$CLAWBOT_CRONTAB_FILE"
t "5 the block says why" "day runs OFF: outreach.cold_outreach is false" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "5 the reply gate stays" "^\*/30 \* \* \* \* .*run_reply_check.sh$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
t "5 the watchdog stays" "health_check.sh --notify$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
python3 - "$CLAWBOT_CONFIG" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])); c["outreach"]["cold_outreach"] = True
yaml.safe_dump(c, open(sys.argv[1], "w"))
PY
bash agents/deploy/sync_cron.sh --quiet >/dev/null
t "5 true brings the day and night runs back" "run_mission.sh PROSPECT_MISSION.md prospect$" 0 -- cat "$CLAWBOT_CRONTAB_FILE"
rm -f "$CLAWBOT_CRONTAB_FILE"; rm -rf "$(dirname "$CLAWBOT_CONFIG")"
echo "----"; echo "passed=$P failed=$F"; [[ $F -eq 0 ]]
