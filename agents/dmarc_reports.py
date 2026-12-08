#!/usr/bin/env python3
"""DMARC aggregate reports — what Gmail, Yahoo and Microsoft actually saw.

The domain's DMARC record asks every big receiver to mail back a daily XML
report (the rua= address — hey@ here), so they already arrive; nobody reads
zipped XML on a phone. This reads them off IMAP (every mailbox, since the domain's MX
decides where that address's mail really lands), keeps one summary row per
report in agents/state/dmarc_reports.jsonl, and files the message under a
DMARC folder so the inbox the owner reads stays his.

  python3 agents/dmarc_reports.py            # last 30 days per receiver: aligned pass rate, DKIM d= seen, sources not ours
  python3 agents/dmarc_reports.py --scan     # read new reports off every mailbox and file them (daily, run_seed_probe.sh)
  python3 agents/dmarc_reports.py --json     # health_check.sh row

The seed probes say where OUR notes land. These say how every prospect's
provider authenticated every real send — SPF aligned, DKIM aligned and for
WHICH domain — and whether anyone else is sending as the domain. The DMARC
policy stays p=none until these show aligned passes for weeks; only then is
p=quarantine safe (a wrong move there junk-folders every prospect email).
"""
from __future__ import annotations
import argparse
import email
import gzip
import imaplib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from xml.etree import ElementTree as ET

from lib.state import STATE_DIR, append_jsonl, now_iso
from lib import mailboxes as MBX

REPORTS_LOG = STATE_DIR / "dmarc_reports.jsonl"
FOLDER = "DMARC"
SUBJECT_KEY = "Report Domain"
XML_TYPES = ("application/zip", "application/x-zip-compressed", "application/gzip", "application/x-gzip",
             "application/xml", "text/xml", "application/octet-stream")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def records() -> list[dict]:
    if not REPORTS_LOG.exists():
        return []
    out = []
    for line in REPORTS_LOG.read_text().splitlines():
        try:
            j = json.loads(line)
            if isinstance(j, dict):
                out.append(j)
        except Exception:
            pass
    return out


# ── the XML ──────────────────────────────────────────────────────────────────
def _txt(el, path: str, default: str = "") -> str:
    node = el.find(path) if el is not None else None
    return (node.text or "").strip() if node is not None and node.text else default


def parse_report(xml_bytes: bytes) -> dict:
    """RFC 7489 aggregate report → {"org", "report_id", "begin", "end", "domain",
    "policy", "adkim", "aspf", "rows": [...]}. One row per <record>:
    source_ip, count, disposition, dkim/spf = the ALIGNED verdicts DMARC used,
    dkim_domain / spf_domain = whose signature / envelope the receiver saw."""
    root = ET.fromstring(xml_bytes)
    for el in root.iter():                       # some receivers namespace the schema; the tags are the same
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.rpartition("}")[2]
    if root.tag != "feedback":
        raise ValueError(f"not a DMARC aggregate report (root <{root.tag}>)")
    meta = root.find("report_metadata")
    pol = root.find("policy_published")
    def _epoch(v: str) -> str:
        try:
            return datetime.fromtimestamp(int(v), timezone.utc).isoformat()
        except Exception:
            return ""
    out = {"org": _txt(meta, "org_name"), "report_id": _txt(meta, "report_id"),
           "begin": _epoch(_txt(meta, "date_range/begin")), "end": _epoch(_txt(meta, "date_range/end")),
           "domain": _txt(pol, "domain").lower(), "policy": _txt(pol, "p").lower(),
           "adkim": _txt(pol, "adkim", "r").lower(), "aspf": _txt(pol, "aspf", "r").lower(), "rows": []}
    for rec in root.findall("record"):
        row = rec.find("row")
        pe = row.find("policy_evaluated") if row is not None else None
        ar = rec.find("auth_results")
        dk = ar.findall("dkim") if ar is not None else []
        sp = ar.findall("spf") if ar is not None else []
        try:
            count = int(_txt(row, "count", "0") or 0)
        except ValueError:
            count = 0
        out["rows"].append({
            "source_ip": _txt(row, "source_ip"), "count": count,
            "disposition": _txt(pe, "disposition").lower(), "dkim": _txt(pe, "dkim").lower(), "spf": _txt(pe, "spf").lower(),
            "header_from": _txt(rec, "identifiers/header_from").lower(),
            "dkim_domain": ",".join(sorted({_txt(d, "domain").lower() for d in dk if _txt(d, "domain")})),
            "dkim_raw": ",".join(sorted({_txt(d, "result").lower() for d in dk if _txt(d, "result")})),
            "spf_domain": ",".join(sorted({_txt(s, "domain").lower() for s in sp if _txt(s, "domain")})),
            "spf_raw": ",".join(sorted({_txt(s, "result").lower() for s in sp if _txt(s, "result")})),
        })
    if not out["org"] and not out["rows"]:
        raise ValueError("empty report: no org_name and no records")   # nothing to file, and the message stays put
    return out


