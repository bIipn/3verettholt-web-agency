#!/usr/bin/env bash
# site_autodeploy.sh — the agency site deploys itself when the committed site/ is not the tree this box last
# deployed. A stub deploy_site.sh records each deploy and exits with the code in ./deploy_rc; a stub
# notify.py records what Telegram would have been told. Local git only: no network, no Vercel, no Telegram.
set -u
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
ROOT="$(mktemp -d)"; V="$ROOT/vault"
P=0; F=0
t() { local name="$1" want="$2" inv="$3"; shift 4; local out; out="$("$@" 2>&1)"
  if grep -qE "$want" <<<"$out"; then [[ $inv == 0 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — found unwanted /$want/"; echo "$out" | head -8; F=$((F+1)); }
  else [[ $inv == 1 ]] && { echo "PASS: $name"; P=$((P+1)); } || { echo "FAIL: $name — missing /$want/"; echo "$out" | head -12; F=$((F+1)); }; fi; }
eq() { local name="$1" want="$2" got="$3"
  if [[ "$want" == "$got" ]]; then echo "PASS: $name"; P=$((P+1)); else echo "FAIL: $name — wanted [$want] got [$got]"; F=$((F+1)); fi; }
G() { git -C "$V" -c user.name=t -c user.email=t@example.invalid "$@"; }

mkvault() { # a git vault with the real script, a stub deploy_site.sh and a stub notify.py
  rm -rf "$V"; mkdir -p "$V/agents/deploy" "$V/agents/state" "$V/site/youragency.com"
  git -C "$V" init -q -b work 2>/dev/null || { git -C "$V" init -q; git -C "$V" checkout -q -b work; }
  cp "$HERE/agents/deploy/site_autodeploy.sh" "$V/agents/deploy/site_autodeploy.sh"
  cat > "$V/agents/deploy/deploy_site.sh" <<'SH'
#!/usr/bin/env bash
# stub: record the deploy (what is on disk in site/), exit with ./deploy_rc (default 0); ./deploy_sleep waits first
cd "$(dirname "$0")/../.."
[[ -f deploy_sleep ]] && sleep "$(cat deploy_sleep)"
echo "deployed: $(cat site/youragency.com/index.html)" >> deploys.log
echo "switches: from_commit=${SITE_DEPLOY_FROM_COMMIT:-} strict=${SITE_DEPLOY_STRICT:-} lockfd=$([[ -e /proc/$$/fd/8 ]] && echo open || echo closed)" >> deploys.log
echo "SITE_URL=https://stub.vercel.app"
exit "$(cat deploy_rc 2>/dev/null || echo 0)"
SH
  cat > "$V/agents/notify.py" <<'PY'
import sys, pathlib
pathlib.Path("notified.log").open("a").write(" ".join(sys.argv[1:]).replace("\n", " ") + "\n")
PY
  printf 'deploys.log\ndeploy_rc\ndeploy_sleep\nnotified.log\nagents/state/\n' > "$V/.gitignore"
  echo "v1" > "$V/site/youragency.com/index.html"; echo "notes" > "$V/other.md"
  G add -A; G commit -q -m "v1"
  : > "$V/deploys.log"; : > "$V/notified.log"
}
auto() { (cd "$ROOT" && bash "$V/agents/deploy/site_autodeploy.sh" "$@"; echo "rc=$?"); }   # from another cwd, as cron does
deploys() { grep -c '^deployed: ' "$V/deploys.log" 2>/dev/null || true; }
site() { echo "$1" > "$V/site/youragency.com/index.html"; G commit -q -am "site $1"; }
MARK="$V/agents/state/site_deployed.tree"; TRIES="$V/agents/state/site_deploy.attempts"

echo "## 1. the first run on a box with no marker deploys what is committed (the run that pulled the hook itself never did)"
mkvault
OUT="$(auto daily)"
t "1 no stray shell error about the marker that is not there yet" "No such file" 1 -- echo "$OUT"
eq "1 four lines: deploying, the deploy's own output, deployed, the exit code" "4" "$(grep -c . <<<"$OUT")"
t "1 it says it is deploying, as try 1 of 3" "daily: site/ is not the tree this box last deployed — deploying the agency site \(try 1 of 3\)" 0 -- echo "$OUT"
t "1 …and that it deployed" "daily: agency site deployed \(site tree [0-9a-f]{12}\)" 0 -- echo "$OUT"
eq "1 deploy_site.sh ran once" "1" "$(deploys)"
eq "1 the marker is the committed site/ tree" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
t "1 exit 0" "rc=0" 0 -- echo "$OUT"

echo "## 2. nothing changed → nothing deployed, nothing said"
OUT="$(auto daily)"
eq "2 silent" "rc=0" "$OUT"
eq "2 still one deploy" "1" "$(deploys)"

echo "## 3. a commit that does not touch site/ is not a site change"
echo "more" >> "$V/other.md"; G commit -q -am "notes"
OUT="$(auto reply)"
eq "3 silent" "rc=0" "$OUT"
eq "3 still one deploy" "1" "$(deploys)"

echo "## 4. a committed edit under site/ deploys on the next run, whichever commit brought it"
site v2; echo "later" >> "$V/other.md"; G commit -q -am "notes again"     # the site edit is NOT the newest commit
OUT="$(auto prospect)"
t "4 deployed" "prospect: agency site deployed" 0 -- echo "$OUT"
t "4 …the new page" "deployed: v2" 0 -- tail -2 "$V/deploys.log"
t "4 the deploy is told to stage from the commit and to prove the domain serves it; it does not inherit the lock" "switches: from_commit=1 strict=1 lockfd=closed" 0 -- tail -1 "$V/deploys.log"
eq "4 marker follows" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"

echo "## 5. a failed deploy is tried again on the next run — three times, then it waits for the next site edit and says so once"
site v3; echo 1 > "$V/deploy_rc"; OLD_MARK="$(cat "$MARK")"; N0="$(deploys)"
OUT="$(auto daily)"
t "5 try 1 fails and says so" "deploy_site.sh failed \(rc=1\) — the site stays as it was \(try 1 of 3\)" 0 -- echo "$OUT"
eq "5 the marker did not move (v3 is not live)" "$OLD_MARK" "$(cat "$MARK")"
t "5 no Telegram yet" "." 1 -- cat "$V/notified.log"
OUT="$(auto daily)"
t "5 the next run tries again: try 2" "\(try 2 of 3\)" 0 -- echo "$OUT"
OUT="$(auto daily)"
t "5 …and a third time" "failed \(rc=1\).*\(try 3 of 3\)" 0 -- echo "$OUT"
t "5 the third failure is told to Telegram, with the hand command (the one that also clears this state)" "agency site.*not deployed.*NOT live.*bash agents/deploy/site_autodeploy.sh --now" 0 -- cat "$V/notified.log"
eq "5 three attempts were made" "$((N0 + 3))" "$(deploys)"
OUT="$(auto daily)"; OUT2="$(auto reply)"
eq "5 a fourth run does not try" "rc=0" "$OUT"
eq "5 …nor a fifth" "$((N0 + 3))" "$(deploys)"
eq "5 one Telegram line, not one per run" "1" "$(grep -c . "$V/notified.log")"
t "5 --status says it is not deployed and how to do it by hand" "NOT deployed.*failed 3 deploys.*bash agents/deploy/site_autodeploy.sh --now" 0 -- auto --status

echo "## 6. the next site edit starts over (the counter belongs to the tree that failed)"
echo 0 > "$V/deploy_rc"; site v4
OUT="$(auto daily)"
t "6 try 1 of 3 again" "\(try 1 of 3\)" 0 -- echo "$OUT"
t "6 deployed" "agency site deployed" 0 -- echo "$OUT"
eq "6 marker = the new tree" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
t "6 the failed-try counter is gone" "No such file" 0 -- ls "$TRIES"
t "6 --status: in step" "site: in step" 0 -- auto --status

echo "## 7. fail once, then succeed on the SAME tree"
site v5; echo 1 > "$V/deploy_rc"; auto daily >/dev/null
t "7 one failed try on record" "^[0-9a-f]{40,64} 1$" 0 -- cat "$TRIES"
t "7 --status before the retry: not deployed yet, 1 failed try, the next run deploys it" "not deployed from this box yet.*failed tries on this tree: 1.*the next run deploys it" 0 -- auto --status
echo 0 > "$V/deploy_rc"
OUT="$(auto daily)"
t "7 the retry is try 2 and deploys" "\(try 2 of 3\)" 0 -- echo "$OUT"
eq "7 marker = v5's tree" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
t "7 counter cleared" "No such file" 0 -- ls "$TRIES"

echo "## 8. a deploy that hangs is cut off and counts as a failure (the run goes on)"
site v6; echo 5 > "$V/deploy_sleep"
OUT="$(SITE_DEPLOY_TIMEOUT_S=1 auto daily)"
t "8 rc=124 from the timeout, counted as try 1" "deploy_site.sh failed \(rc=124\).*\(try 1 of 3\)" 0 -- echo "$OUT"
t "8 exit 0 all the same" "rc=0" 0 -- echo "$OUT"
rm -f "$V/deploy_sleep"; sleep 5      # let the cut-off stub finish (it writes deploys.log when its sleep ends)

echo "## 9. --status never deploys"
N0="$(deploys)"; site v7
OUT="$(auto --status)"
t "9 it reports the gap" "is not deployed from this box yet" 0 -- echo "$OUT"
eq "9 no deploy happened" "$N0" "$(deploys)"

echo "## 10. garbage in the state files is 'not deployed', never a crash"
echo "not a tree id" > "$MARK"; echo "zzz many" > "$TRIES"
OUT="$(auto daily)"
t "10 it deploys (try 1 of 3 — the counter line was not this tree's)" "\(try 1 of 3\)" 0 -- echo "$OUT"
eq "10 marker repaired" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
printf '%s\n\n' "$(G rev-parse HEAD:site)" > "$MARK"       # trailing blank line / CRLF-ish noise still matches
eq "10 a marker with trailing whitespace still means 'in step'" "rc=0" "$(auto daily)"

echo "## 11. no git, or no site/ in the commit → nothing to do, exit 0"
N0="$(deploys)"
G rm -rq site; G commit -q -m "no site"
eq "11 a commit without site/: silent" "rc=0" "$(auto daily)"
t "11 --status says there is nothing to deploy" "no committed site/ folder here" 0 -- auto --status
rm -rf "$V/.git"
eq "11 not a git checkout: silent" "rc=0" "$(auto daily)"
eq "11 no deploy in either case" "$N0" "$(deploys)"

echo "## 12. through run_mission.sh: a pull that brings NOTHING new for site/ still deploys when the box has no marker"
# the 2026-11-11 gap: the hook arrived in the same push as the site, the run that pulled it executed the old
# wrapper, and on every later run "git diff <pre-pull> HEAD -- site/" was empty — the new site never went out.
mkvault
cp "$HERE/agents/deploy/run_mission.sh" "$V/agents/deploy/run_mission.sh"
printf '{}\n' > "$V/agents/deploy/claude-settings.agency.json"; printf 'Do the mission.\n' > "$V/agents/MISSION.md"
printf '#!/usr/bin/env bash\nexit 0\n' > "$V/agents/deploy/sync_cron.sh"; chmod +x "$V/agents/deploy/sync_cron.sh"
printf '#!/usr/bin/env bash\necho fine\n' > "$ROOT/fake-claude"; chmod +x "$ROOT/fake-claude"
G add -A; G commit -q -m "wrapper"
git init -q --bare "$ROOT/origin.git"; G remote add origin "$ROOT/origin.git"; G push -q origin work 2>/dev/null
mission() { (cd "$V" && CLAUDE_BIN="$ROOT/fake-claude" GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid \
  bash agents/deploy/run_mission.sh MISSION.md "$1" >/dev/null 2>&1; echo "wrapper rc=$?"); }
LOG="$V/agents/state/mission_runs/reply-$(date -u +%Y%m%d).log"
eq "12 the mission run exits 0" "wrapper rc=0" "$(mission reply)"
t "12 the pull was a no-op for site/ and the site was deployed all the same" "reply: agency site deployed \(site tree" 0 -- cat "$LOG"
eq "12 one deploy" "1" "$(deploys)"
t "12 the stub's own output is in the mission log" "SITE_URL=https://stub.vercel.app" 0 -- cat "$LOG"
mission reply >/dev/null
eq "12 the next run does not deploy again" "1" "$(deploys)"
# an edit pushed from elsewhere arrives in the pull and goes out on that same run
git clone -q -b work "$ROOT/origin.git" "$ROOT/other"
echo "v9" > "$ROOT/other/site/youragency.com/index.html"
git -C "$ROOT/other" -c user.name=t -c user.email=t@example.invalid commit -q -am "site v9"; git -C "$ROOT/other" push -q origin work 2>/dev/null
mission reply >/dev/null
t "12 a pushed site edit is deployed by the run that pulls it" "deployed: v9" 0 -- tail -2 "$V/deploys.log"
# a failing deploy never fails the mission
echo "v10" > "$ROOT/other/site/youragency.com/index.html"
git -C "$ROOT/other" -c user.name=t -c user.email=t@example.invalid commit -q -am "site v10"; git -C "$ROOT/other" push -q origin work 2>/dev/null
echo 1 > "$V/deploy_rc"
eq "12 a failed site deploy does not fail the run" "wrapper rc=0" "$(mission reply)"
t "12 …it is in the log as try 1 of 3" "deploy_site.sh failed \(rc=1\).*\(try 1 of 3\)" 0 -- cat "$LOG"
t "12 …and the mission itself still ran" "done rc=0" 0 -- tail -1 "$LOG"

echo "## 13. --now: the hand retry after the give-up deploys, stamps the marker and clears the counter"
mkvault; auto daily >/dev/null                       # v1 deployed
site w2; echo 1 > "$V/deploy_rc"; auto daily >/dev/null; auto daily >/dev/null; auto daily >/dev/null
t "13 given up on w2" "NOT deployed.*failed 3 deploys" 0 -- auto --status
N0="$(deploys)"
OUT="$(auto --now)"
t "13 --now with the cause still there: it tries (the cap is for the box, not the owner), fails, and exits with the deploy's code" "rc=1" 0 -- echo "$OUT"
t "13 …and says so" "by hand: deploy_site.sh failed \(rc=1\)" 0 -- echo "$OUT"
eq "13 …one more attempt was made" "$((N0 + 1))" "$(deploys)"
eq "13 …no second Telegram line for a hand run" "1" "$(grep -c . "$V/notified.log")"
echo 0 > "$V/deploy_rc"
OUT="$(auto --now)"
t "13 the cause fixed: --now deploys" "by hand: agency site deployed" 0 -- echo "$OUT"
eq "13 the marker is the committed tree" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
t "13 the counter is gone" "No such file" 0 -- ls "$TRIES"
t "13 --status: in step (it said NOT deployed for good before, after a hand deploy_site.sh)" "site: in step" 0 -- auto --status
eq "13 the next mission run has nothing to do" "rc=0" "$(auto daily)"

echo "## 14. an edit that failed three times, was reverted and comes back gets its three tries again"
mkvault; auto daily >/dev/null
A="$(cat "$V/site/youragency.com/index.html")"
site B; echo 1 > "$V/deploy_rc"; auto daily >/dev/null; auto daily >/dev/null; auto daily >/dev/null
site "$A"                                            # reverted: the committed tree is the deployed one again
eq "14 in step again: silent" "rc=0" "$(auto daily)"
t "14 …and the spent counter is dropped" "No such file" 0 -- ls "$TRIES"
echo 0 > "$V/deploy_rc"; site B                      # the same edit again, the cause fixed meanwhile
OUT="$(auto daily)"
t "14 the same tree is tried again (it was skipped for ever before)" "\(try 1 of 3\)" 0 -- echo "$OUT"
t "14 …and deployed" "agency site deployed" 0 -- echo "$OUT"

echo "## 15. a guessed flag never deploys (deploy_site.sh's no-deploy flag is --check)"
mkvault                                              # no marker: a run WOULD deploy
for flag in --check --help -h --dry-run; do
  OUT="$(auto "$flag")"
  t "15 $flag: usage, nothing deployed" "unknown option $flag — nothing was deployed" 0 -- echo "$OUT"
done
eq "15 no deploy happened" "0" "$(deploys)"
t "15 --status on a box that never deployed reads as a sentence" "last deployed: nothing yet; failed tries on this tree: 0" 0 -- auto --status

echo "## 16. the try counter is a number even when it does not look like one to bash"
mkvault; auto daily >/dev/null; site c2; echo 1 > "$V/deploy_rc"
printf '%s 08\n' "$(G rev-parse HEAD:site)" > "$TRIES"
OUT="$(auto daily)"
t "16 '08' is eight tries: given up, silent (it was an arithmetic error and a retry on every run)" "^rc=0$" 0 -- echo "$OUT"
t "16 …no shell error" "value too great|syntax error" 1 -- echo "$OUT"
printf '%s 02\n' "$(G rev-parse HEAD:site)" > "$TRIES"
t "16 '02' is two: the next try is the third" "\(try 3 of 3\)" 0 -- auto daily

echo "## 17. one deploy at a time: a second copy while one is deploying steps aside"
mkvault; echo 3 > "$V/deploy_sleep"
auto daily > "$ROOT/first.out" 2>&1 &
sleep 1
OUT="$(auto --now)"
wait
t "17 the second copy skips and says why" "a site deploy is already running on this box — skipped" 0 -- echo "$OUT"
t "17 the first one finished its deploy" "agency site deployed" 0 -- cat "$ROOT/first.out"
eq "17 exactly one deploy" "1" "$(deploys)"
rm -f "$V/deploy_sleep"
eq "17 the lock is free afterwards (nothing left holding it)" "rc=0" "$(auto daily)"

echo "## 18. the real deploy_site.sh behind it: the marker means 'the domain serves this commit', not 'the CLI returned 0'"
# stub vercel: 'deploy' publishes its cwd into ./served (unless ./vercel_blocked exists — the deployment is
# created but never goes live, and the CLI still exits 0); stub curl serves ./served for any URL on the domain.
mkvault
cp "$HERE/agents/deploy/deploy_site.sh" "$V/agents/deploy/deploy_site.sh"
cp "$HERE/agents/deploy/vercel_reach.sh" "$HERE/agents/deploy/vercel_pin.cjs" "$V/agents/deploy/"   # the real reach check (the stub API answers)
printf 'agency_site:\n  domain: youragency.com\n  vercel_project: your-agency-site\n  vercel_project_id: prj_test\nclient_sites:\n  vercel_team_id: team_test\n' > "$V/agents/config.yaml"
echo "<title>Your Name</title> v1" > "$V/site/youragency.com/index.html"
mkdir -p "$V/site/youragency.com/img"; printf 'AVATAR-1' > "$V/site/youragency.com/img/a.jpg"; echo "readme" > "$V/site/youragency.com/README.md"
G add -A; G commit -q -m "real deploy script, a page with a title and an image"
BIN="$ROOT/bin"; mkdir -p "$BIN"
cat > "$BIN/vercel" <<SH
#!/usr/bin/env bash
if [[ "\$1" == deploy ]]; then
  [[ -e "$V/vercel_blocked" ]] || { rm -rf "$V/served"; mkdir -p "$V/served"; cp -r ./. "$V/served/"; rm -rf "$V/served/.vercel"; }
  echo "deployed: \$(cat index.html)" >> "$V/deploys.log"
  echo "Production: https://your-agency-site-abc123.vercel.app"
fi
exit 0
SH
cat > "$BIN/curl" <<SH
#!/usr/bin/env bash
out=""; code=0; url=""
while [[ \$# -gt 0 ]]; do case "\$1" in -o) out="\$2"; shift ;; -w) code=1; shift ;; --max-time) shift ;; -*) ;; *) url="\$1" ;; esac; shift; done
rest="\${url#https://}"; path=""; [[ "\$rest" == */* ]] && path="\${rest#*/}"; [[ -z "\$path" ]] && path="index.html"
if [[ -f "$V/served/\$path" ]]; then cp "$V/served/\$path" "\$out"; [[ \$code == 1 ]] && printf 200; exit 0; fi
: > "\$out"; [[ \$code == 1 ]] && printf 404; exit 0
SH
chmod +x "$BIN/vercel" "$BIN/curl"
real() { (cd "$ROOT" && PATH="$BIN:$PATH" VERCEL_TOKEN=dummy SITE_SERVED_WAIT_S=0 bash "$V/agents/deploy/site_autodeploy.sh" "$@"; echo "rc=$?"); }
OUT="$(real daily)"
t "18 a deploy the domain serves: the served check passes" "SERVED=https://youragency.com \(every staged file is what the domain serves\)" 0 -- echo "$OUT"
t "18 …and only then is it called deployed" "daily: agency site deployed" 0 -- echo "$OUT"
t "18 the README is not published" "No such file" 0 -- ls "$V/served/README.md"
# an image-only edit that Vercel blocks: the CLI exits 0, the title on the domain still matches, the HTML is identical
printf 'AVATAR-2' > "$V/site/youragency.com/img/a.jpg"; G commit -q -am "new avatar"; touch "$V/vercel_blocked"; OLD_MARK="$(cat "$MARK")"
OUT="$(real daily)"
t "18 blocked deployment, image-only edit: the old check still says LIVE (same title)…" "LIVE=https://youragency.com" 0 -- echo "$OUT"
t "18 …the served check names the file that is not the new one" "does not serve the staged img/a.jpg — the new page is NOT live" 0 -- echo "$OUT"
t "18 …so it is a failed try (rc=2), not a deploy" "deploy_site.sh failed \(rc=2\).*\(try 1 of 3\)" 0 -- echo "$OUT"
eq "18 …and the marker did not move" "$OLD_MARK" "$(cat "$MARK")"
rm -f "$V/vercel_blocked"
OUT="$(real daily)"
t "18 unblocked: the retry deploys it" "\(try 2 of 3\)" 0 -- echo "$OUT"
eq "18 the domain now serves the new image" "AVATAR-2" "$(cat "$V/served/img/a.jpg")"
eq "18 marker = the committed tree" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
# what goes live is the COMMIT, not the checkout: an uncommitted hand edit and a stray file stay on the box
echo "<title>Your Name</title> v2" > "$V/site/youragency.com/index.html"; G commit -q -am "page v2"
echo "<title>Your Name</title> HAND EDIT, never committed" > "$V/site/youragency.com/index.html"; echo "scratch" > "$V/site/youragency.com/notes.txt"
OUT="$(real daily)"
t "18 a dirty checkout: the committed page is what is deployed" "v2$" 0 -- cat "$V/served/index.html"
t "18 …the stray file is not published" "No such file" 0 -- ls "$V/served/notes.txt"
eq "18 …and the marker tells the truth (the domain serves this commit)" "$(G rev-parse HEAD:site)" "$(cat "$MARK")"
# by hand, deploy_site.sh keeps its old meaning: the checkout as it is, exit 0 once the CLI returned
OUT="$(cd "$V" && PATH="$BIN:$PATH" VERCEL_TOKEN=dummy bash agents/deploy/deploy_site.sh; echo "rc=$?")"
t "18 deploy_site.sh by hand still deploys the checkout (to try an edit before committing it)" "HAND EDIT" 0 -- cat "$V/served/index.html"
t "18 …with no served check and exit 0" "served check" 1 -- echo "$OUT"
t "18 …exit 0" "rc=0" 0 -- echo "$OUT"

rm -rf "$ROOT"
echo "----"; echo "passed=$P failed=$F"; [[ $F -eq 0 ]]
