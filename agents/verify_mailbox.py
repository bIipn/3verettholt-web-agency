#!/usr/bin/env python3
"""Verify a mailbox actually exists before spending a cold send on it.

Why this exists: on 2026-09-04 two of three cold sends hard-bounced
(`contact2@example.com` 550 no-such-user, `contact3@example.com` 554 relay
access denied). Both addresses came from a directory's published email field and
both passed the MX check that `send_email.py` already does — an MX record proves
the *domain* takes mail, not that the *mailbox* exists. The bounces tripped the
ramp cool-down and cost the day's budget.

This does the next check up: an SMTP `RCPT TO` probe against the domain's lowest
-preference MX, with no `DATA` and no message ever sent. Run against those same
two addresses it reproduces both rejections exactly, and returns ACCEPTED for
the one that delivered.

Read the verdicts honestly:
  ACCEPTED  - the server took the recipient. Safe to send.
  REJECTED  - 5xx at RCPT about the RECIPIENT. Do NOT send; find another address.
  BLOCKED   - 5xx about THIS BOX (its IP is on a blocklist), not about the
              recipient. Says nothing about the mailbox, and nothing about the
              real send either: cold mail leaves through the provider's relay,
              whose IPs are not this VPS's. Treat exactly like UNKNOWN.
  UNKNOWN   - timeout/refused/greylisted, or a catch-all domain that accepts
              everything. Proves nothing either way. Yahoo and some ISPs
              throttle port 25 from datacenter IPs and land here routinely.

UNKNOWN is not permission to skip judgement, and this tool sends nothing and
changes no rail — it only tells you whether an address is worth a send.

The probe binds to IPv4 for the same reason the send path does: this VPS's
IPv6 block is on public blocklists, and a probe refused for OUR address was
being read as "that mailbox would hard-bounce" — it cost two real prospects
two nights running, one with a demo already built (2026-09-15).

Usage:
    python3 agents/verify_mailbox.py addr@example.com [more@example.com ...]
    python3 agents/verify_mailbox.py --json addr@example.com
  python3 agents/verify_mailbox.py --own            # can OUR addresses receive at the domain's MX? (asks now; the send path uses the 1h cache)
"""

import argparse
import json
import re
import smtplib
import socket
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.config import CFG
from lib.state import STATE_DIR, now_iso, read_json, write_json

OWN_CACHE = STATE_DIR / "self_rcpt.json"     # {address: {verdict, code, detail, mx, ts}}
OWN_TTL = 3600

HELO_HOST = "youragency.com"


def _mail_from() -> str:
    """MAIL FROM for the RCPT probe: the primary mailbox's address (a live
    one — a probe from an address that no longer exists reads as spoofing)."""
    try:
        from lib import mailboxes as _M
        return _M.primary()["address"] or "mailbox2@youragency.com"
    except Exception:
        return "mailbox2@youragency.com"


MAIL_FROM = _mail_from()
TIMEOUT = 20

# A 5xx that names a blocklist is a verdict on the connecting IP, never on the
# mailbox. "relay access denied" is deliberately NOT here: that one means the
# server does not handle the recipient's domain, which IS a mailbox verdict.
BLOCK_RE = re.compile(
    r"blocklist|black-?list|blocked using|blocked by|spamhaus|spamcop|barracuda|senderscore|"
    r"dnsbl|\brbl\b|\bubl\b|bad reputation|poor reputation|ip reputation|"
    r"listed (?:in|by|at|on)|\bbanned\b|sender ip|client host .*(?:blocked|rejected)",
    re.I)


def _source_address():
    """Bind the probe to IPv4: this box's IPv6 block is on public blocklists,
    so an IPv6 probe gets refused for who we are rather than who we asked
    about. outreach.smtp_ipv4_only: false turns it off (same switch as the
    send path)."""
    out = CFG.get("outreach", {}) or {}
    return ("0.0.0.0", 0) if out.get("smtp_ipv4_only", True) else None


def about_us(detail: str, local_ip: str | None = None) -> bool:
    """True when a 5xx is about the connecting IP rather than the recipient —
    it names a blocklist, or it quotes the very address we connected from."""
    d = detail or ""
    if local_ip and local_ip in d:
        return True
    return bool(BLOCK_RE.search(d))