def extract_xml(msg) -> list[bytes]:
    """Every aggregate-report XML inside a message: zipped, gzipped, or bare."""
    found = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ctype = (part.get_content_type() or "").lower()
        name = (part.get_filename() or "").lower()
        if ctype not in XML_TYPES and not name.endswith((".zip", ".gz", ".xml")):
            continue
        payload = part.get_payload(decode=True) or b""
        if not payload:
            continue
        if payload[:2] == b"PK" or name.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(payload)) as z:
                    for n in z.namelist():
                        if n.lower().endswith(".xml"):
                            found.append(z.read(n))
            except Exception:
                continue
        elif payload[:2] == b"\x1f\x8b" or name.endswith(".gz"):
            try:
                found.append(gzip.decompress(payload))
            except Exception:
                continue
        elif b"<feedback" in payload[:2000]:
            found.append(payload)
    return found


# ── the summary ──────────────────────────────────────────────────────────────
def summarise(days: int = 30, reps: list[dict] | None = None) -> dict:
    """Totals over the reports whose window ENDED inside the last `days`.
    dmarc pass = the receiver found an aligned SPF or an aligned DKIM (that is
    the DMARC rule); the two are also counted apart, because DKIM aligned is
    the one that survives forwarding and the one a wrong d= silently loses."""
    reps = records() if reps is None else reps
    ever = max((r.get("end") or r.get("ts", "") for r in reps), default="")
    cutoff = (_now() - timedelta(days=days)).isoformat()
    reps = [r for r in reps if (r.get("end") or r.get("ts", "")) >= cutoff]
    tot = {"reports": len(reps), "days": days, "messages": 0, "pass": 0, "dkim_aligned": 0, "spf_aligned": 0,
           "quarantined": 0, "rejected": 0, "dkim_domains": {}, "orgs": {}, "unaligned_sources": {},
           "last_report": max((r.get("end") or r.get("ts", "") for r in reps), default=""),
           "last_report_ever": ever,
           "policy": next((r.get("policy") for r in reversed(reps) if r.get("policy")), "")}
    for r in reps:
        org = (r.get("org") or "?").lower()
        o = tot["orgs"].setdefault(org, {"messages": 0, "pass": 0})
        for row in r.get("rows") or []:
            n = int(row.get("count") or 0)
            tot["messages"] += n
            o["messages"] += n
            dk_ok, sp_ok = row.get("dkim") == "pass", row.get("spf") == "pass"
            if dk_ok:
                tot["dkim_aligned"] += n
            if sp_ok:
                tot["spf_aligned"] += n
            if dk_ok or sp_ok:
                tot["pass"] += n
                o["pass"] += n
            else:
                ip = row.get("source_ip") or "?"
                tot["unaligned_sources"][ip] = tot["unaligned_sources"].get(ip, 0) + n
            if row.get("disposition") == "quarantine":
                tot["quarantined"] += n
            elif row.get("disposition") == "reject":
                tot["rejected"] += n
            for d in (row.get("dkim_domain") or "").split(","):
                if d:
                    tot["dkim_domains"][d] = tot["dkim_domains"].get(d, 0) + n
    tot["pass_rate"] = round(tot["pass"] / tot["messages"], 3) if tot["messages"] else None
    tot["dkim_rate"] = round(tot["dkim_aligned"] / tot["messages"], 3) if tot["messages"] else None
    return tot


