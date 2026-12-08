#!/usr/bin/env bash
# run_mission.sh — the wrapper around the headless `claude -p`: this run's exit is classified by THIS run's
# log lines (the per-day log holds every run), a bare 429 is not a usage limit, the prompt opens with the
# run clock, the hard stop kills a run that works past its slot, a 2h lock wait is notified, and nothing
# here touches git, the network or Telegram (a stub notify.py records what would have been sent).
set -u
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
V="$(mktemp -d)"                         # a vault with no .git: the pull/push blocks are skipped
mkdir -p "$V/agents/deploy" "$V/agents/state"
cp "$HERE/agents/deploy/run_mission.sh" "$V/agents/deploy/run_mission.sh"
printf '{}\n' > "$V/agents/deploy/claude-settings.agency.json"
printf 'Do the mission.\n' > "$V/agents/MISSION.md"
cat > "$V/agents/notify.py" <<'PY'
import sys, pathlib
pathlib.Path("agents/state/notified.log").open("a").write(" ".join(sys.argv[1:]).replace("\n", " ") + "\n")
PY
FAKE="$V/fake-claude"; export CLAUDE_BIN="$FAKE"
P=0; F=0
t() { local name="$1" want="$2" inv="$3"; shift 4; local out; out="$("$@" 2>&1)"
  if grep -qE "$want" <<<"$out"; then [[ $inv == 0 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — found unwanted /$want/"; echo "$out" | head -8; F=$((F+1)); }
  else [[ $inv == 1 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — missing /$want/"; echo "$out" | head -12; F=$((F+1)); }; fi; }
fake() { # fake <rc> <text…>: the claude stand-in prints the first line of its -p prompt, then the text, exits rc
  local rc="$1"; shift
  printf '#!/usr/bin/env bash\nwhile [[ $# -gt 0 ]]; do [[ "$1" == -p ]] && { printf "%%s\\n" "${2%%%%$'"'"'\\n'"'"'*}"; shift; }; shift; done\nprintf "%%s\\n" "%s"; exit %s\n' "$*" "$rc" > "$FAKE"
  chmod +x "$FAKE"
}
run() { (cd "$V" && bash agents/deploy/run_mission.sh MISSION.md daily; echo "wrapper rc=$?"); }
LOG="$V/agents/state/mission_runs/daily-$(date -u +%Y%m%d).log"
NOTE="$V/agents/state/notified.log"

echo "## 1. a usage-limited run"
fake 1 "Claude AI usage limit reached|1762617600"
run >/dev/null
t "1 the prompt opened with the run clock (the model can check date -u against a real stop)" "^RUN CLOCK: this run started at [0-9:]+ UTC and is killed at [0-9:]+ UTC" 0 -- cat "$LOG"
t "1 classified usage-limited" "usage-limited; resting" 0 -- cat "$LOG"
t "1 …and Telegram told so" "usage-limited" 0 -- cat "$NOTE"
t "1 the wrapper exits 0" "wrapper rc=0" 0 -- run

echo "## 2. a later run the same day that crashed for another reason — classified by ITS lines, not the 15:00 run's"
: > "$NOTE"; fake 1 "Error: spawn ENOMEM"
run >/dev/null
t "2 not usage-limited (the earlier chunk's text is not this run's)" "run failed \(rc=1\)" 0 -- cat "$NOTE"
t "2 …not usage-limited" "usage-limited" 1 -- cat "$NOTE"

echo "## 3. a login failure after a usage-limited run is still a login failure"
: > "$NOTE"; fake 1 "Failed to authenticate. Please run /login"
run >/dev/null
t "3 the login alert fires (it was hidden behind the limit branch before)" "Claude login expired" 0 -- cat "$NOTE"

echo "## 4. a bare 429 in a phone number is not a usage limit"
: > "$NOTE"; fake 1 "Sent to Blue Oak Farm (555) 429-1234 — DEMO_OK" "Error: something else"
run >/dev/null
t "4 run failed, not usage-limited" "run failed \(rc=1\)" 0 -- cat "$NOTE"
: > "$NOTE"; fake 1 "API Error: 429 {\"type\":\"rate_limit_error\"}"
run >/dev/null
t "4 …but the API's own 429 is" "usage-limited" 0 -- cat "$NOTE"

echo "## 5. the hard stop"
: > "$NOTE"
printf '#!/usr/bin/env bash\necho working; sleep 30; echo never\n' > "$FAKE"; chmod +x "$FAKE"
export CLAWBOT_MAX_MIN=0 CLAWBOT_MIN_LEFT_S=2
run >/dev/null
unset CLAWBOT_MAX_MIN CLAWBOT_MIN_LEFT_S
t "5 a run that works past its slot is stopped (rc 124 → hard stop line)" "hard stop: still working at the 0-minute limit" 0 -- cat "$LOG"
t "5 …and Telegram told so" "hard stop" 0 -- cat "$NOTE"
t "5 …the footer is written, so the health check reads a finished run" "done rc=124" 0 -- cat "$LOG"
t "5 …a clean run is not" "never" 1 -- cat "$LOG"

echo "## 6. the lock: a 2h wait that gives up is notified, and the clock runs from the fire"
: > "$NOTE"; fake 0 "fine"
( exec 9>"$V/agents/state/agency.lock"; flock 9; sleep 4 ) &
sleep 0.3
export CLAWBOT_LOCK_WAIT_S=1
run >/dev/null
unset CLAWBOT_LOCK_WAIT_S
wait
t "6 the skipped run is in the log" "still running after 2h wait; skipping" 0 -- cat "$LOG"
t "6 …and Telegram told so" "skipped.*Waited 2h on agency.lock" 0 -- cat "$NOTE"

echo "## 7. a clean run"
: > "$NOTE"; fake 0 "Done: 12 sent."
run >/dev/null
t "7 nothing notified" "." 1 -- cat "$NOTE"
t "7 footer rc=0" "done rc=0" 0 -- tail -1 "$LOG"

echo "## 8. the heartbeat ping is one GET, only when HEARTBEAT_URL is set, only for the day run"
PINGS="$V/pings"; : > "$PINGS"
mkdir -p "$V/bin"; printf '#!/usr/bin/env bash\necho "$@" >> "%s"\n' "$PINGS" > "$V/bin/curl"; chmod +x "$V/bin/curl"
( cd "$V" && PATH="$V/bin:$PATH" HEARTBEAT_URL="https://hc-ping.com/test-uuid" bash agents/deploy/run_mission.sh MISSION.md daily ) >/dev/null
t "8 the day run pinged the URL" "https://hc-ping.com/test-uuid" 0 -- cat "$PINGS"
: > "$PINGS"
( cd "$V" && PATH="$V/bin:$PATH" HEARTBEAT_URL="https://hc-ping.com/test-uuid" bash agents/deploy/run_mission.sh MISSION.md prospect ) >/dev/null
t "8 the night run does not" "hc-ping" 1 -- cat "$PINGS"
( cd "$V" && PATH="$V/bin:$PATH" bash agents/deploy/run_mission.sh MISSION.md daily ) >/dev/null
t "8 no URL, no ping" "hc-ping" 1 -- cat "$PINGS"

echo "## 9. the hard stop reads the next cron fire from config.yaml (ten minutes before it)"
: > "$NOTE"; fake 0 "fine"
python3 - "$V" <<'PY'
import sys, datetime as dt, yaml, pathlib
now = dt.datetime.now(dt.timezone.utc)
nxt = now + dt.timedelta(minutes=100)
cfg = {"outreach": {"send_window_utc": {"weekdays": [0, 1, 2, 3, 4, 5, 6]}, "ramp": {"run_hours_utc": [nxt.hour]},
                    "prospecting": {"run_hours_utc": [], "cron_minute": 30}}}
pathlib.Path(sys.argv[1], "agents", "config.yaml").write_text(yaml.safe_dump(cfg))
PY
run >/dev/null
t "9 with the next fire 40–100 minutes away, the clock stops ten minutes before it (not 165)" "RUN CLOCK: .*\(([2-8][0-9]) minutes from now\)" 0 -- tail -3 "$LOG"
rm -f "$V/agents/config.yaml"
run >/dev/null
t "9 …without a config the cap of 165 holds" "RUN CLOCK: .*\(16[0-5] minutes from now\)" 0 -- tail -3 "$LOG"

echo "## 10. the DAY mission also stops at the send window's close (2026-11-08 review: the 18:00 run ran 45 min past it); the night mission does not"
: > "$NOTE"; fake 0 "fine"
python3 - "$V" <<'PY'
import sys, datetime as dt, yaml, pathlib
now = dt.datetime.now(dt.timezone.utc)
close = (now + dt.timedelta(minutes=15)).replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)   # 16–75 min away
cfg = {"outreach": {"send_window_utc": {"weekdays": [0, 1, 2, 3, 4, 5, 6], "start_hour": 0, "end_hour": (close.hour - 1) % 24},
                    "ramp": {"run_hours_utc": []}, "prospecting": {"run_hours_utc": [], "cron_minute": 30}}}
pathlib.Path(sys.argv[1], "agents", "config.yaml").write_text(yaml.safe_dump(cfg))
PY
run >/dev/null
# 19: the 20-minute floor (run_mission.sh SLOT) minus the second that can tick between T0 and LEFT
t "10 the day run's clock ends ten minutes before the window closes (19–65 minutes, never 165)" "RUN CLOCK: .*\((19|20|[2-5][0-9]|6[0-5]) minutes from now\)" 0 -- tail -3 "$LOG"
( cd "$V" && bash agents/deploy/run_mission.sh MISSION.md prospect ) >/dev/null
t "10 …the night run on the same config keeps the 165 cap (the window is not its boundary)" "RUN CLOCK: .*\(16[0-5] minutes from now\)" 0 -- tail -3 "$V/agents/state/mission_runs/prospect-$(date -u +%Y%m%d).log"
rm -f "$V/agents/config.yaml"

rm -rf "$V"
echo "----"; echo "passed=$P failed=$F"; [[ $F -eq 0 ]]
