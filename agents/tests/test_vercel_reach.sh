#!/usr/bin/env bash
# vercel_reach.sh + vercel_pin.cjs — the deploy scripts' way round an unreachable api.vercel.com (76.76.21.21 from the
# box, 2026-11-12): nothing changes while the API answers; otherwise the first Vercel edge that answers for it is
# pinned for that run only, and a served check is re-routed only for a host whose own DNS already points at Vercel.
# No network: curl, getent and vercel are stubs; the preload is proved against a local server under a made-up name.
set -uo pipefail
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
P=0; F=0
t() { # t <name> <regex> <0 = must match | 1 = must not> -- cmd…
  local name="$1" re="$2" want="$3"; shift 4
  local out; out="$("$@" 2>&1)"
  if echo "$out" | grep -qE -- "$re"; then got=0; else got=1; fi
  if [[ $got == "$want" ]]; then echo "PASS: $name"; P=$((P + 1)); else echo "FAIL: $name"; echo "$out" | head -5 | sed 's/^/      /'; F=$((F + 1)); fi
}
eq() { if [[ "$2" == "$3" ]]; then echo "PASS: $1"; P=$((P + 1)); else echo "FAIL: $1 — want [$2] got [$3]"; F=$((F + 1)); fi; }

T="$(mktemp -d)"; BIN="$T/bin"; mkdir -p "$BIN"
# stub curl: the URL is the last argument. api.vercel.com answers 401 directly when $T/direct exists, and through
# --resolve api.vercel.com:443:<ip> when <ip> is a line of $T/edges. Any other URL: $T/pages/<host> is the page,
# served directly when $T/direct_hosts lists the host, or through any --resolve to a listed edge.
cat > "$BIN/curl" <<SH
#!/usr/bin/env bash
out=/dev/null; w=0; res=""; url=""
while [[ \$# -gt 0 ]]; do case "\$1" in -o) out="\$2"; shift ;; -w) w=1; shift ;; --resolve) res="\$2"; shift ;;
  --connect-timeout) ct=1; shift ;; --max-time|-A) shift ;; -*) ;; *) url="\$1" ;; esac; shift; done
echo "\$url \${res:-direct}" >> "$T/calls"; [[ -n "\${ct:-}" ]] && echo "\$url \${res:-direct}" >> "$T/ct_calls"
host="\${url#*://}"; host="\${host%%/*}"; ip="\${res##*:}"
answer() { [[ \$w == 1 ]] && printf '%s' "\$1"; exit 0; }
nothing() { [[ \$w == 1 ]] && printf 000; exit 28; }
if [[ "\$host" == api.vercel.com ]]; then
  if [[ -z "\$res" ]]; then [[ -e "$T/direct" ]] && answer 401 || nothing; fi
  grep -qx "\$ip" "$T/edges" 2>/dev/null && answer 401 || nothing
fi
if [[ -z "\$res" ]] && ! grep -qx "\$host" "$T/direct_hosts" 2>/dev/null; then nothing; fi
if [[ -n "\$res" ]] && ! grep -qx "\$ip" "$T/edges" 2>/dev/null; then nothing; fi
[[ -f "$T/pages/\$host" ]] && { cp "$T/pages/\$host" "\$out"; answer 200; }
: > "\$out"; answer 404
SH
# stub getent: $T/dns holds "host ip" lines
cat > "$BIN/getent" <<SH
#!/usr/bin/env bash
[[ "\$1" == ahostsv4 ]] || exit 2
awk -v h="\$2" '\$1 == h { print \$2 "     STREAM " h }' "$T/dns" 2>/dev/null | grep . || exit 2
SH
chmod +x "$BIN/curl" "$BIN/getent"
reset() { rm -f "$T/direct" "$T/edges" "$T/direct_hosts" "$T/dns" "$T/calls" "$T/ct_calls"; rm -rf "$T/pages"; mkdir -p "$T/pages"; }
R="$HERE/agents/deploy/vercel_reach.sh"
reach() { # run vercel_reach in a clean shell; print its output, rc and the env it leaves
  env -i PATH="$BIN:/usr/bin:/bin" HOME="$T" NODE_OPTIONS="${NO:-}" VERCEL_EDGE_IPS="${EDGES:-}" bash -c '
    [[ -z "$VERCEL_EDGE_IPS" ]] && unset VERCEL_EDGE_IPS; [[ -z "$NODE_OPTIONS" ]] && unset NODE_OPTIONS
    source "'"$R"'"; vercel_reach; echo "rc=$? pin=[${VERCEL_PIN_IP:-}] hosts=[${VERCEL_PIN_HOSTS:-}] node=[${NODE_OPTIONS:-}]"; echo "down=[${VERCEL_DOWN_IPS:-}]"'
}

