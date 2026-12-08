#!/usr/bin/env bash
# Agency health check — deterministic status, safe to paste anywhere (prints
# counts and ages, NEVER addresses, tokens, or message content).
#
#   agents/deploy/health_check.sh            # print status, exit 0 healthy / 1 not
#   agents/deploy/health_check.sh --notify   # additionally ping the owner ONLY if unhealthy
#
# This is the Live-Ops Engineer's instrument (see agents/LIVE_OPS.md): "is it
# live?" is answered by THIS output, never by feelings.
set -uo pipefail
shopt -s nullglob

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"
NOTIFY=0; [[ "${1:-}" == "--notify" ]] && NOTIFY=1

FAILS=0
REPORT=""
say() { REPORT+="$1"$'\n'; }
row() { # row <name> <OK|FAIL|INFO|WARN> <detail>
  [[ "$2" == "FAIL" ]] && FAILS=$((FAILS+1))
  say "$(printf '%-11s %-5s %s' "$1" "$2" "$3")"
}
age_min() { # minutes since file mtime, or "-" if missing
  [[ -f "$1" ]] || { echo "-"; return; }
  echo $(( ( $(date +%s) - $(stat -c %Y "$1") ) / 60 ))
}
newest() { [[ $# -eq 0 ]] && return 0; ls -t "$@" 2>/dev/null | head -1; }  # nullglob: no match = no args
lock_free() { ( exec 8>"$AGENTS_DIR_LOCAL/state/agency.lock"; flock -n 8 ) 2>/dev/null; }   # 0 = no mission holds the lock
last_chunk() { awk '/^===== /{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$1"; }   # the newest run's lines of a per-day log

# code
BR="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
row code INFO "$BR @ $(git log -1 --format='%h %cr' 2>/dev/null || echo '?')"

# cron
CRON="$(crontab -l 2>/dev/null || true)"
if grep -q "CLAWBOT-AGENCY" <<<"$CRON" && grep -q "run_mission.sh MISSION.md" <<<"$CRON" \
   && grep -q "run_reply_check.sh" <<<"$CRON"; then
  row cron OK "agency block installed"
else
  row cron FAIL "CLAWBOT-AGENCY block missing — run agents/deploy/install_live.sh"
fi

# claude binary
CB="${CLAUDE_BIN:-$(command -v claude || true)}"
if [[ -z "$CB" ]]; then
  for c in "$HOME/.claude/local/claude" "$HOME/.local/bin/claude" \
           "$HOME/.npm-global/bin/claude" /usr/local/bin/claude \
           "$HOME"/.nvm/versions/node/*/bin/claude; do
    [[ -x "$c" ]] && { CB="$c"; break; }
  done
fi
[[ -n "$CB" ]] && row claude OK "$("$CB" --version 2>/dev/null | head -1 || echo found)" \
               || row claude FAIL "binary not found (set CLAUDE_BIN)"

# env (names only — values never printed)
if [[ -f "$DEPLOY_DIR/clawbot.env" ]]; then
  MISSING="$(bash -c 'set -a; source "$0" >/dev/null 2>&1; set +a
    for v in SMTP_PASSWORD VERCEL_TOKEN STRIPE_SECRET_KEY GITHUB_TOKEN TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID; do
      [[ -z "${!v:-}" ]] && printf "%s " "$v"; done' "$DEPLOY_DIR/clawbot.env")"
  if [[ -z "$MISSING" ]]; then row env OK "all expected keys set"
  elif grep -q TELEGRAM <<<"$MISSING"; then row env FAIL "unset: $MISSING— notify.py needs both TELEGRAM_* keys; without them every alert in this report, this one included, reaches no phone"
  else row env WARN "unset: $MISSING(that leg refuses until set)"; fi
else
  row env FAIL "deploy/clawbot.env missing"
fi

# the schedule, from config (install_live.sh writes the crontab from the same lists): the day hours for the
# texts below, and whether the silent-day watch applies now — a sending weekday (send_window_utc.weekdays)
# once the first run (min of outreach.ramp.run_hours_utc) has had half an hour to start
read -r DW_STATE DAY_HOURS_TXT <<<"$(python3 - <<'PY' 2>/dev/null || echo "skip ?"
import datetime as dt, yaml
o = (yaml.safe_load(open("agents/config.yaml")) or {}).get("outreach") or {}
hours = sorted(int(h) for h in ((o.get("ramp") or {}).get("run_hours_utc") or []))
days = [int(d) for d in ((o.get("send_window_utc") or {}).get("weekdays") or [0, 1, 2, 3, 4])]
now = dt.datetime.now(dt.timezone.utc)
txt = "/".join(f"{h:02d}:00" for h in hours) or "?"
go = bool(hours) and now.weekday() in days and now >= now.replace(hour=hours[0], minute=30, second=0, microsecond=0)
print(("go" if go else "skip") + " " + txt)
PY
)"
DAYWATCH="$DW_STATE"

# daily mission
DLOG="$(newest "$AGENTS_DIR_LOCAL"/state/mission_runs/daily-*.log)"
if [[ -n "$DLOG" ]]; then
  # the NEWEST run's exit code (the per-day log holds every run; the whole-file grep read an 18:00 crash by
  # the 15:00 run's text). No footer = running — unless nobody holds the lock: every line after the header
  # is written with the lock held and the footer before it is released, so "no footer + lock free" is a run
  # that died mid-flight (a reboot, an OOM kill, kill -9) and used to read OK rc=running forever
  DCHUNK="$(last_chunk "$DLOG")"
  LAST_RC="$(grep -o 'done rc=[0-9]*' <<<"$DCHUNK" | tail -1 | cut -d= -f2)"
  if [[ -z "${LAST_RC:-}" ]] && (( $(age_min "$DLOG") >= 5 )) && lock_free; then
    row daily FAIL "last log ${DLOG##*/}, $(age_min "$DLOG")m ago, no 'done rc=' footer and no mission holds agency.lock — the run died mid-flight (reboot / killed wrapper): tail agents/state/mission_runs/${DLOG##*/}"
  else
    DETAIL="last log ${DLOG##*/}, $(age_min "$DLOG")m ago, rc=${LAST_RC:-running}"
    if [[ -n "${LAST_RC:-}" && "$LAST_RC" != 0 ]]; then
      grep -qi 'usage.limited' <<<"$DCHUNK" && row daily WARN "$DETAIL (usage-limited — resumes on next fire)" \
                                            || row daily FAIL "$DETAIL — read the log"
    else
      row daily OK "$DETAIL"
    fi
  fi
else
  row daily INFO "never ran yet (fires on the sending weekdays at $DAY_HOURS_TXT UTC, or install_live.sh --now)"
fi

# the silent sending day: cron did not fire, a run waited two hours on the agency
# lock and skipped, or a run finished without sending. The rows above only read
# the newest log's exit code, so a sending day with NO run at all would look OK
# (found 2026-11-08 while misreading two quiet Saturdays, 10-31 and 11-07, as
# missing Fridays — a false alarm, but the gap it exposed is real).
# On a sending weekday (config send_window_utc.weekdays) once the first run
# (min of outreach.ramp.run_hours_utc) has had half an hour to start.
if [[ "$DAYWATCH" == go* ]]; then
  TLOG="$AGENTS_DIR_LOCAL/state/mission_runs/daily-$(date -u +%Y%m%d).log"
  OUT_TODAY="$(python3 - <<'PY' 2>/dev/null || echo "?"
import json, datetime, pathlib
p = pathlib.Path("agents/state/outreach_sent.jsonl")
today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
n = 0
if p.exists():
    for l in p.read_text().splitlines():
        try: r = json.loads(l)
        except Exception: continue
        if r.get("sent") and r.get("ts", "")[:10] == today and (r.get("mode") or "cold") in ("cold", "followup"): n += 1
print(n)
PY
)"
  if [[ ! -f "$TLOG" ]]; then
    row day-watch FAIL "no day run has started today ($(date -u +%H:%M) UTC on a sending weekday; cron fires $DAY_HOURS_TXT) — on the VPS: crontab -l | grep MISSION.md; systemctl status cron; ls agents/state/mission_runs/"
  elif ! grep -q 'done rc=' "$TLOG"; then
    if grep -q 'still running after 2h wait; skipping' "$TLOG"; then
      row day-watch FAIL "today's day run waited 2h on the agency lock and skipped — a night run overran: ps -ef | grep -c 'claude -p'; tail agents/state/mission_runs/prospect-$(date -u +%Y%m%d).log"
    elif (( $(age_min "$TLOG") >= 5 )) && lock_free; then
      row day-watch FAIL "today's day run has no 'done rc=' footer and no mission holds agency.lock — it died mid-flight (reboot / killed wrapper) $(age_min "$TLOG")m after its last line: tail agents/state/mission_runs/daily-$(date -u +%Y%m%d).log"
    else
      row day-watch INFO "today's first day run is still in progress ($(age_min "$TLOG")m since its last line)"
    fi
  elif [[ "$OUT_TODAY" == "0" ]]; then
    row day-watch FAIL "a day run finished today with 0 cold/follow-up sends — tail agents/state/mission_runs/daily-$(date -u +%Y%m%d).log (usage-limited? every send refused?)"
  elif [[ "$OUT_TODAY" == "?" ]]; then
    row day-watch WARN "could not count today's sends (agents/state/outreach_sent.jsonl)"
  else
    row day-watch OK "$OUT_TODAY cold/follow-up sends so far today"
  fi
fi

# night prospecting (PROSPECT_MISSION.md, daily at config outreach.prospecting.run_hours_utc) and the queue it fills
NLOG="$(newest "$AGENTS_DIR_LOCAL"/state/mission_runs/prospect-*.log)"
if ! grep -q "run_mission.sh PROSPECT_MISSION.md" <<<"$CRON"; then
  row night FAIL "night prospecting is not in cron — re-run agents/deploy/install_live.sh --no-smoke"
elif [[ -n "$NLOG" ]]; then
  NCHUNK="$(last_chunk "$NLOG")"
  NRC="$(grep -o 'done rc=[0-9]*' <<<"$NCHUNK" | tail -1 | cut -d= -f2)"
  NDET="last log ${NLOG##*/}, $(age_min "$NLOG")m ago, rc=${NRC:-running}"
  if [[ -z "${NRC:-}" ]] && (( $(age_min "$NLOG") >= 5 )) && lock_free; then
    row night FAIL "$NDET — no 'done rc=' footer and no mission holds agency.lock: the run died mid-flight (reboot / killed wrapper): tail agents/state/mission_runs/${NLOG##*/}"
  elif [[ -n "${NRC:-}" && "$NRC" != 0 ]]; then
    grep -qi 'usage.limited' <<<"$NCHUNK" && row night WARN "$NDET (usage-limited — resumes on next fire)" || row night FAIL "$NDET — read the log"
  else
    row night OK "$NDET"
  fi
else
  row night INFO "never ran yet (fires daily at the hours in config outreach.prospecting.run_hours_utc)"
fi

# vault sync — run_mission.sh logs a conflicting pull (backed out, stale code) or a rejected push and goes on;
# both repeat every run until a human resolves them, so the newest run logs are read for either line
SYNC_LINE="$( { [[ -n "${DCHUNK:-}" ]] && printf '%s' "$DCHUNK"; [[ -n "${NCHUNK:-}" ]] && printf '%s' "$NCHUNK"; } | grep -E 'git (pull|push) failed' | tail -1)"
if [[ -n "$SYNC_LINE" ]]; then
  row vault WARN "the newest run logged '${SYNC_LINE#*: }' — on the VPS: git status; git pull --no-rebase origin $BR; git push (LIVE_OPS: Mission git push rejected)"
else
  row vault OK "pull/push clean in the newest run logs"
fi
QN="$(python3 agents/send_queue.py --count 2>/dev/null || echo '?')"
QT="$(python3 -c 'import yaml; print(int(((yaml.safe_load(open("agents/config.yaml")) or {}).get("outreach", {}).get("prospecting") or {}).get("queue_target", 60)))' 2>/dev/null || echo 60)"
case "$QN" in
  ''|*[!0-9]*) row queue WARN "could not read the queue (python3 agents/send_queue.py)";;
  *) if (( QN >= QT )); then row queue OK "$QN demos built, checked and ready to send (target $QT)"
     else row queue WARN "$QN demos ready of $QT wanted — the night shift is behind (python3 agents/send_queue.py)"; fi;;
esac

# claude auth — the failure that silently ate Aug 24-28, Sep 28 and Oct 29:
# every cron run died on a lapsed `claude /login` sign-in. Says which credential
# the cron runs sign in with (claude auth status, in their environment), and
# FAILs when the newest run died on it. That check reads only the newest run's
# chunk of the log, and ONLY when that run actually failed (rc!=0) — a healthy
# run that QUOTES an old auth error in its own report must not trip the alarm
# (false positive caught live 2026-08-29: the mission's post-mortem quoted the
# error verbatim). Same pattern as run_mission.sh, plus the line it writes when
# it diagnoses one. The lasting fix is the one-year Max token (save_claude_token.sh).
AUTH_RE='failed to authenticate|oauth.*(expired|revoked)|login expired|please run /login|not logged in|claude login expired'
TOKEN_FIX="claude setup-token, then bash agents/deploy/save_claude_token.sh"
AUTH_INFO="?|"
if [[ -n "$CB" ]]; then
  AUTH_INFO="$( [[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env" >/dev/null 2>&1; set +a; }
                unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
                M="$(timeout 20 "$CB" auth status 2>/dev/null | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("authMethod") or "none")