def verdict(tot: dict, domains: list[str] | None = None) -> tuple[str, str]:
    """(OK|WARN|INFO, one line) for the health check."""
    domains = [d.lower() for d in (domains or MBX.domains())]
    if not tot["reports"]:
        if tot.get("last_report_ever"):
            return "WARN", (f"no DMARC report in the last {tot['days']}d (the last one ended {tot['last_report_ever'][:10]}) — "
                            f"receivers send one per day of traffic; python3 agents/dmarc_reports.py --scan")
        return "INFO", ("no DMARC aggregate reports read yet — they arrive at the rua= address a day after "
                        "sending to a Gmail/Yahoo address; python3 agents/dmarc_reports.py --scan")
    if not tot["messages"]:
        return "INFO", f"{tot['reports']} report(s), no messages in them yet"
    ours = sum(n for d, n in tot["dkim_domains"].items() if d in domains or any(d.endswith("." + x) for x in domains))
    line = (f"{tot['messages']} msgs / {tot['reports']} reports in {tot['days']}d · aligned pass {int(round(100 * tot['pass_rate']))}% "
            f"(dkim {int(round(100 * tot['dkim_rate']))}%, spf {int(round(100 * tot['spf_aligned'] / tot['messages']))}%)")
    if tot["orgs"]:
        line += " · " + ", ".join(f"{o} {v['pass']}/{v['messages']}" for o, v in sorted(tot["orgs"].items()))
    bad = []
    if tot["pass_rate"] < 0.95:
        top = sorted(tot["unaligned_sources"].items(), key=lambda kv: -kv[1])[:3]
        bad.append("unaligned mail from " + ", ".join(f"{ip} ({n})" for ip, n in top)
                   + " — ours misconfigured, or someone sending as the domain")
    if tot["dkim_aligned"] == 0:
        seen = ", ".join(sorted(tot["dkim_domains"])) or "no signature"
        bad.append(f"no DKIM aligned to the domain (signatures seen: {seen}) — DMARC rides on SPF alone and breaks on any forward")
    elif ours and tot["dkim_rate"] < 0.8:
        bad.append(f"DKIM aligned on only {int(round(100 * tot['dkim_rate']))}%")
    if tot["quarantined"] or tot["rejected"]:
        bad.append(f"{tot['quarantined']} quarantined / {tot['rejected']} rejected by policy")
    if bad:
        return "WARN", line + " — " + "; ".join(bad)
    return "OK", line + (f" · p={tot['policy']}" if tot.get("policy") else "")


# ── the scan ─────────────────────────────────────────────────────────────────
def _scan_mailbox(mb: dict, seen: set, archive: bool, limit: int) -> tuple[int, int, int, int] | None:
    """(new, skipped, moved, noreport) for one mailbox, None when it could not be read."""
    pw = MBX.password(mb)
    if not pw:
        print(f"[{mb['id']}] no password in clawbot.env ({mb['password_env']}) — not read")
        return None
    host, port, user = MBX.imap_settings(mb)
    try:
        M = imaplib.IMAP4_SSL(host, port, timeout=60)
        M.login(user, pw)
    except Exception as e:
        print(f"[{mb['id']}] IMAP login failed: {type(e).__name__}: {str(e)[:80]}")
        return None
    new = moved = skipped = noreport = 0
    have_folder = False
    for folder in ["INBOX", FOLDER]:
        try:
            typ, _ = M.select(f'"{folder}"', readonly=not archive)
            if typ != "OK":
                continue
            if folder == FOLDER:
                have_folder = True
        except Exception:
            continue
        try:
            typ, data = M.uid("SEARCH", None, "SUBJECT", f'"{SUBJECT_KEY}"')
            uids = data[0].split() if typ == "OK" and data and data[0] else []
        except Exception:
            uids = []
        for u in uids[-limit:]:
            try:
                typ, data = M.uid("FETCH", u, "(BODY.PEEK[])")
                raw = b"".join(part[1] for part in (data or [])
                               if isinstance(part, tuple) and len(part) > 1 and isinstance(part[1], (bytes, bytearray)))
                if not raw:
                    continue
                msg = email.message_from_bytes(raw)
                key = str(msg.get("Message-ID", "")).strip() or f"{folder}:{u.decode() if isinstance(u, bytes) else u}"
                is_report = key in seen
                if is_report:
                    skipped += 1
                else:
                    reps = []
                    for x in extract_xml(msg):
                        try:
                            reps.append(parse_report(x))
                        except Exception:
                            continue
                    for rep in reps:
                        append_jsonl(REPORTS_LOG, {"ts": now_iso(), "key": key, "mailbox": mb["id"],
                                                   "from": parseaddr(str(msg.get("From", "")))[1].lower(), **rep})
                        new += 1
                        seen.add(key)
                        is_report = True
                    if not reps:
                        noreport += 1     # a subject that only looks like one: left exactly where it is
                if archive and folder == "INBOX" and is_report:
                    if not have_folder:
                        try:
                            M.create(FOLDER)
                        except Exception:
                            pass
                        have_folder = True
                    try:
                        typ, _ = M.uid("MOVE", u, FOLDER)
                        if typ == "OK":
                            moved += 1
                    except Exception:
                        pass          # a server without MOVE keeps it in the inbox; never COPY+DELETE here
            except Exception as e:
                print(f"  (skipped one message: {type(e).__name__}: {str(e)[:100]})", file=sys.stderr)
                continue
    try:
        M.logout()
    except Exception:
        pass
    print(f"[{mb['id']}] {new} new report(s), {skipped} already read, {moved} filed under {FOLDER}"
          + (f", {noreport} message(s) with a report-like subject but no report — left alone" if noreport else ""))
    return new, skipped, moved, noreport


