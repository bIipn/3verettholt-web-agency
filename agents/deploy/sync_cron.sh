#!/usr/bin/env bash
# Keep the CLAWBOT-AGENCY crontab block equal to what agents/config.yaml says — ONE source for the
# schedule: outreach.ramp.run_hours_utc + send_window_utc.weekdays (the day runs), outreach.prospecting
# .run_hours_utc + cron_minute (the night runs). install_live.sh calls this with --force at go-live;
# run_mission.sh calls it after every pull, so a schedule change is: edit config, push, and the next run
# re-writes the crontab (2026-11-08: the move to Mon–Thu 14/16/18 UTC would otherwise have waited for a
# hand-run installer). Prints nothing with --quiet unless it changed something.
#
#   sync_cron.sh            # compare, install if different, say which
#   sync_cron.sh --force    # install even when equal (the installer)
#   sync_cron.sh --check    # compare only: exit 0 in sync, 1 different, 2 unreadable
#   sync_cron.sh --quiet    # with any of the above: speak only on a change or an error
# CLAWBOT_CRONTAB_FILE=<path> reads/writes that file instead of the user's crontab (tests).
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"
FORCE=0; CHECK=0; QUIET=0
for a in "$@"; do case "$a" in --force) FORCE=1;; --check) CHECK=1;; --quiet) QUIET=1;; *) echo "unknown flag: $a" >&2; exit 2;; esac; done
say() { (( QUIET )) || echo "$1"; }

read -r DAY_HOURS DAY_DOW NIGHT_HOURS NIGHT_MIN COLD <<<"$(python3 - <<'PY' 2>/dev/null
import os, yaml
o = yaml.safe_load(open(os.environ.get("CLAWBOT_CONFIG") or "agents/config.yaml"))["outreach"]
days = [int(d) for d in (o.get("send_window_utc") or {}).get("weekdays", [0, 1, 2, 3, 4])]
pro = o.get("prospecting") or {}
print(",".join(str(int(h)) for h in o["ramp"]["run_hours_utc"]),
      ",".join(str(d + 1) for d in days),                      # python Mon=0 → cron Mon=1
      ",".join(str(int(h)) for h in pro.get("run_hours_utc", [0, 3, 6, 9, 12])),
      int(pro.get("cron_minute", 30)),
      "off" if o.get("cold_outreach") is False else "on")
PY
)"
if [[ -z "${DAY_HOURS:-}" || -z "${DAY_DOW:-}" || -z "${NIGHT_HOURS:-}" ]]; then
  echo "sync_cron: could not read the run hours from agents/config.yaml" >&2; exit 2
fi

read_cron()  { if [[ -n "${CLAWBOT_CRONTAB_FILE:-}" ]]; then cat "$CLAWBOT_CRONTAB_FILE" 2>/dev/null || true; else crontab -l 2>/dev/null || true; fi; }
write_cron() { if [[ -n "${CLAWBOT_CRONTAB_FILE:-}" ]]; then cat > "$CLAWBOT_CRONTAB_FILE"; else crontab -; fi; }

MARK_BEGIN="# >>> CLAWBOT-AGENCY (managed by install_live.sh) >>>"
MARK_END="# <<< CLAWBOT-AGENCY <<<"
EXISTING="$(read_cron)"
OLD_BLOCK="$(printf '%s\n' "$EXISTING" | awk -v b="$MARK_BEGIN" -v e="$MARK_END" '$0==b{p=1} p{print} $0==e{p=0}')"
# the PATH the cron lines carry: the installer's shell PATH at go-live, kept so a re-sync from a cron
# environment (or a hand run from a leaner shell) never narrows what the missions can find
CRON_PATH="$(printf '%s\n' "$OLD_BLOCK" | grep -oE 'PATH=[^ ]+' | head -1)"
[[ -n "$CRON_PATH" ]] || CRON_PATH="PATH=$PATH"
# cold outreach off (config outreach.cold_outreach: false, the owner 2026-12-08): no day or night mission line —
# the reply gate, the watchdog and the mailbox checks stay
if [[ "${COLD:-on}" == off ]]; then
  DAY_LINE="# (day runs OFF: outreach.cold_outreach is false)"
  NIGHT_LINE="# (night prospecting OFF: outreach.cold_outreach is false)"