except Exception: print("?")' 2>/dev/null)"
                printf '%s|%s' "${M:-?}" "${CLAUDE_CODE_OAUTH_TOKEN_SAVED:-}" )"
fi
A_METHOD="${AUTH_INFO%%|*}"; A_SAVED="${AUTH_INFO#*|}"
case "$A_METHOD" in
  oauth_token)
    A_ST=OK; A_TXT="cron runs sign in with the one-year Max token (clawbot.env)"
    if [[ -n "$A_SAVED" ]]; then
      A_DAYS=$(( ( $(date +%s) - $(date -d "$A_SAVED" +%s 2>/dev/null || date +%s) ) / 86400 ))
      A_TXT+=", saved $A_SAVED"
      (( A_DAYS >= 330 )) && { A_ST=WARN; A_TXT+=" — about $(( 365 - A_DAYS ))d left: $TOKEN_FIX"; }
    fi ;;
  claude.ai)
    A_ST=INFO; A_TXT="cron runs sign in with the claude /login session — it lapses every few weeks; a one-year token ends that: $TOKEN_FIX" ;;
  none)
    A_ST=FAIL; A_TXT="not signed in — every run dies: $TOKEN_FIX (or claude /login)" ;;
  api_key|api_key_helper)
    A_ST=FAIL; A_TXT="$A_METHOD would be used — the metered API, never the Max subscription: remove it" ;;
  *)
    A_ST=INFO; A_TXT="could not read claude auth status" ;;
