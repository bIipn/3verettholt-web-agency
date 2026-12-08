#!/usr/bin/env bash
# Deploy the agency's own site (site/youragency.com) to Vercel as project
# your-agency-site, attach the apex + www, and print exactly what DNS still
# needs at Namecheap. Idempotent: re-run after every edit of the site.
#
#   agents/deploy/deploy_site.sh           # deploy + attach domains + DNS status
#   agents/deploy/deploy_site.sh --check   # no deploy: is OUR page answering on the domain?
#
# Two switches, both set by site_autodeploy.sh (the box deploying by itself), both off by hand:
#   SITE_DEPLOY_FROM_COMMIT=1   stage site/<domain> from HEAD, not from the checkout
#   SITE_DEPLOY_STRICT=1        exit 0 only when the domain serves every staged file byte for byte (else 2)
#
# Needs VERCEL_TOKEN (clawbot.env) to deploy. Prints SITE_URL=<vercel url> and,
# once the domain serves OUR page, LIVE=https://youragency.com. A bare HTTP 200
# is not enough — a registrar parking page answers 200 too — so "live" means the
# response body carries the site's own title. Never prints the token.
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"; VAULT_DIR="$(dirname "$(dirname "$DEPLOY_DIR")")"
cd "$VAULT_DIR"
[[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }
DOMAIN="$(python3 -c 'import yaml; c=yaml.safe_load(open("agents/config.yaml")); print((c.get("agency_site") or {}).get("domain") or "youragency.com")')"
PROJECT="$(python3 -c 'import yaml; c=yaml.safe_load(open("agents/config.yaml")); print((c.get("agency_site") or {}).get("vercel_project") or "your-agency-site")')"
SRC="site/$DOMAIN"
# api.vercel.com unreachable from the box (2026-11-12) → pin a Vercel edge for this run only (vercel_reach.sh)
if [[ -f "$DEPLOY_DIR/vercel_reach.sh" ]]; then source "$DEPLOY_DIR/vercel_reach.sh"
else vercel_reach() { :; }; vercel_fetch() { local o="$1" u="$2" c; shift 2; c="$(curl -sS -L -o "$o" -w '%{http_code}' "$@" "$u" 2>/dev/null)"; echo "${c:-000}"; }; fi
MARKER="$(grep -oE '<title>[^<]+' "$SRC/index.html" 2>/dev/null | head -1 | sed 's/<title>//' | cut -c1-40)"
[[ -n "$MARKER" ]] || MARKER="Your Name"

is_ours() { # is_ours <url> → 0 if the URL serves OUR page (status 200 AND the title matches)
  local body code
  body="$(mktemp)"
  code="$(vercel_fetch "$body" "$1" --max-time 20)"; [[ -n "$code" ]] || code=000
  if [[ "$code" == "200" ]] && grep -qF "$MARKER" "$body"; then rm -f "$body"; return 0; fi
  rm -f "$body"; echo "$code"; return 1
}

live_check() {
  echo "== live check (200 AND the page title \"$MARKER\" in the body — a parking page is not live)"
  local ok=1 c
  for h in "https://$DOMAIN" "https://www.$DOMAIN"; do
    if c="$(is_ours "$h")"; then echo "   ✅ $h serves our page"; [[ "$h" == "https://$DOMAIN" ]] && ok=0
    else echo "   ⏳ $h → ${c:-000} or not our page yet (DNS / certificate / parking page still in the way)"; fi
  done
  [[ $ok -eq 0 ]] && echo "LIVE=https://$DOMAIN" || echo "NOT_LIVE_YET=https://$DOMAIN"
  return $ok
}

served_is_staged() { # served_is_staged <stage-dir> → 0 when https://$DOMAIN serves every staged file byte for byte;
  # else prints the first file that differs. The title check above cannot tell this deploy from the last
  # one (same title), and an image-only edit changes no HTML at all — only the bytes can.
  local stage="$1" f rel url tmp bad=0
  tmp="$(mktemp)"
  while IFS= read -r -d '' f; do
    rel="${f#"$stage"/}"
    case "$rel" in vercel.json|.*|*/.*) continue ;; esac     # config and dotfiles are not served
    if [[ "$rel" == "index.html" ]]; then url="https://$DOMAIN/"; else url="https://$DOMAIN/$rel"; fi
    if [[ "$(vercel_fetch "$tmp" "$url" --max-time 30)" == 000 ]] || ! cmp -s "$tmp" "$f"; then echo "$rel"; bad=1; break; fi
  done < <(find "$stage" -type f -print0 | sort -z)
  rm -f "$tmp"; return $bad
}

if [[ "${1:-}" == "--check" ]]; then vercel_reach >/dev/null || true; live_check; exit $?; fi
[[ -n "${VERCEL_TOKEN:-}" ]] || { echo "❌ VERCEL_TOKEN not set (agents/deploy/clawbot.env)"; exit 1; }
vercel_reach || true
[[ -f "$SRC/index.html" ]] || { echo "❌ $SRC/index.html missing"; exit 1; }

