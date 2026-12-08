#!/usr/bin/env python3
"""Mail authentication check — SPF, DKIM and DMARC for every sending domain,
looked up on PUBLIC DNS (DNS-over-HTTPS; this box's resolver is not trusted).

Without all three, Gmail and Yahoo junk-folder cold mail on sight. This is the
first thing to run when seeds land in spam or replies stay at zero.

  python3 agents/mail_auth.py           # human table, exit 1 if SPF or DKIM is missing for ANY host our mailboxes send through
  python3 agents/mail_auth.py --json    # for health_check.sh
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

import yaml

from lib.dns import doh_query
from lib import mailboxes as MBX

HERE = Path(__file__).resolve().parent
from lib.config import CFG
AUTH = (CFG.get("outreach", {}) or {}).get("mail_auth", {}) or {}
SELECTORS = AUTH.get("dkim_selectors") or ["privateemail", "default", "google", "selector1", "selector2", "k1", "mail", "dkim"]


def _txt(name: str):
    """(status, [txt strings]) — status None = public DNS unreachable."""
    j = doh_query(name, "TXT")
    if j is None:
        return None, []
    vals = []
    for a in j.get("Answer") or []:
        d = str(a.get("data", ""))
        vals.append(d.replace('" "', "").strip('"'))
    return j.get("Status"), vals


# what each mail host needs published for the mail it SENDS
HOSTS = {
    "google": {"spf_include": "_spf.google.com", "selectors": ("google",),
               "fix": ("Google Workspace: add `include:_spf.google.com` to the ONE spf record; DKIM: Admin console → "
                       "Apps → Google Workspace → Gmail → Authenticate email → Generate new record → add TXT "
                       "google._domainkey at the DNS host → back in the console click Start authentication")},
    "namecheap private email": {"spf_include": "spf.privateemail.com", "selectors": ("privateemail", "default"),
               "fix": ("Namecheap Private Email: add `include:spf.privateemail.com` to the ONE spf record; DKIM: TXT "
                       "privateemail._domainkey (the key from Private Email → Domain settings)")},
}
SMTP_HOST_OPERATOR = (("gmail.com", "google"), ("google.com", "google"),
                      ("privateemail.com", "namecheap private email"), ("registrar-servers.com", "namecheap private email"),
                      ("office365.com", "microsoft"), ("outlook.com", "microsoft"), ("zoho.com", "zoho"))


def _smtp_operator(host: str) -> str:
    h = (host or "").lower().strip()
    for suffix, op in SMTP_HOST_OPERATOR:
        if h == suffix or h.endswith("." + suffix):
            return op
    return h


def sending_operators(domain: str) -> set:
    """The hosts our mailboxes on this domain actually send through, read off
    their SMTP hosts — since 2026-09-18 that is Namecheap AND Google, and each
    needs its own SPF include and DKIM selector."""
    ops = set()
    try:
        for mb in MBX.mailboxes():
            if mb.get("domain") == domain:
                ops.add(_smtp_operator(MBX.smtp_settings(mb)[0]))
    except Exception:
        pass
    return ops


def _mx_operator(hosts: list[str]) -> str:
    try:
        import ramp
        op = ramp.operator_from_mx(hosts)
        return "" if op in ("unresolved", "") else op
    except Exception:
        return ""


def check_domain(domain: str, senders: set | None = None) -> dict:
    out = {"domain": domain, "reachable": True}
    st, vals = _txt(domain)
    if st is None:
        return {"domain": domain, "reachable": False}
    spf = [v for v in vals if v.lower().startswith("v=spf1")]
    out["spf"] = spf[0] if spf else ""
    out["spf_count"] = len(spf)
    # exactly ONE spf record: two is a permerror, which receivers treat as no SPF at all
    out["spf_ok"] = len(spf) == 1 and ("-all" in spf[0] or "~all" in spf[0])
    if len(spf) > 1:
        out["spf"] = f"DUPLICATE ({len(spf)} v=spf1 records — delete all but one)"
    st, vals = _txt(f"_dmarc.{domain}")
    if st is None:
        return {"domain": domain, "reachable": False}
    dm = [v for v in vals if v.lower().startswith("v=dmarc1")]
    out["dmarc"] = dm[0] if dm else ""
    out["dmarc_ok"] = bool(dm)
    out["dmarc_policy"] = ""
    if dm:
        for part in dm[0].split(";"):
            k, _, v = part.strip().partition("=")
            if k.strip().lower() == "p":
                out["dmarc_policy"] = v.strip().lower()
    found = []
    for sel in SELECTORS:
        st, vals = _txt(f"{sel}._domainkey.{domain}")
        if st is None:
            return {"domain": domain, "reachable": False}
        if any("v=dkim1" in v.lower() or "k=rsa" in v.lower() or "p=" in v.lower() for v in vals):
            found.append(sel)
    out["dkim_selectors"] = found
    out["dkim_selector"] = found[0] if found else ""
    out["dkim_ok"] = bool(found)
    # MX: without it nothing can REPLY to us — every prospect answer would bounce
    mx = doh_query(domain, "MX")
    if mx is None:
        return {"domain": domain, "reachable": False}
    hosts = sorted(str(a.get("data", "")).split()[-1].rstrip(".").lower() for a in (mx.get("Answer") or [])
                   if len(str(a.get("data", "")).split()) == 2)
    out["mx"] = hosts
    out["mx_ok"] = bool(hosts)
    out["mx_operator"] = _mx_operator(hosts)
    # every host our mailboxes SEND through must be vouched for: its include in
    # SPF, its selector published. A key nobody sends with is a leftover. With
    # Namecheap and Google side by side (2026-09-18) both must be there; a lone
    # Namecheap key "passes DKIM" while Gmail signs with an unaligned
    # gappssmtp.com domain.
    senders = set(senders if senders is not None else sending_operators(domain))
    out["senders"] = sorted(senders)
    spf_l = (spf[0].lower() if len(spf) == 1 else "")
    out["spf_missing"] = sorted(op for op in senders if op in HOSTS and f"include:{HOSTS[op]['spf_include']}" not in spf_l)
    out["dkim_missing"] = sorted(op for op in senders if op in HOSTS and not any(sel in HOSTS[op]["selectors"] for sel in found))
    out["stale"] = []
    for op, spec in HOSTS.items():
        if op in senders:
            continue
        if f"include:{spec['spf_include']}" in spf_l:
            out["stale"].append(f"SPF includes {spec['spf_include']} but no mailbox sends through {op}")
        for sel in found:
            if sel in spec["selectors"]:
                out["stale"].append(f"DKIM record {sel}._domainkey is {op}'s key, and no mailbox sends through {op}")
    out["spf_ok"] = out["spf_ok"] and not out["spf_missing"]
    out["dkim_ok"] = out["dkim_ok"] and not out["dkim_missing"]
    if senders & set(HOSTS):
        out["dkim_selector"] = ", ".join(sel for sel in found if any(sel in HOSTS[op]["selectors"] for op in senders)) or out["dkim_selector"]
    out["fix"] = " · ".join(HOSTS[op]["fix"] for op in sorted(set(out["spf_missing"]) | set(out["dkim_missing"])))
    out["mx_note"] = ""
    if out["mx_operator"] and senders and out["mx_operator"] not in senders | {""}:
        out["mx_note"] = (f"inbound lands at {out['mx_operator']}, which none of our mailboxes sends through — "
                          f"every sending address needs a mailbox or alias there or replies to it bounce")
    elif out["mx_operator"] and len(senders & set(HOSTS)) > 1:
        others = sorted((senders & set(HOSTS)) - {out["mx_operator"]})
        out["mx_note"] = (f"inbound lands at {out['mx_operator']}: every address on {', '.join(others)} must exist there "
                          f"as an alias, or replies to it bounce")
    out["ok"] = out["spf_ok"] and out["dkim_ok"] and out["mx_ok"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    results = [check_domain(d) for d in MBX.domains()]
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            if not r.get("reachable"):
                print(f"{r['domain']}: public DNS unreachable — cannot verify")
                continue
            op = r.get("mx_operator") or "unknown host"
            print(f"{r['domain']}  (inbound MX: {op} · sending through: {', '.join(r.get('senders') or []) or '?'})")
            spf_note = "".join(f" — missing include:{HOSTS[o]['spf_include']} ({o} sends)" for o in r.get("spf_missing") or [])
            print(f"  SPF   {'OK ' if r['spf_ok'] else 'MISSING'}  {r['spf'][:90]}{spf_note}")
            dk_note = "".join(f" — missing {HOSTS[o]['selectors'][0]}._domainkey ({o} signs with it)" for o in r.get("dkim_missing") or [])
            print(f"  DKIM  {'OK ' if r['dkim_ok'] else 'MISSING'}  selector={r['dkim_selector'] or '-'}{dk_note}")
            print(f"  DMARC {'OK ' if r['dmarc_ok'] else 'MISSING'}  p={r['dmarc_policy'] or '-'}  {r['dmarc'][:80]}")
            print(f"  MX    {'OK ' if r['mx_ok'] else 'MISSING'}  {', '.join(r['mx']) or '(no mail server — replies cannot be delivered)'}")
            if r.get("mx_note"):
                print(f"  ℹ️  {r['mx_note']}")
            try:
                from verify_mailbox import own_cache
                cache = own_cache()
                for mb in MBX.mailboxes():
                    if mb.get("domain") != r["domain"]:
                        continue
                    v = cache.get(mb["address"]) or {}
                    if v:
                        mark = {"ACCEPTED": "✅", "REJECTED": "❌"}.get(v.get("verdict"), "❓")
                        print(f"     {mark} {mb['id']:<10} {mb['address']:<34} {v.get('verdict', '?')} at the MX"
                              + ("  — replies to it bounce until it is an alias there" if v.get("verdict") == "REJECTED" else ""))
                    else:
                        print(f"     ❓ {mb['id']:<10} {mb['address']:<34} not probed yet — python3 agents/verify_mailbox.py --own")
            except Exception:
                pass
            for st in r.get("stale") or []:
                print(f"  ⚠️  leftover: {st} — harmless, remove it when that host is gone for good")
            if not r["ok"]:
                print("  → fix at the DNS host before sending more. " + (r.get("fix") or
                      "Publish SPF with every sending host's include, each host's DKIM selector, and a DMARC record."))
    return 0 if all(r.get("ok") for r in results if r.get("reachable")) else 1


if __name__ == "__main__":
    sys.exit(main())