esac
if [[ -n "${DLOG:-}" && -f "${DLOG:-}" ]]; then
  LAST_CHUNK="$(awk '/^===== /{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$DLOG")"
  CHUNK_RC="$(grep -o 'done rc=[0-9]*' <<<"$LAST_CHUNK" | tail -1 | cut -d= -f2)"
  if [[ -n "$CHUNK_RC" && "$CHUNK_RC" != 0 ]] && grep -qiE "$AUTH_RE" <<<"$LAST_CHUNK"; then
    if [[ "$A_METHOD" == oauth_token && "$AGENTS_DIR_LOCAL/state/claude_token_saved" -nt "$DLOG" ]]; then
      A_ST=WARN; A_TXT="the newest run (${DLOG##*/}) died on the Claude login before the token was saved — the next run proves it · $A_TXT"
    elif [[ "$A_METHOD" == oauth_token ]]; then
      A_ST=FAIL; A_TXT="the newest run (rc=$CHUNK_RC, ${DLOG##*/}) died on the Claude login with the one-year token in place — it was refused: $TOKEN_FIX for a new one"
    else
      A_ST=FAIL; A_TXT="the newest run (rc=$CHUNK_RC, ${DLOG##*/}) died on the Claude login — $TOKEN_FIX (a year) or claude /login (weeks), then re-run the mission"
    fi
  fi
fi
row auth "$A_ST" "$A_TXT"

# reply gate (fires every 30 min; stale >90 min with cron installed = dead)
GLOG="$(newest "$AGENTS_DIR_LOCAL"/state/mission_runs/reply-gate-*.log)"
if [[ -n "$GLOG" ]]; then
  GAGE="$(age_min "$GLOG")"
  if grep -q "CLAWBOT-AGENCY" <<<"$CRON" && [[ "$GAGE" != "-" && "$GAGE" -gt 90 ]]; then
    row reply-gate FAIL "last activity ${GAGE}m ago (should be <=30m) — check cron"
  else
    row reply-gate OK "last activity ${GAGE}m ago"
  fi
else
  row reply-gate INFO "no runs yet"
fi

# pending replies (state only — no IMAP, no addresses)
PEND="$(python3 agents/check_replies.py --pending --count 2>/dev/null || echo '?')"
[[ "$PEND" == "0" ]] && row pending OK "0 prospects waiting on us" \
                      || row pending WARN "$PEND prospect(s) waiting — reply mission should fire within 30m"

# held replies — an ambiguous STOP the machine refuses to judge; the owner decides
HELD="$(python3 agents/check_replies.py --held --count 2>/dev/null || echo '?')"
[[ "$HELD" == "0" ]] && row held OK "0 ambiguous opt-outs" \
                      || row held WARN "$HELD held repl(y/ies) — python3 agents/check_replies.py --held, then --clear-hold / --confirm-optout"