echo "## 1. vercel_reach"
reset; touch "$T/direct"
OUT="$(reach)"
t "1 the API answers directly: nothing pinned, nothing printed but the state" "^rc=0 pin=\[\] hosts=\[\] node=\[\]$" 0 -- echo "$OUT"
eq "1 …one probe, direct" "https://api.vercel.com/v2/user direct" "$(cat "$T/calls")"
reset; printf '76.76.21.142\n' > "$T/edges"; echo "api.vercel.com 76.76.21.21" > "$T/dns"
OUT="$(reach)"
t "2 the API does not answer: the first edge that answers for it is pinned" "VERCEL_PIN=76.76.21.142 — api.vercel.com did not answer" 0 -- echo "$OUT"
t "2 …for this run: VERCEL_PIN_IP, the API hosts, and the preload in NODE_OPTIONS" "rc=0 pin=\[76.76.21.142\] hosts=\[api.vercel.com vercel.com\] node=\[--require $HERE/agents/deploy/vercel_pin.cjs\]" 0 -- echo "$OUT"
t "2 …the edges are tried in order (.93 first, then .142) and the probe goes to api.vercel.com, TLS and all" "api.vercel.com:443:76.76.21.93" 0 -- cat "$T/calls"
t "2 …and the address that did not answer is remembered for the page checks (VERCEL_DOWN_IPS)" "^down=\[76.76.21.21 \]$" 0 -- echo "$OUT"
t "2 …every probe carries a connect timeout" "^https://api.vercel.com/v2/user direct$" 0 -- cat "$T/ct_calls"
OUT="$(NO="--max-old-space-size=512" reach)"
t "3 a NODE_OPTIONS already set is kept, the preload added after it" "node=\[--max-old-space-size=512 --require .*vercel_pin.cjs\]" 0 -- echo "$OUT"
reset
OUT="$(reach)"
t "4 nothing answers: VERCEL_UNREACHABLE, rc 1, nothing pinned (the vercel CLI then reports its own error)" "VERCEL_UNREACHABLE — neither api.vercel.com nor the edges" 0 -- echo "$OUT"
t "4 …rc 1 and NODE_OPTIONS untouched" "^rc=1 pin=\[\] hosts=\[\] node=\[\]$" 0 -- echo "$OUT"
reset; printf '203.0.113.5\n' > "$T/edges"
OUT="$(EDGES="not-an-ip 203.0.113.5" reach)"
t "5 VERCEL_EDGE_IPS overrides the candidates; a word that is not an IPv4 address is skipped" "VERCEL_PIN=203.0.113.5" 0 -- echo "$OUT"
t "5 …and never reaches curl" "not-an-ip" 1 -- cat "$T/calls"
reset
OUT="$(env -i PATH="$BIN:/usr/bin:/bin" VERCEL_PIN_IP=76.76.21.93 NODE_OPTIONS="--require /x/vercel_pin.cjs" bash -c 'source "'"$R"'"; vercel_reach; echo "rc=$?"')"
t "6 already pinned by the parent (site_autodeploy → deploy_site): no second probe" "^rc=0$" 0 -- echo "$OUT"
eq "6 …no curl call at all" "0" "$(cat "$T/calls" 2>/dev/null | wc -l | tr -d ' ')"