echo "== deploying $SRC → Vercel project $PROJECT"
# Deploy from a COPY outside the repo: the CLI run inside the vault attached the commit's git author to the
# deployment and Vercel BLOCKED it (2026-09-20, "team configuration" — the author is not a team member). A
# plain folder carries no git metadata. The copy is linked to the project by id (.vercel/project.json from
# agency_site.vercel_project_id / client_sites.vercel_team_id), so no --name is needed; it stays as a fallback.
PROJECT_ID="$(python3 -c 'import yaml; c=yaml.safe_load(open("agents/config.yaml")); print((c.get("agency_site") or {}).get("vercel_project_id") or "")')"
TEAM_ID="$(python3 -c 'import yaml; c=yaml.safe_load(open("agents/config.yaml")); print((c.get("client_sites") or {}).get("vercel_team_id") or "")')"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
if [[ "${SITE_DEPLOY_FROM_COMMIT:-}" == "1" ]]; then
  # what the box deploys by itself is what is COMMITTED (site_autodeploy.sh stamps HEAD's tree as deployed):
  # a hand edit or a dead run's leftovers in the checkout must not go live under a commit's name
  git archive HEAD "$SRC" 2>/dev/null | tar -x -C "$STAGE" --strip-components=2 \
    || { echo "❌ could not stage $SRC from the commit (git archive HEAD)"; exit 1; }
  [[ -f "$STAGE/index.html" ]] || { echo "❌ $SRC/index.html is not in the commit"; exit 1; }
else
  cp -r "$SRC/." "$STAGE/"
fi
rm -f "$STAGE/README.md"
if [[ -n "$PROJECT_ID" && -n "$TEAM_ID" ]]; then
  mkdir -p "$STAGE/.vercel"
  printf '{"projectId":"%s","orgId":"%s"}\n' "$PROJECT_ID" "$TEAM_ID" > "$STAGE/.vercel/project.json"
  cd "$STAGE"; OUT="$(vercel deploy --prod --yes --token "$VERCEL_TOKEN" 2>&1)"; RC=$?
else
  cd "$STAGE"; OUT="$(vercel deploy --prod --yes --token "$VERCEL_TOKEN" --name "$PROJECT" 2>&1)"; RC=$?
fi
if [[ $RC -ne 0 ]]; then
  echo "   (deploy failed: $(echo "$OUT" | tail -1 | cut -c1-120)) — retrying via project link"
  vercel link --yes --project "$PROJECT" --token "$VERCEL_TOKEN" >/dev/null 2>&1 || true
  OUT="$(vercel deploy --prod --yes --token "$VERCEL_TOKEN" 2>&1)"; RC=$?
fi
URL="$(echo "$OUT" | grep -oE 'https://[a-z0-9.-]+\.vercel\.app' | tail -1)"
cd "$VAULT_DIR"
if [[ $RC -ne 0 || -z "$URL" ]]; then echo "❌ deploy failed:"; echo "$OUT" | tail -15; exit 1; fi
if is_ours "$URL" >/dev/null; then echo "SITE_URL=$URL (serves our page)"; else echo "SITE_URL=$URL (⚠️ deployed but the page body did not match — check the deploy output above)"; fi

echo "== attaching $DOMAIN and www.$DOMAIN to $PROJECT"
for h in "$DOMAIN" "www.$DOMAIN"; do
  R="$(vercel domains add "$h" "$PROJECT" --token "$VERCEL_TOKEN" 2>&1 | tail -2 | tr '\n' ' ')"
  echo "   $h: ${R:0:160}"
done

echo "== DNS at Namecheap (Advanced DNS) must be exactly:"
echo "   A      @          76.76.21.21           (delete the parking A records)"
echo "   CNAME  www        cname.vercel-dns.com  (delete the parking www record)"
echo "   CNAME  *.preview  cname.vercel-dns.com  (demo links on our own domain)"
echo "   keep every MX / TXT record (the mail MX, SPF, both DKIM keys, DMARC) untouched"
live_check
if [[ "${SITE_DEPLOY_STRICT:-}" == "1" ]]; then
  # exit 0 has to mean "the domain serves what was just staged", not "the CLI returned 0": a deployment
  # Vercel blocks, a domain attached to another project and DNS parked elsewhere all get this far
  echo "== served check (every staged file, byte for byte, on https://$DOMAIN)"
  MISS=""
  for i in 1 2 3; do
    if MISS="$(served_is_staged "$STAGE")"; then echo "SERVED=https://$DOMAIN (every staged file is what the domain serves)"; exit 0; fi
    [[ $i -lt 3 ]] && sleep "${SITE_SERVED_WAIT_S:-10}"
  done
  echo "❌ deployed, but https://$DOMAIN does not serve the staged $MISS — the new page is NOT live (a blocked deployment, the domain on another project, or DNS elsewhere)"
  exit 2
fi
exit 0