# warm-up — young / spam-held mailboxes earning the inbox (agents/warmup.py).
# Needs SEED_INBOXES, which lives in clawbot.env: without it every mailbox
# reads "established" while the gate is still warming (review 2026-09-18).
WU="$(bash -c 'set -a; source "$0" >/dev/null 2>&1; set +a; python3 agents/warmup.py --status --brief' "$DEPLOY_DIR/clawbot.env" 2>/dev/null || echo '?')"
case "$WU" in
  "warm-up off"*) row warmup OK "off by config since 2026-10-04 (no test mail; every mailbox sends at its ramp cap)";;
  "0 warming"*UNREADABLE*) row warmup WARN "${WU#*UNREADABLE }";;
  "0 warming"*) row warmup OK "every mailbox is established";;
  '?'|'') row warmup WARN "could not read warm-up state (python3 agents/warmup.py --status)";;
  *UNREADABLE*) row warmup WARN "$WU";;
  *) row warmup INFO "$WU";;
esac

# payments — paid links waiting on the delivery mission (counts only; no names).
# The count is state-only, so it is read even when the key is gone.
KEYSET=0
bash -c 'set -a; source "$0" >/dev/null 2>&1; [[ -n "${STRIPE_SECRET_KEY:-}" ]]' "$DEPLOY_DIR/clawbot.env" 2>/dev/null && KEYSET=1
PAID="$(python3 agents/check_payments.py --pending --count 2>/dev/null || echo '?')"
case "$PAID" in
  0) [[ $KEYSET -eq 1 ]] && row payments OK "0 paid links awaiting delivery" \
                         || row payments INFO "STRIPE_SECRET_KEY unset — new payments are not being watched";;
  ''|*[!0-9]*) row payments WARN "could not read payments state (python3 agents/check_payments.py --status)";;
  *) [[ $KEYSET -eq 1 ]] && row payments WARN "$PAID paid link(s) awaiting the delivery mission (fires within 30m)" \
                         || row payments WARN "$PAID paid link(s) awaiting delivery — and STRIPE_SECRET_KEY is unset";;
esac

# launches — client sites going onto their own domains (agents/launch_site.py)
LB="$(python3 agents/launch_site.py --status --brief 2>/dev/null || echo "?")"
LP="$(python3 agents/launch_site.py --pending --count 2>/dev/null || echo '?')"
case "$LP" in
  0) row launches INFO "$LB";;
  ''|*[!0-9]*) row launches WARN "could not read launch state (python3 agents/launch_site.py --status)";;
  *) row launches WARN "$LB — $LP step(s) awaiting the reply mission (fires within 30m)";;
esac

# cron vs ramp: the ramp splits the day's budget across outreach.ramp.run_hours_utc;
# if the crontab fires at different hours the split is wrong (drift = FAIL)
DRIFT="$(CRON_TEXT="$CRON" python3 - <<'HCPY' 2>/dev/null
import os, re, yaml
cron = os.environ.get("CRON_TEXT", "")
cfg = yaml.safe_load(open("agents/config.yaml")); o = cfg.get("outreach", {})
want = sorted(int(h) for h in (o.get("ramp", {}).get("run_hours_utc") or []))
want_dow = sorted(int(d) + 1 for d in ((o.get("send_window_utc") or {}).get("weekdays") or [0, 1, 2, 3, 4]))
pro = o.get("prospecting") or {}
want_n = sorted(int(h) for h in (pro.get("run_hours_utc") or []))
def hours(field):
    out = set()
    for part in field.split(","):
        if "/" in part:                       # 15/18/21 (the old form) or */3
            a, step = part.split("/", 1)
            start = 0 if a == "*" else int(a)
            out |= set(range(start, 24, int(step)))
        elif "-" in part:
            a, b = part.split("-", 1); out |= set(range(int(a), int(b) + 1))
        elif part.strip().isdigit():
            out.add(int(part))
    return sorted(out)
have = have_dow = None
for m in re.finditer(r"^\s*\d+\s+(\S+)\s+\S+\s+\S+\s+(\S+)\s+.*run_mission\.sh MISSION\.md", cron, re.M):
    have = sorted(set(have or []) | set(hours(m.group(1))))
    have_dow = sorted(set(have_dow or []) | set(hours(m.group(2)) if m.group(2) != "*" else range(0, 7)))
have_n = None
for m in re.finditer(r"^\s*\d+\s+(\S+)\s+\S+\s+\S+\s+\S+\s+.*run_mission\.sh PROSPECT_MISSION\.md", cron, re.M):
    have_n = sorted(set(have_n or []) | set(hours(m.group(1))))
if have is None: print("INFO|no daily MISSION lines in crontab")
elif have != want: print(f"FAIL|cron fires the day runs at {have} UTC but config run_hours_utc is {want} — re-run install_live.sh --no-smoke")
elif have_dow != want_dow: print(f"FAIL|cron fires the day runs on days {have_dow} (cron, Mon=1) but config send_window_utc.weekdays says {want_dow} — re-run install_live.sh --no-smoke")
elif have_n is not None and want_n and have_n != want_n: print(f"FAIL|cron fires the night runs at {have_n} UTC but config prospecting.run_hours_utc is {want_n} — re-run install_live.sh --no-smoke")
else: print(f"OK|cron = config: day runs {have} UTC on cron days {have_dow}" + (f", night runs {have_n} UTC" if have_n else ""))
HCPY
)"
[[ -z "$DRIFT" ]] && DRIFT="INFO|could not compare cron with run_hours_utc"
row run-hours "${DRIFT%%|*}" "${DRIFT#*|}"

# mission lock
exec 9>"$AGENTS_DIR_LOCAL/state/agency.lock"
if flock -n 9; then row mission INFO "idle (no mission running now)"; flock -u 9
else row mission INFO "a mission is RUNNING right now"; fi