def scan(prefer: str = "", archive: bool = True, limit: int = 200) -> int:
    """Read the reports off EVERY mailbox we can log in to (or --mailbox one).
    The DMARC record's rua= names one address, but where that address's mail
    lands depends on the domain's MX — with two mail hosts on one domain
    (2026-09-18) the reports sit wherever inbound goes, so every inbox is read
    rather than guessing from DNS."""
    if prefer:
        mb = MBX.by_id(prefer) or MBX.by_address(prefer)
        if not mb:
            print(f"REFUSED — no mailbox {prefer!r} in config")
            return 2
        mbs = [mb]
    else:
        mbs = MBX.mailboxes()
    seen = {r.get("key") for r in records()}
    tot_new = tot_moved = read = 0
    for mb in mbs:
        r = _scan_mailbox(mb, seen, archive, limit)
        if r is None:
            continue
        read += 1
        tot_new += r[0]
        tot_moved += r[2]
    if not read:
        print("REFUSED — no mailbox could be read (passwords / IMAP)")
        return 3
    print(f"DMARC_NEW={tot_new} DMARC_MOVED={tot_moved} MAILBOXES_READ={read}/{len(mbs)}")
    return 0


def show(days: int) -> int:
    tot = summarise(days)
    status, line = verdict(tot)
    print(f"{status}  {line}")
    if not tot["messages"]:
        return 0
    print(f"DKIM signatures seen: " + ", ".join(f"{d} ×{n}" for d, n in sorted(tot["dkim_domains"].items(), key=lambda kv: -kv[1])))
    if tot["unaligned_sources"]:
        print("unaligned sources (neither SPF nor DKIM aligned — a forward, a misconfiguration, or not us):")
        for ip, n in sorted(tot["unaligned_sources"].items(), key=lambda kv: -kv[1])[:10]:
            print(f"  {ip:<40} {n}")
    reps = sorted(records(), key=lambda r: r.get("end") or r.get("ts", ""))[-8:]
    print("newest reports:")
    for r in reps:
        msgs = sum(int(x.get("count") or 0) for x in r.get("rows") or [])
        ok = sum(int(x.get("count") or 0) for x in r.get("rows") or [] if x.get("dkim") == "pass" or x.get("spf") == "pass")
        print(f"  {(r.get('end') or r.get('ts', ''))[:10]}  {(r.get('org') or '?'):<18} {ok}/{msgs} aligned")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scan", action="store_true", help="read new reports off the rua mailbox (and file them under DMARC)")
    ap.add_argument("--keep", action="store_true", help="with --scan: leave the report messages where they are")
    ap.add_argument("--mailbox", default="", help="with --scan: read only this mailbox (default: every one with a password)")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.scan:
        return scan(prefer=a.mailbox, archive=not a.keep)
    if a.json:
        tot = summarise(a.days)
        status, line = verdict(tot)
        print(json.dumps({**tot, "status": status, "line": line}, indent=2))
        return 0
    return show(a.days)


if __name__ == "__main__":
    sys.exit(main())
