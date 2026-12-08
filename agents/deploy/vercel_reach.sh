# shellcheck shell=bash
# Sourced by deploy_demo.sh, alias_demo.sh and deploy_site.sh before their first `vercel` call.
#
# From 2026-11-12 14:15 UTC the box could not connect to api.vercel.com's address (76.76.21.21, connect timed
# out) while Vercel's other edges answered (76.76.21.93, .142, 66.33.60.66). Every run then rebuilt a DNS preload
# under /tmp from its memory notes — gone at the next reboot. This makes the fallback part of the scripts:
#
#   vercel_reach   api.vercel.com answers → nothing changes. It does not → the first edge in VERCEL_EDGE_IPS
#                  that answers FOR api.vercel.com (TLS and all) is pinned for this process and its children
#                  only: NODE_OPTIONS preloads vercel_pin.cjs (the vercel CLI's DNS answer for the API hosts),
#                  and VERCEL_PIN_IP is exported for vercel_fetch. Prints VERCEL_PIN=<ip>, or VERCEL_UNREACHABLE
#                  (return 1; the caller goes on and the vercel CLI reports its own error).
#   vercel_fetch <out-file> <url> [curl args…]
#                  prints the HTTP status (000 = no answer). With no pin it is the plain curl it always was. With a
#                  pin: a host whose every address is one that did not answer goes straight to the pinned edge; any
#                  other host is tried directly (connect timeout VERCEL_REACH_TIMEOUT_S) and, when that cannot
#                  connect and its DNS points at Vercel (76.76.21.x / 66.33.60.x), asked again through the edge. A
#                  host whose DNS points elsewhere (a parking page) is never re-routed — the served checks exist
#                  to catch exactly that.
#
# VERCEL_EDGE_IPS (clawbot.env) overrides the candidates; VERCEL_REACH_TIMEOUT_S the connect timeout (default 6).

_vercel_status() { # _vercel_status <url> [curl args…] → the HTTP status, 000 when nothing answered
  local url="$1" code; shift
  code="$(curl -sS -o /dev/null -w '%{http_code}' --connect-timeout "${VERCEL_REACH_TIMEOUT_S:-6}" --max-time 20 "$@" "$url" 2>/dev/null)"
  [[ "$code" =~ ^[1-5][0-9][0-9]$ ]] && echo "$code" || echo 000
}

vercel_reach() {
  local here ip
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if [[ -n "${VERCEL_PIN_IP:-}" && "${NODE_OPTIONS:-}" == *vercel_pin.cjs* ]]; then
    return 0                                        # already pinned by a parent (site_autodeploy → deploy_site)
  fi
  if [[ "$(_vercel_status https://api.vercel.com/v2/user)" != 000 ]]; then
    return 0                                        # the usual case: a 401/403 without a token is an answer
  fi
  for ip in ${VERCEL_EDGE_IPS:-76.76.21.93 76.76.21.142 66.33.60.66}; do
    [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || continue
    if [[ "$(_vercel_status https://api.vercel.com/v2/user --resolve "api.vercel.com:443:$ip")" != 000 ]]; then
      export VERCEL_PIN_IP="$ip" VERCEL_PIN_HOSTS="${VERCEL_PIN_HOSTS:-api.vercel.com vercel.com}"
      # the addresses that did not answer: a host that resolves only to them goes straight to the pinned edge
      VERCEL_DOWN_IPS="$(getent ahostsv4 api.vercel.com 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ')"
      export VERCEL_DOWN_IPS
      export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require $here/vercel_pin.cjs"
      echo "VERCEL_PIN=$ip — api.vercel.com did not answer from this box; this run's vercel calls go through that Vercel edge"
      return 0
    fi
  done
  echo "VERCEL_UNREACHABLE — neither api.vercel.com nor the edges in VERCEL_EDGE_IPS (${VERCEL_EDGE_IPS:-76.76.21.93 76.76.21.142 66.33.60.66}) answered from this box"
  return 1
}

vercel_fetch() {
  local out="$1" url="$2" code host ips ip dead=1; shift 2
  if [[ -z "${VERCEL_PIN_IP:-}" ]]; then        # the usual case: exactly the curl it always was
    code="$(curl -sS -L -o "$out" -w '%{http_code}' "$@" "$url" 2>/dev/null)"
    [[ "$code" =~ ^[1-5][0-9][0-9]$ ]] && echo "$code" || echo 000
    return 0
  fi
  host="${url#*://}"; host="${host%%/*}"; host="${host%%:*}"
  ips="$(getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ')"
  # a host whose every address is one that did not answer (the apex A record IS 76.76.21.21) never gets a direct
  # try: waiting out --max-time per file pushed the site's served check past site_autodeploy's 300 s
  [[ -n "${ips// /}" ]] || dead=0
  for ip in $ips; do [[ " ${VERCEL_DOWN_IPS:-} " == *" $ip "* ]] || dead=0; done
  code=000
  if [[ $dead == 0 ]]; then
    code="$(curl -sS -L -o "$out" -w '%{http_code}' --connect-timeout "${VERCEL_REACH_TIMEOUT_S:-6}" "$@" "$url" 2>/dev/null)"
    [[ "$code" =~ ^[1-5][0-9][0-9]$ ]] || code=000
  fi
  if [[ "$code" == 000 && " $ips" =~ \ (76\.76\.21\.|66\.33\.60\.) ]]; then
    code="$(curl -sS -L -o "$out" -w '%{http_code}' --resolve "$host:443:$VERCEL_PIN_IP" "$@" "$url" 2>/dev/null)"
    [[ "$code" =~ ^[1-5][0-9][0-9]$ ]] || code=000
  fi
  echo "$code"
}