# sends (counts only)
row sends INFO "$(python3 - <<'PY' 2>/dev/null || echo "no state yet"
import json, datetime, pathlib
p = pathlib.Path("agents/state/outreach_sent.jsonl")
if not p.exists(): print("none yet"); raise SystemExit
rs = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
sent = [r for r in rs if r.get("sent")]
today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
t = [r for r in sent if r.get("ts","")[:10] == today]
# seed probes and warm-up notes go to inboxes the owner owns — never prospects —
# so they are counted apart from the cold budget the ramp meters
mode = lambda r: r.get("mode") or "cold"
cold = sum(1 for r in t if mode(r) == "cold")
fu = sum(1 for r in t if mode(r) == "followup")
rep = sum(1 for r in t if mode(r) == "reply")
seed = sum(1 for r in t if mode(r) == "seed")
seed_ever = sum(1 for r in sent if mode(r) == "seed")
last = max((r.get("ts","") for r in sent), default="never")
print(f"{len(sent) - seed_ever} real sends ever (+{seed_ever} seed/warm-up); today {cold} cold · {fu} follow-ups · {rep} replies · {seed} seed/warm-up; last {last[:16]}")
PY
)"

# tailscale — Your Name's SSH door. A silently expiring node key locks him out
# of the box (learned live: key expired 2026-08-22, no warning reached him).
if command -v tailscale >/dev/null 2>&1; then
  TS_ROW="$(python3 - <<'PY' 2>/dev/null
import json, subprocess, datetime
try:
    s = json.loads(subprocess.run(["tailscale", "status", "--json"],
                                  capture_output=True, text=True, timeout=10).stdout)
    self_ = s.get("Self") or {}
    exp = self_.get("KeyExpiry")
    running = s.get("BackendState") == "Running"
    if not exp:
        print("OK|connected, key never expires" if running
              else "WARN|key never expires but backend not Running")
    else:
        d = datetime.datetime.fromisoformat(exp.replace("Z", "+00:00"))
        left = (d - datetime.datetime.now(datetime.timezone.utc)).days
        if left < 0:
            print(f"FAIL|node key EXPIRED {-left}d ago — Your Name's SSH door is locked: "
                  "disable key expiry in the Tailscale admin console, then "
                  "sudo tailscale up --force-reauth")
        elif left <= 14:
            print(f"WARN|node key expires in {left}d — disable key expiry in the "
                  "Tailscale admin console (Machines -> this box -> Disable key expiry)")
        else:
            print(f"OK|key expires in {left}d" + ("" if running else " (backend not Running)"))
except Exception as e:
    print(f"INFO|could not read tailscale status ({type(e).__name__})")
PY
)"
  [[ -z "$TS_ROW" ]] && TS_ROW="INFO|could not read tailscale status"
  row tailscale "${TS_ROW%%|*}" "${TS_ROW#*|}"
else
  row tailscale INFO "not installed on this box"
fi

# self-ramp — today's cold budget and whether any deliverability gate is holding it down
RAMP_ROW="$(python3 - <<'PY' 2>/dev/null
import json, subprocess
try:
    s = json.loads(subprocess.run(["python3", "agents/ramp.py", "--json"],
                                  capture_output=True, text=True, timeout=120).stdout)
    if not s.get("enabled"):
        print(f"INFO|ramp OFF — static cap {s.get('cap')}"); raise SystemExit
    bad = [g for g in s.get("gate_rows", []) if g.get("status") not in ("ok", "INFO")]   # INFO = a rested mailbox's paused row, not a gate
    fu = s.get("follow_up", {})
    per = " ".join(f"{m['id']}:d{m['age_days']}/cap{m['cap']}" for m in s.get("mailboxes", []))
    fus = fu.get("suspended_mailboxes") or []   # gated per mailbox; SUSPENDED only when every one is
    fu_txt = ("SUSPENDED" if fu.get("suspended")
              else ("on (off for " + ",".join(fus) + ")" if fus else "on") if fu.get("enabled") else "off")
    base = f"cap {s['cap']} · used {s['used_today']}/{s['cap']} · [{per}] · follow-ups {fu_txt}"
    bad = bad + [g for m in s.get("mailboxes", []) for g in m.get("gate_rows", []) if g.get("status") not in ("ok", "INFO")]
    hold = [g for g in bad if "PROVIDER HOLD" in (g.get("detail") or "")]
    if hold:
        print("FAIL|" + base + " · PROVIDER HOLD (cap 0): the mailbox host sent a notice — Your Name reads "
              "agents/state/provider_notices.jsonl, fixes it, then `python3 agents/ramp.py --clear-cooldown`")
    elif bad:
        print("WARN|" + base + " · GATE " + "; ".join(f"{g['gate']}={g['status']}" for g in bad))
    else:
        print("OK|" + base + " · gates clear")
except Exception as e:
    print(f"INFO|could not read ramp status ({type(e).__name__})")
PY
)"
[[ -z "$RAMP_ROW" ]] && RAMP_ROW="INFO|could not read ramp status"
row ramp "${RAMP_ROW%%|*}" "${RAMP_ROW#*|}"

# mailboxes — every configured identity needs its password in clawbot.env
MB_ROW="$(bash -c 'set -a; source "$0" >/dev/null 2>&1; set +a; python3 - <<"MBPY"
import sys; sys.path.insert(0, "agents")
from lib import mailboxes as M
rows, missing, envs, shared = [], [], {}, []
for mb in M.mailboxes():
    rows.append(mb["id"] + ("" if M.password(mb) else "(NO PW)"))
    if not M.password(mb): missing.append(mb["password_env"])
    if mb["password_env"] in envs: shared.append(mb["password_env"])
    envs[mb["password_env"]] = mb["id"]
miss = " ".join(missing); doms = ", ".join(M.domains()); ids = ", ".join(rows); sh = " ".join(sorted(set(shared)))
print(("FAIL|" if (missing or shared) else "OK|") + f"{len(rows)} configured: {ids}"
      + (f" — set {miss} in clawbot.env" if missing else "") + (f" — {sh} is used by two mailboxes (fix config)" if shared else "")
      + f" · domains {doms}")