def mx_hosts(domain):
    """Lowest-preference-first MX hosts, resolved on PUBLIC DNS (DNS-over-HTTPS
    first, `dig @8.8.8.8` second). Returns None when neither resolver could be
    reached — "unverifiable" is not the same as "no MX".

    This box's own resolver has returned false NXDOMAIN on healthy domains
    (2026-09-01), so never trust the local stub for this.
    """
    try:
        from lib.dns import doh_query
        j = doh_query(domain, "MX")
    except Exception:
        j = None
    if j is not None:
        if j.get("Status") == 3:
            return []
        recs = []
        for a in j.get("Answer") or []:
            parts = str(a.get("data", "")).split()
            if len(parts) == 2 and parts[0].isdigit():
                recs.append((int(parts[0]), parts[1].rstrip(".")))
        if recs:
            return [h for _, h in sorted(recs)]
        if j.get("Status") == 0:
            # no MX: RFC 5321 implicit MX — mail goes to the domain's A record, if any
            try:
                a = doh_query(domain, "A")
            except Exception:
                a = None
            if a is None:
                return None
            return [domain] if (a.get("Status") == 0 and a.get("Answer")) else []
    # DoH answered something other than NOERROR / NXDOMAIN (SERVFAIL, REFUSED …), or
    # did not answer: that is "unverifiable", never "no MX" — read as REJECTED it shut
    # every mailbox of ours off for an hour on a resolver hiccup (review 2026-09-21)
    try:
        out = subprocess.run(
            ["dig", "+short", "@8.8.8.8", "MX", domain],
            capture_output=True, text=True, timeout=25,
        ).stdout
    except Exception:
        return None
    recs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit():
            recs.append((int(parts[0]), parts[1].rstrip(".")))
    if not recs:
        return None
    return [h for _, h in sorted(recs)]


def probe(address):
    domain = address.split("@")[-1]
    hosts = mx_hosts(domain)
    if hosts is None:
        return {"address": address, "verdict": "UNKNOWN", "code": None,
                "detail": "public DNS unreachable — could not look up MX", "mx": None}
    if not hosts:
        return {"address": address, "verdict": "REJECTED", "code": None,
                "detail": "no MX on public DNS", "mx": None}

    host = hosts[0]
    local_ip = None
    try:
        server = smtplib.SMTP(host, 25, timeout=TIMEOUT, source_address=_source_address())
        try:
            local_ip = server.sock.getsockname()[0]      # the address THEY see us on
        except Exception:
            local_ip = None
        server.ehlo(HELO_HOST)
        mcode, mmsg = server.mail(MAIL_FROM)
        if not (200 <= int(mcode or 0) < 300):
            # our envelope sender was refused before the recipient was even named:
            # a verdict on us (or the connection), never on the mailbox
            mdetail = mmsg.decode("utf-8", "replace") if isinstance(mmsg, bytes) else str(mmsg)
            try:
                server.quit()
            except Exception:
                pass
            blocked = about_us(mdetail, local_ip)
            return {"address": address, "verdict": "BLOCKED" if blocked else "UNKNOWN", "code": mcode,
                    "detail": (f"MAIL FROM refused: {mdetail}")[:160], "mx": host,
                    **({"local_ip": local_ip} if blocked else {})}
        code, msg = server.rcpt(address)
        try:
            server.quit()
        except Exception:
            pass
    except smtplib.SMTPResponseException as exc:
        # refused at the greeting, EHLO or MAIL FROM — never a recipient verdict
        detail = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        blocked = about_us(detail, local_ip)
        return {"address": address, "verdict": "BLOCKED" if blocked else "UNKNOWN", "code": exc.smtp_code,
                "detail": (f"refused before RCPT: {detail}")[:160], "mx": host,
                **({"local_ip": local_ip} if blocked else {})}
    except Exception as exc:
        return {"address": address, "verdict": "UNKNOWN", "code": None,
                "detail": f"{type(exc).__name__}: {exc}"[:120], "mx": host}

    detail = msg.decode("utf-8", "replace").strip() if isinstance(msg, bytes) else str(msg)
    if code in (250, 251):
        verdict = "ACCEPTED"
    elif 500 <= code < 600:
        # a blocklist hit is about US: the real send goes out through the mail
        # provider's relay, not this box, so it says nothing about deliverability
        verdict = "BLOCKED" if about_us(detail, local_ip) else "REJECTED"
    else:
        verdict = "UNKNOWN"
    out = {"address": address, "verdict": verdict, "code": code,
           "detail": detail[:160], "mx": host}
    if verdict == "BLOCKED":
        out["local_ip"] = local_ip
    return out


# ── our OWN addresses: does the domain's MX host take mail for them? ─────────
# One domain has one MX. Since 2026-09-18 mail for youragency.com lands at
# Google while three mailboxes still send from Namecheap: an address the MX
# host does not know (no mailbox, no alias there) still SENDS fine, and every
# reply to it bounces — a lead lost the moment they answer. So the machine
# asks the MX itself (RCPT TO, nothing sent), caches the answer for an hour,
# and send_email.py refuses cold mail from an address that came back REJECTED
# and answers a live thread from one that did not.
def own_cache() -> dict:
    return read_json(OWN_CACHE, {}) or {}