echo "## 2. vercel_fetch"
fetch() { env -i PATH="$BIN:/usr/bin:/bin" VERCEL_PIN_IP="${PIN:-}" VERCEL_DOWN_IPS="${DOWN:-}" bash -c 'source "'"$R"'"; o="$(mktemp)"; c="$(vercel_fetch "$o" "'"$1"'" --max-time 20)"; echo "code=$c body=$(cat "$o")"'; }
fetch_pinned() { PIN=76.76.21.93 fetch "$1"; }
fetch_dead() { PIN=76.76.21.93 DOWN="76.76.21.21 " fetch "$1"; }
reset; echo "our page" > "$T/pages/youragency.com"; echo "youragency.com" > "$T/direct_hosts"
t "7 the host answers directly: its page, one call" "^code=200 body=our page$" 0 -- fetch https://youragency.com/
eq "7 …one direct call" "1" "$(wc -l < "$T/calls" | tr -d ' ')"
reset; echo "our page" > "$T/pages/youragency.com"; printf '76.76.21.93\n' > "$T/edges"; echo "youragency.com 76.76.21.21" > "$T/dns"
t "8 no answer, a pin, and the domain's own DNS is Vercel's: asked again through the pinned edge" "^code=200 body=our page$" 0 -- fetch_pinned https://youragency.com/
t "8 …with --resolve for that host only" "https://youragency.com/ youragency.com:443:76.76.21.93" 0 -- cat "$T/calls"
t "8 …and the direct try had a connect timeout (never the caller's whole --max-time)" "^https://youragency.com/ direct$" 0 -- cat "$T/ct_calls"
rm -f "$T/calls" "$T/ct_calls"
t "8b a host whose every address is the one that did not answer (the apex A record) goes straight to the edge" "^code=200 body=our page$" 0 -- fetch_dead https://youragency.com/
eq "8b …one call, no direct try to wait out (14 files x 30 s broke site_autodeploy's 300 s)" "https://youragency.com/ youragency.com:443:76.76.21.93" "$(cat "$T/calls")"
echo "youragency.com 76.76.21.21" > "$T/dns"; echo "youragency.com 76.76.21.98" >> "$T/dns"; rm -f "$T/calls"
fetch_dead https://youragency.com/ >/dev/null
t "8c …a host with another address as well is still tried directly first" "^https://youragency.com/ direct$" 0 -- head -1 "$T/calls"
reset; echo "parked" > "$T/pages/youragency.com"; printf '76.76.21.93\n' > "$T/edges"; echo "youragency.com 198.51.100.7" > "$T/dns"
t "9 a domain whose DNS points elsewhere (a parking page) is never re-routed to Vercel: still no answer" "^code=000 body=$" 0 -- fetch_pinned https://youragency.com/
t "9 …one call, direct" "--resolve|:443:" 1 -- cat "$T/calls"
reset; echo "youragency.com 76.76.21.21" > "$T/dns"
t "10 no pin: no second try" "^code=000" 0 -- fetch https://youragency.com/
eq "10 …one call" "1" "$(wc -l < "$T/calls" | tr -d ' ')"
eq "10 …and no pin means the plain curl it always was (no connect timeout added)" "0" "$(cat "$T/ct_calls" 2>/dev/null | wc -l | tr -d ' ')"