MBPY' "$DEPLOY_DIR/clawbot.env" 2>/dev/null)"
[[ -z "$MB_ROW" ]] && MB_ROW="INFO|could not read mailbox config"
row mailboxes "${MB_ROW%%|*}" "${MB_ROW#*|}"

# imap — did the last reply-gate fire log in to every mailbox? A mailbox whose login
# fails is one whose replies nobody sees (check_replies.py records each fire's outcome)
IM_ROW="$(python3 - <<'IMPY' 2>/dev/null
import sys, json
from datetime import datetime, timezone
sys.path.insert(0, "agents")
try:
    from check_replies import SCAN_STATE
    from lib import mailboxes as MBX
    st = json.loads(SCAN_STATE.read_text()) if SCAN_STATE.exists() else {}
    mbs = MBX.mailboxes()
except Exception as e:
    print(f"INFO|could not read scan state ({type(e).__name__})"); raise SystemExit
if not st:
    print("INFO|no reply-gate scan recorded yet (run_reply_check.sh fires every 30 min)"); raise SystemExit
now = datetime.now(timezone.utc)
parts, bad, stale = [], [], []
for m in mbs:
    r = st.get(m["id"])
    if not r:
        parts.append(f"{m['id']} ?"); continue
    try:
        age_h = (now - datetime.fromisoformat(r["ts"])).total_seconds() / 3600
    except Exception:
        age_h = 999
    if not r.get("ok"):
        parts.append(f"{m['id']} ✗"); bad.append(m["id"])
    elif age_h > 2:
        parts.append(f"{m['id']} ✓ ({int(age_h)}h ago)"); stale.append(m["id"])
    else:
        parts.append(f"{m['id']} ✓")
print(("FAIL|" if bad else "WARN|" if stale else "OK|") + " ".join(parts)
      + (f" — {', '.join(bad)} could not log in on the last gate fire: replies there are unseen (password / IMAP host in config; "
         f"tail agents/state/mission_runs/reply-gate-*.log)" if bad else "")
      + (f" — last scan over 2h ago for {', '.join(stale)}: is the reply gate firing? (crontab -l)" if stale else ""))
IMPY
)"
[[ -z "$IM_ROW" ]] && IM_ROW="INFO|could not read scan state"
row imap "${IM_ROW%%|*}" "${IM_ROW#*|}"

# inbound — can each of OUR addresses receive at the domain's MX? One domain has one
# MX; an address the MX host does not know sends fine and every reply to it bounces
# (cached verdicts from verify_mailbox.py --own, refreshed daily by run_seed_probe.sh)
IN_ROW="$(python3 - <<'INPY' 2>/dev/null
import sys
sys.path.insert(0, "agents")
try:
    from verify_mailbox import own_cache
    from lib import mailboxes as MBX
    cache = own_cache(); mbs = MBX.mailboxes()
except Exception as e:
    print(f"INFO|could not read inbound state ({type(e).__name__})"); raise SystemExit
if not cache:
    print("INFO|not probed yet — python3 agents/verify_mailbox.py --own"); raise SystemExit
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
parts, bad, unknown = [], [], []
for m in mbs:
    row = cache.get(m["address"]) or {}
    v = row.get("verdict", "NONE")
    try:
        age_h = (now - datetime.fromisoformat(row.get("ts", ""))).total_seconds() / 3600
        age = f" {int(age_h)}h ago" if age_h >= 1 else ""
    except Exception:
        age = ""
    parts.append(f"{m['id']} {'✓' if v == 'ACCEPTED' else '✗' + age if v == 'REJECTED' else '?'}")
    (bad if v == "REJECTED" else unknown if v != "ACCEPTED" else []).append(m["id"])
mx = next((v.get("mx") for v in cache.values() if v.get("mx")), "?")
print(("FAIL|" if bad else "OK|") + " ".join(parts) + f" · MX {mx}"
      + (f" — {', '.join(bad)} cannot receive: replies bounce, cold sends from them refused; add each as an alias at the MX host, "
         f"then python3 agents/verify_mailbox.py --own (a real send re-asks after an hour by itself)" if bad else "")
      + (f" · {', '.join(unknown)} unprobed/unknown" if unknown else ""))
INPY
)"
[[ -z "$IN_ROW" ]] && IN_ROW="INFO|could not read inbound state"
row inbound "${IN_ROW%%|*}" "${IN_ROW#*|}"

# mail authentication — SPF / DKIM / DMARC on public DNS (junk-folder guarantee when missing)
MA_ROW="$(python3 - <<'MAPY' 2>/dev/null
import json, subprocess
try:
    res = json.loads(subprocess.run(["python3", "agents/mail_auth.py", "--json"], capture_output=True, text=True, timeout=60).stdout)
    parts, bad, unreach = [], False, False
    for r in res:
        if not r.get("reachable"):
            unreach = True; parts.append(f"{r['domain']}: DNS unreachable"); continue
        spf = 'ok' if r['spf_ok'] else ('DUPLICATE' if r.get('spf_count', 0) > 1 else 'MISSING')
        parts.append(f"{r['domain']}: SPF {spf} · DKIM {'ok' if r['dkim_ok'] else 'MISSING'} · DMARC {('p=' + r['dmarc_policy']) if r['dmarc_ok'] else 'MISSING'} · MX {'ok' if r.get('mx_ok') else 'MISSING'}")
        bad = bad or not r["ok"]
    print(("FAIL|" if bad else "INFO|" if unreach else "OK|") + "; ".join(parts) + (" — run python3 agents/mail_auth.py" if bad else ""))
except Exception as e:
    print(f"INFO|could not check mail auth ({type(e).__name__})")
MAPY
)"
[[ -z "$MA_ROW" ]] && MA_ROW="INFO|could not check mail auth"
row mail-auth "${MA_ROW%%|*}" "${MA_ROW#*|}"

# who runs our prospects' mail — the indirect placement read where no seed inbox exists
PROV_ROW="$(python3 - <<'PVPY' 2>/dev/null
import json, subprocess, sys
try:
    out = subprocess.run(["python3", "agents/ramp.py", "--providers", "--json"],
                         capture_output=True, text=True, timeout=120).stdout
    rows = (json.loads(out) or {}).get("providers") or {}