else
  DAY_LINE="0 $DAY_HOURS * * $DAY_DOW $CRON_PATH $DEPLOY_DIR/run_mission.sh MISSION.md daily"
  NIGHT_LINE="$NIGHT_MIN $NIGHT_HOURS * * * $CRON_PATH $DEPLOY_DIR/run_mission.sh PROSPECT_MISSION.md prospect"
fi
NEW_BLOCK="$MARK_BEGIN
# daily pipeline — send the night's queue, build+deploy more demos, send outreach. The runs on the sending
# weekdays (config outreach.ramp.run_hours_utc on send_window_utc.weekdays — the sending days, at
# $DAY_HOURS UTC, mornings in every US zone) share ONE budget: agents/ramp.py splits today's self-ramped
# cold cap across the runs left in the day; flock serializes them. Written by deploy/sync_cron.sh from
# config — edit config.yaml, not this block (the next mission run re-syncs it)
${DAY_LINE}
# night prospecting — the send window is closed: find Google-run prospects, build and check their demos,
# draft the email, queue them for the day (agents/PROSPECT_MISSION.md, send_queue.py). Every day, so a
# weekend night fills Monday's queue; a run stops once the queue holds queue_target. Hours from config
# outreach.prospecting.run_hours_utc; the last one ends before the first day run (run_mission.sh's clock)
${NIGHT_LINE}
# reply gate — python IMAP scan every 30 min; launches the selling mission ONLY if a prospect is waiting
*/30 * * * * $CRON_PATH $DEPLOY_DIR/run_reply_check.sh
# health watchdog — pings the owner ONLY when something is broken
30 17 * * 1-5 $CRON_PATH $DEPLOY_DIR/health_check.sh --notify
# 13:00 UTC weekdays: run_seed_probe.sh — the seed placement probe (OFF by config since 2026-10-04,
# outreach.seed.enabled; the script then sends nothing) plus the two reads that never mail anyone:
# verify_mailbox --own (can each of our addresses still receive at the MX?) and the DMARC report scan
0 13 * * 1-5 $CRON_PATH $DEPLOY_DIR/run_seed_probe.sh
$MARK_END"

if [[ "$OLD_BLOCK" == "$NEW_BLOCK" && $FORCE -eq 0 ]]; then
  say "cron in sync with config: day runs $DAY_HOURS UTC on cron days $DAY_DOW, night runs $NIGHT_HOURS UTC at :$NIGHT_MIN"
  exit 0
fi
if (( CHECK )); then
  echo "cron differs from config (day runs should be $DAY_HOURS UTC on cron days $DAY_DOW, night $NIGHT_HOURS at :$NIGHT_MIN) — run agents/deploy/sync_cron.sh"
  exit 1
fi
CLEANED="$(printf '%s\n' "$EXISTING" | awk -v b="$MARK_BEGIN" -v e="$MARK_END" '$0==b{skip=1} !skip{print} $0==e{skip=0}')"
if ! printf '%s\n%s\n' "$CLEANED" "$NEW_BLOCK" | write_cron; then
  echo "sync_cron: could not install the crontab" >&2; exit 2
fi
OLD_DAY="$(printf '%s\n' "$OLD_BLOCK" | grep -E 'run_mission\.sh MISSION\.md' | awk '{print $2" dow "$5}' | paste -sd ';' -)"
VERB=installed; [[ -n "$OLD_BLOCK" ]] && VERB=re-synced
echo "[$(date -u +%FT%TZ)] cron $VERB from config: day runs $DAY_HOURS UTC on cron days $DAY_DOW (was ${OLD_DAY:-none}), night runs $NIGHT_HOURS UTC at :$NIGHT_MIN"
exit 0