echo "## 3. deploy_demo.sh end to end, the API unreachable"
reset; printf '76.76.21.93\n' > "$T/edges"
V="$T/vault"; mkdir -p "$V/agents/deploy" "$V/03 - CLIENTS/blue-oak"
cp "$HERE/agents/deploy/deploy_demo.sh" "$HERE/agents/deploy/vercel_reach.sh" "$HERE/agents/deploy/vercel_pin.cjs" "$V/agents/deploy/"
printf 'client_sites:\n  vercel_team_id: team_test\n' > "$V/agents/config.yaml"
echo "<html><title>Blue Oak Farm</title><body>hello</body></html>" > "$V/03 - CLIENTS/blue-oak/index.html"   # under 40 characters
echo "notes stay home" > "$V/03 - CLIENTS/blue-oak/outreach.md"
mkdir -p "$V/03 - CLIENTS/blue-oak/notes" "$V/agents/logo3d"; echo "<svg/>" > "$V/03 - CLIENTS/blue-oak/notes/logo.svg"
mkdir -p "$V/03 - CLIENTS/blue-oak/Notes" "$V/03 - CLIENTS/blue-oak/img/notes"       # a notes folder in any case, at any depth, stays home
echo "<svg/>" > "$V/03 - CLIENTS/blue-oak/Notes/logo.svg"; echo "<svg/>" > "$V/03 - CLIENTS/blue-oak/img/notes/logo.svg"
cp "$HERE/agents/logo3d/logo3d.js" "$HERE/agents/logo3d/three.module.min.js" "$V/agents/logo3d/"
cat > "$BIN/vercel" <<SH
#!/usr/bin/env bash
echo "\$1 NODE_OPTIONS=[\${NODE_OPTIONS:-}] PIN=[\${VERCEL_PIN_IP:-}]" >> "$T/vercel.log"
[[ "\$1" == deploy ]] && { find . -type f | sort > "$T/staged.txt"; echo "Production: https://blue-oak-preview-abc123.vercel.app"; }
exit 0
SH
chmod +x "$BIN/vercel"
cp "$V/03 - CLIENTS/blue-oak/index.html" "$T/pages/blue-oak-preview-abc123.vercel.app"
printf 'blue-oak-preview-abc123.vercel.app 76.76.21.21\napi.vercel.com 76.76.21.21\n' > "$T/dns"
OUT="$(cd "$V" && env -i PATH="$BIN:/usr/bin:/bin" HOME="$T" VERCEL_TOKEN=dummy bash agents/deploy/deploy_demo.sh blue-oak; echo "rc=$?")"
t "11 the script says the API was pinned…" "VERCEL_PIN=76.76.21.93" 0 -- echo "$OUT"
t "11 …every vercel call ran with the preload and the pin" "NODE_OPTIONS=\[--require $V/agents/deploy/vercel_pin.cjs\] PIN=\[76.76.21.93\]" 0 -- cat "$T/vercel.log"
t "11 …and no vercel call without it" "NODE_OPTIONS=\[\]" 1 -- cat "$T/vercel.log"
t "11 the deployment answered through the edge (its DNS is Vercel's), so the demo is verified" "DEPLOY_URL=https://blue-oak-preview-abc123.vercel.app" 0 -- echo "$OUT"
t "11 …rc 0 (and a title under 40 characters matches the served page — the marker has no trailing space)" "rc=0$" 0 -- echo "$OUT"
rm -f "$T/vercel.log"; touch "$T/direct"; echo "blue-oak-preview-abc123.vercel.app" > "$T/direct_hosts"
OUT="$(cd "$V" && env -i PATH="$BIN:/usr/bin:/bin" HOME="$T" VERCEL_TOKEN=dummy bash agents/deploy/deploy_demo.sh blue-oak; echo "rc=$?")"
t "12 the API answering again: no pin line…" "VERCEL_PIN" 1 -- echo "$OUT"
t "12 …the vercel CLI runs as it always did" "NODE_OPTIONS=\[\] PIN=\[\]" 0 -- cat "$T/vercel.log"
t "12 …and the demo is verified" "DEPLOY_URL=https://blue-oak-preview-abc123.vercel.app" 0 -- echo "$OUT"
eq "12b a page with no 3D mark: only its own public files are staged (no 3d/, never notes/ or the thread)" "./index.html" "$(tr '\n' ' ' < "$T/staged.txt" | sed 's/ $//')"
sed -i 's#<body>#<body><div class="mark3d" data-mark3d="3d/logo3d.js"></div>#' "$V/03 - CLIENTS/blue-oak/index.html"
cp "$V/03 - CLIENTS/blue-oak/index.html" "$T/pages/blue-oak-preview-abc123.vercel.app"
OUT="$(cd "$V" && env -i PATH="$BIN:/usr/bin:/bin" HOME="$T" VERCEL_TOKEN=dummy bash agents/deploy/deploy_demo.sh blue-oak; echo "rc=$?")"
eq "12c a page with the 3D mark: its runtime is staged into 3d/ from agents/logo3d — and still never notes/" "./3d/logo3d.js ./3d/three.module.min.js ./index.html" "$(tr '\n' ' ' < "$T/staged.txt" | sed 's/ $//')"
t "12c …and the deploy goes through" "DEPLOY_URL=" 0 -- echo "$OUT"
rm -f "$V/agents/logo3d/three.module.min.js"
OUT="$(cd "$V" && env -i PATH="$BIN:/usr/bin:/bin" HOME="$T" VERCEL_TOKEN=dummy bash agents/deploy/deploy_demo.sh blue-oak; echo "rc=$?")"
t "12d the runtime missing from the checkout: DEPLOY_FAILED says so, nothing half-staged goes up" "DEPLOY_FAILED=the page has a 3D mark but agents/logo3d/" 0 -- echo "$OUT"
t "12d …rc 1" "rc=1$" 0 -- echo "$OUT"