except Exception:
    rows = None
# a silent bucket is news only while we still write to it: cold sends go only to
# outreach.targeting.operators (google, 2026-10-28), so microsoft's and yahoo's
# old zero-reply counts stay in the mix below but no longer warn
try:
    sys.path.insert(0, "agents")
    import ramp
    allowed = set(ramp.targeting_operators())
except Exception:
    allowed = set()
if rows is None:
    print("INFO|could not read the provider mix"); raise SystemExit
if not rows:
    print("INFO|no cold sends on record yet"); raise SystemExit
SHORT = {"unresolved (no MX lookup yet)": "not-looked-up", "their own server": "own-server",
         "turbify (yahoo small business)": "turbify", "namecheap private email": "namecheap",
         "cpanel host (bluehost/hostgator/…)": "cpanel", "web.com / network solutions": "web.com",
         "no MX (takes no mail)": "no-MX", "earthlink / legacy ISP": "legacy-ISP"}
parts, warn, unres = [], [], 0
for name, r in sorted(rows.items(), key=lambda kv: -kv[1]["sent"]):
    parts.append(f"{SHORT.get(name, name)} {r['sent']}/{r['replied']}r/{r['bounced']}b")
    if name.startswith("unresolved"):
        unres = r["sent"]
    elif r["sent"] >= 30 and r["replied"] == 0 and (not allowed or name in allowed):
        warn.append(name)
print(("WARN|" if warn else "OK|") + " · ".join(parts) + " (sent/replied/bounced)"
      + (f" — {', '.join(warn)} past 30 sends with no reply: `python3 agents/ramp.py --providers`" if warn else "")
      + (f" · cold sends go only to {', '.join(sorted(allowed))}" if allowed else "")
      + (f" · {unres} not looked up: `python3 agents/ramp.py --providers --resolve`" if unres else ""))
PVPY
)"
[[ -z "$PROV_ROW" ]] && PROV_ROW="INFO|could not read the provider mix"
row providers "${PROV_ROW%%|*}" "${PROV_ROW#*|}"

# seed placement — per mailbox, per OPERATOR (Gmail and Yahoo answer differently)
PL_ROW="$(python3 - <<'PLPY' 2>/dev/null
import sys
sys.path.insert(0, "agents")
try:
    import ramp
    from lib import mailboxes as MBX
    mbs = MBX.mailboxes()
except Exception as e:
    print(f"INFO|could not read placement ({type(e).__name__})"); raise SystemExit
need = int((ramp.OUT.get("warmup") or {}).get("inbox_streak", 2))
from datetime import datetime, timezone, timedelta
import seed_probe as sp
recs = sp.records()
now = datetime.now(timezone.utc)
if not ramp.placement_enforced():
    # the owner's call 2026-10-04: no more test mail. The old verdicts are history,
    # shown for the record and enforced nowhere (no operator blocked, no cap held).
    hist = []
    for m in mbs:
        pp = ramp.provider_placement(m["id"])
        if not pp:
            continue
        newest = max((r.get("ts", "") for r in recs if r.get("mailbox") == m["id"] and r.get("result") in ("inbox", "spam")), default="")
        try:
            age = f"{(now - datetime.fromisoformat(newest)).days}d ago" if newest else ""
        except Exception:
            age = ""
        hist.append(f"{m['id']}: " + " ".join(f"{p} {'spam' if v['result'] == 'spam' else 'inbox'}" for p, v in sorted(pp.items())) + (f" ({age})" if age else ""))
    print("INFO|seed probes off (outreach.seed.enabled: false) — placement assumed good, nothing blocked"
          + ("; last readings: " + " · ".join(hist) if hist else "")); raise SystemExit
STALE_DAYS = 10
parts, worst, any_verdict, stale = [], "OK", False, []
for m in mbs:
    pp = ramp.provider_placement(m["id"])
    mine = [r for r in recs if r.get("mailbox") == m["id"]]
    if not pp:
        parts.append(f"{m['id']}: no verdict yet" + (f" ({len(mine)} probe(s) pending/missing)" if mine else "")); continue
    any_verdict = True
    bits = [f"{prov} {'✗ ' + str(v['clean_since']) + '/' + str(need) if v['blocked'] else '✓'}" for prov, v in sorted(pp.items())]
    blocked = [p for p, v in pp.items() if v["blocked"]]
    if blocked and len(blocked) == len(pp):
        worst = "FAIL"
    elif blocked and worst != "FAIL":
        worst = "WARN"
    # freshness: a probe pipeline that stopped resolving must not read ✓ forever
    newest_verdict = max((r.get("ts", "") for r in mine if r.get("result") in ("inbox", "spam")), default="")
    newest_any = max(mine, key=lambda r: r.get("ts", ""), default={})
    try:
        age_d = (now - datetime.fromisoformat(newest_verdict)).days if newest_verdict else 999
    except Exception:
        age_d = 999
    note = ""
    if age_d >= STALE_DAYS:
        note = f" (last verdict {age_d}d ago)"; stale.append(m["id"])
    if newest_any.get("result") == "missing":
        note += " (last probe MISSING)"; stale.append(m["id"])
    junk = ramp.unknown_operator_rows(m["id"])
    if junk:
        note += " (ignored: " + ", ".join(f"{n} verdict(s) at '{k}'" for k, n in sorted(junk.items())) + " — not an operator)"
    parts.append(f"{m['id']}: " + " ".join(bits) + note)
if not any_verdict:
    if not recs:
        print("INFO|no seed probe yet — set SEED_INBOXES in clawbot.env (see agents/seed_probe.py)")
    else:
        print("WARN|probes sent but none resolved — python3 agents/seed_probe.py --check-seeds (a seed login that fails leaves every probe pending)")
    raise SystemExit
if stale and worst == "OK":
    worst = "WARN"