def own_deliverable(address: str, ttl: int = OWN_TTL, probe_now: bool = True) -> dict:
    """{"verdict": ACCEPTED|REJECTED|BLOCKED|UNKNOWN|NONE, "detail", "mx", "ts", "cached"}.
    NONE = never probed and probe_now is False (dry runs never touch the network)."""
    addr = (address or "").strip().lower()
    cache = own_cache()
    hit = cache.get(addr)
    if hit:
        try:
            age = (__import__("datetime").datetime.now(__import__("datetime").timezone.utc)
                   - __import__("datetime").datetime.fromisoformat(hit["ts"])).total_seconds()
        except Exception:
            age = ttl + 1
        if age <= ttl:
            return {**hit, "cached": True}
    if not probe_now:
        return {**(hit or {"verdict": "NONE", "detail": "not probed yet", "mx": None, "ts": ""}), "cached": bool(hit), "stale": bool(hit)}
    v = probe(addr)
    verdict = v.get("verdict", "UNKNOWN")
    if verdict == "REJECTED" and v.get("code") is None:
        # "no MX" for our OWN domain is a resolver problem, not a verdict on the address
        verdict = "UNKNOWN"
    row = {"verdict": verdict, "code": v.get("code"), "detail": str(v.get("detail", ""))[:160],
           "mx": v.get("mx"), "ts": now_iso()}
    if verdict in ("UNKNOWN", "BLOCKED") and hit and hit.get("verdict") in ("ACCEPTED", "REJECTED"):
        # an inconclusive probe (timeout, our IP refused) never overturns a definite answer:
        # a REJECTED must not be forgotten by one dropped connection, nor an ACCEPTED lost
        row = {**hit, "last_attempt": now_iso(), "note": f"probe inconclusive ({verdict}); prior {hit['verdict']} stands"}
    cache[addr] = row
    try:
        write_json(OWN_CACHE, cache)
    except Exception:
        pass
    return {**row, "cached": False}


def own_report(probe_now: bool = True, fresh: bool = False) -> list[dict]:
    """Every configured mailbox's address at its domain's MX, newest verdict.
    fresh=True asks the MX again whatever the cache says — the --own command
    is run right after an alias is added, and an hour-old REJECTED would only
    repeat the question."""
    from lib import mailboxes as _M
    out = []
    for mb in _M.mailboxes():
        r = own_deliverable(mb["address"], ttl=0 if fresh else OWN_TTL, probe_now=probe_now)
        out.append({"id": mb["id"], "address": mb["address"], **r})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("addresses", nargs="*")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--own", action="store_true",
                    help="probe OUR mailboxes' addresses at the domain's MX (nothing sent) and cache the verdicts: "
                         "an address the MX host does not know cannot receive replies")
    args = ap.parse_args()

    socket.setdefaulttimeout(TIMEOUT)
    if args.own:
        rows = own_report(probe_now=True, fresh=True)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                mark = {"ACCEPTED": "✅", "REJECTED": "❌", "BLOCKED": "⚠️ ", "UNKNOWN": "❓"}.get(r["verdict"], "❓")
                print(f"{mark} {r['id']:<10} {r['address']:<34} {r['verdict']:<9} at {r.get('mx') or '?'}  {str(r.get('detail', ''))[:70]}")
            bad = [r for r in rows if r["verdict"] == "REJECTED"]
            if bad:
                print(f"\n{len(bad)} address(es) the MX host does not know — replies to them bounce. Add each as an alias "
                      "at the host the MX names (LIVE_OPS.md 'Two mail hosts on one domain'); until then the machine "
                      "sends no cold mail from them and answers their threads from a mailbox that can receive.")
        print(f"OWN_REJECTED={sum(1 for r in rows if r['verdict'] == 'REJECTED')} OWN_OK={sum(1 for r in rows if r['verdict'] == 'ACCEPTED')}")
        return 1 if any(r["verdict"] == "REJECTED" for r in rows) else 0
    if not args.addresses:
        ap.print_help()
        return 2
    results = [probe(a) for a in args.addresses]

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"{r['address']:40} {r['verdict']:9} "
                  f"{r['code'] if r['code'] is not None else '-':>4}  "
                  f"{r['detail'][:70]}")

    if any(r["verdict"] == "BLOCKED" for r in results):
        ip = next((r.get("local_ip") for r in results if r.get("local_ip")), None)
        print(f"\nNOTE: BLOCKED = this box's IP{' (' + ip + ')' if ip else ''} is on a blocklist, "
              "not a verdict on the mailbox. Cold mail leaves through the provider's relay, "
              "so these addresses are still worth sending to.", file=sys.stderr)
    # non-zero if anything was outright rejected, so callers can gate on it
    return 1 if any(r["verdict"] == "REJECTED" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