echo "## 3b. launch_site.py (client launches): the CLI and its own API calls take the same pin"
reset; printf '76.76.21.142\n' > "$T/edges"; echo "api.vercel.com 76.76.21.21" > "$T/dns"; rm -f "$T/vercel.log"
OUT="$(cd "$HERE/agents" && env -i PATH="$BIN:/usr/bin:/bin:$(dirname "$(command -v python3)")" HOME="$T" CLAWBOT_STATE_DIR="$T/state" python3 -c '
import socket, launch_site as L
pin = L.vercel_pin()
print("PIN", pin.get("VERCEL_PIN_IP"), "vercel_pin.cjs" in pin.get("NODE_OPTIONS", ""))
print("ONCE", L.vercel_pin() is pin)
rc, out = L.run_vercel(["whoami"]); print("RC", rc)
print("API", socket.getaddrinfo("api.vercel.com", 443, proto=socket.IPPROTO_TCP)[0][4][0])
print("OTHER", socket.getaddrinfo("127.0.0.1", 80, proto=socket.IPPROTO_TCP)[0][4][0])
' 2>&1)"
t "12b launch_site.vercel_pin: the API did not answer → the edge, with the preload for the CLI" "^PIN 76.76.21.142 True$" 0 -- echo "$OUT"
t "12b …probed once per process" "^ONCE True$" 0 -- echo "$OUT"
t "12b …the VERCEL_PIN= line goes to the run log (stderr)" "VERCEL_PIN=76.76.21.142" 0 -- echo "$OUT"
t "12b …run_vercel runs the CLI with that env" "whoami NODE_OPTIONS=\[--require .*vercel_pin.cjs\] PIN=\[76.76.21.142\]" 0 -- cat "$T/vercel.log"
t "12b …and Python's own requests to api.vercel.com resolve to the edge (the TLS name stays api.vercel.com)" "^API 76.76.21.142$" 0 -- echo "$OUT"
t "12b …any other host resolves as before" "^OTHER 127.0.0.1$" 0 -- echo "$OUT"
reset; touch "$T/direct"; rm -f "$T/vercel.log"
OUT="$(cd "$HERE/agents" && env -i PATH="$BIN:/usr/bin:/bin:$(dirname "$(command -v python3)")" HOME="$T" CLAWBOT_STATE_DIR="$T/state" python3 -c '
import launch_site as L
print("PIN", L.vercel_pin()); L.run_vercel(["whoami"])' 2>&1)"
t "12c the API answering: no pin, the CLI as always" "^PIN \{\}$" 0 -- echo "$OUT"
t "12c …no preload in the CLI's env" "whoami NODE_OPTIONS=\[\] PIN=\[\]" 0 -- cat "$T/vercel.log"

echo "## 4. vercel_pin.cjs, for real (node)"
if command -v node >/dev/null 2>&1; then
  cat > "$T/pin_check.js" <<'JS'
const http = require('http'), dns = require('dns');
const srv = http.createServer((q, r) => r.end('pinned-ok')).listen(0, '127.0.0.1', async () => {
  const port = srv.address().port, out = {};
  out.get = await new Promise(res => http.get(`http://api.pin-test.invalid:${port}/`, r => { let b = ''; r.on('data', d => b += d); r.on('end', () => res(b)); }).on('error', e => res('ERR ' + e.code)));
  try { out.fetch = await (await fetch(`http://api.pin-test.invalid:${port}/`)).text(); } catch (e) { out.fetch = 'ERR'; }
  out.all = await new Promise(res => dns.lookup('api.pin-test.invalid', { all: true }, (e, a) => res(e ? 'ERR' : a.map(x => x.address).join(','))));
  out.promise = (await dns.promises.lookup('api.pin-test.invalid')).address;
  out.other = await new Promise(res => dns.lookup('other.pin-test.invalid', e => res(e ? e.code : 'resolved')));
  console.log(JSON.stringify(out)); srv.close();
});
JS
  OUT="$(VERCEL_PIN_IP=127.0.0.1 VERCEL_PIN_HOSTS="api.pin-test.invalid" NODE_OPTIONS="--require $HERE/agents/deploy/vercel_pin.cjs" node "$T/pin_check.js" 2>&1)"
  eq "13 a pinned host: http.get, fetch, lookup {all} and dns.promises all reach the pinned address; any other host resolves as before" \
     '{"get":"pinned-ok","fetch":"pinned-ok","all":"127.0.0.1","promise":"127.0.0.1","other":"ENOTFOUND"}' "$OUT"
  OUT="$(VERCEL_PIN_IP=127.0.0.1 VERCEL_PIN_HOSTS="api.pin-test.invalid" NODE_OPTIONS="--require $HERE/agents/deploy/vercel_pin.cjs --require $HERE/agents/deploy/vercel_pin.cjs" node "$T/pin_check.js" 2>&1)"
  t "14 preloaded twice (a run's own preload as well): the same answers" '"get":"pinned-ok","fetch":"pinned-ok"' 0 -- echo "$OUT"
  OUT="$(VERCEL_PIN_IP="not-an-ip" VERCEL_PIN_HOSTS="api.pin-test.invalid" NODE_OPTIONS="--require $HERE/agents/deploy/vercel_pin.cjs" node "$T/pin_check.js" 2>&1)"
  t "15 a VERCEL_PIN_IP that is not an address pins nothing" "pinned-ok" 1 -- echo "$OUT"
else
  echo "SKIP: node not installed — the preload is checked on the box"
fi

rm -rf "$T"
echo "----"; echo "passed=$P failed=$F"; [[ $F -eq 0 ]]