tail = {"FAIL": " — a mailbox is in spam at EVERY seeded operator: its cold sends are 0; python3 agents/mail_auth.py, then warmup.py earns it back",
        "WARN": (" — ✗ = in spam there: those prospects are refused while warmup.py earns the inbox (an inbox you read by hand: seed_probe.py --observed <mb> inbox --at <operator>)"
                 if worst == "WARN" and not stale else
                 " — verdicts are not arriving: python3 agents/seed_probe.py --check-seeds, then --check"),
        "OK": ""}[worst]
print(worst + "|" + " · ".join(parts) + tail)
PLPY
)"
[[ -z "$PL_ROW" ]] && PL_ROW="INFO|could not read placement state"
row placement "${PL_ROW%%|*}" "${PL_ROW#*|}"

# what the receiver itself said on our newest probe there — SPF, DKIM (and for
# WHICH domain), DMARC. A key for the host's domain passes DKIM and still fails
# alignment; only this header shows it. Captured on every --check verdict.
AU_ROW="$(python3 - <<'AUPY' 2>/dev/null
import sys
sys.path.insert(0, "agents")
try:
    import seed_probe as sp
    from lib import mailboxes as MBX
    mbs = {m["id"]: m for m in MBX.mailboxes()}
    la = sp.latest_auth()
    import ramp
    enforced = ramp.placement_enforced()
except Exception as e:
    print(f"INFO|could not read auth results ({type(e).__name__})"); raise SystemExit
if not enforced:
    # OFF (2026-10-04): nothing refreshes these; the dmarc row is the receivers' live verdict now
    last = max((r.get("ts", "") for r in la.values()), default="")[:10]
    print("INFO|seed probes off (outreach.seed.enabled: false) — the dmarc row carries the receivers' verdicts now"
          + (f"; last captured {last}" if last else "")); raise SystemExit
if not la:
    print("INFO|no Authentication-Results captured yet — the next probe / warm-up verdict records what the receiver saw "
          "(python3 agents/seed_probe.py --auth reads it now)"); raise SystemExit
parts, bad = [], []
for (mb_id, prov), r in sorted(la.items()):
    a = r["auth"]
    good, line = sp.auth_line(a, mbs.get(mb_id, {}).get("domain", ""))
    short = (f"spf {a.get('spf') or '?'} dkim {a.get('dkim') or '?'}" + (f" d={a['dkim_domain']}" if a.get("dkim_domain") else "")
             + (f" dmarc {a['dmarc']}" if a.get("dmarc") else ""))
    parts.append(f"{mb_id}@{prov} {'✓' if good else '✗'} {short}")
    if not good:
        bad.append(f"{mb_id}@{prov}: {line.split('⚠️')[-1].strip()}")
print(("WARN|" if bad else "OK|") + " · ".join(parts) + (" — " + "; ".join(bad) if bad else ""))
AUPY
)"
[[ -z "$AU_ROW" ]] && AU_ROW="INFO|could not read auth results"
row auth-seen "${AU_ROW%%|*}" "${AU_ROW#*|}"

# DMARC aggregate reports — every receiver's verdict on every REAL send, read
# off the rua= mailbox by run_seed_probe.sh (agents/dmarc_reports.py --scan)
DM_ROW="$(python3 - <<'DMPY' 2>/dev/null
import json, subprocess
try:
    j = json.loads(subprocess.run(["python3", "agents/dmarc_reports.py", "--json", "--days", "14"],
                                  capture_output=True, text=True, timeout=60).stdout)
    print(f"{j['status']}|{j['line']}")
except Exception as e:
    print(f"INFO|could not read DMARC reports ({type(e).__name__})")
DMPY
)"
[[ -z "$DM_ROW" ]] && DM_ROW="INFO|could not read DMARC reports"
row dmarc "${DM_ROW%%|*}" "${DM_ROW#*|}"

# footer — the CAN-SPAM postal line every email carries; a town + zip with no box or street number
# is the owner's call (2026-09-18) and stays visible here, never a silent pass
FT="$(python3 -c 'import yaml; print((yaml.safe_load(open("agents/config.yaml")).get("outreach") or {}).get("physical_address") or "")' 2>/dev/null)"
if [[ -z "$FT" || "$FT" == *REQUIRED* ]]; then row footer FAIL "physical_address not set — every send is refused"
elif [[ "$FT" =~ ([0-9]+[[:space:]]|P\.?O\.?[[:space:]]*Box|PMB) ]]; then row footer OK "$FT"
else row footer INFO "$FT — town + zip only (the owner's call 2026-09-18); CAN-SPAM prefers a deliverable box or street"; fi

# the agency's own site: is the committed site/ the one this box deployed? A deploy that failed three runs
# is said once on Telegram and then waits for the next edit — this row is where it stays visible
SITE_ST="$(bash "$DEPLOY_DIR/site_autodeploy.sh" --status 2>/dev/null | head -1)"
case "$SITE_ST" in
  "site: in step"*)      row site OK   "${SITE_ST#site: in step — }" ;;
  "site: NOT deployed"*) row site WARN "${SITE_ST#site: }" ;;
  "")                    ;;
  *)                     row site INFO "${SITE_ST#site: }" ;;
esac

# pickup + disk
row pickup INFO "NEEDS-OWNER.md updated $(age_min "$VAULT_DIR/03 - CLIENTS/NEEDS-OWNER.md")m ago"
DUSE="$(df -P "$VAULT_DIR" | awk 'NR==2{gsub("%","",$5); print $5}')"
[[ -n "$DUSE" && "$DUSE" -lt 90 ]] && row disk OK "${DUSE}% used" || row disk FAIL "${DUSE:-?}% used — clean up"

VERDICT="HEALTHY"
[[ $FAILS -gt 0 ]] && VERDICT="NEEDS ATTENTION ($FAILS failing)"
REPORT+="---- $VERDICT · $(date -u +%FT%TZ)"

echo "$REPORT"

if [[ $NOTIFY -eq 1 && $FAILS -gt 0 ]]; then
  [[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }
  printf '%s' "$REPORT" | python3 agents/notify.py --title "agency ⚠️ health" || true
fi
[[ $FAILS -eq 0 ]]
