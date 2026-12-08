#!/usr/bin/env python3
"""Add sending mailboxes with zero typing — a provider CSV in, mailboxes wired.

Buying mailboxes is the owner's job (a cold-email infrastructure provider, Google
Workspace, or more Namecheap mailboxes); wiring them is this script's. It:

  1. reads the provider's CSV (columns are auto-detected: email/login,
     password, smtp host/port, imap host/port, first name) — or one mailbox
     from flags,
  2. tests that each mailbox can actually log in over SMTP and IMAP (nothing
     is sent),
  3. appends each password to agents/deploy/clawbot.env as SMTP_PASSWORD_<ID>
     (never printed, never committed — clawbot.env is gitignored),
  4. appends the mailbox to agents/mailboxes.yaml (addresses only, no secrets),
     which lib/mailboxes.py merges with config.yaml. Each new mailbox ramps
     from day 0 on its own history, gets scanned for replies, and is seeded.

  python3 agents/add_mailboxes.py --csv ~/mailboxes.csv [--provider google|namecheap|zoho|outlook] [--dry-run]
  python3 agents/add_mailboxes.py --add sam@domain.com --password 'xxx' --provider google [--name "Your Name"]
  python3 agents/add_mailboxes.py --list
  python3 agents/add_mailboxes.py --remove sam@domain.com     # keeps its history; its threads are refused

Provider presets fill in SMTP/IMAP hosts when the CSV has none:
  google    smtp.gmail.com:587      imap.gmail.com:993        (needs an App Password per user)
  namecheap mail.privateemail.com:465 mail.privateemail.com:993
  zoho      smtp.zoho.com:465       imap.zoho.com:993
  outlook   smtp.office365.com:587  outlook.office365.com:993

The CSV is deleted after a successful import unless --keep-csv (it holds
passwords). Delete it yourself if the import fails.
"""
from __future__ import annotations
import argparse
import csv
import imaplib
import os
import re
import smtplib
import ssl
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib import mailboxes as MBX  # noqa: E402

ENV_FILE = Path(os.getenv("CLAWBOT_ENV_FILE", "") or (HERE / "deploy" / "clawbot.env")).expanduser()
MB_FILE = MBX.MAILBOXES_FILE


def _write_registry(text: str) -> None:
    """Atomic: a reader (the ramp, the gate) that stats the file mid-write must
    never see — or cache — a half-written registry."""
    import os, tempfile
    MB_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".mailboxes-", suffix=".yaml", dir=str(MB_FILE.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, MB_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
PRESETS = {
    "google": ("smtp.gmail.com", 587, "imap.gmail.com", 993),
    "namecheap": ("mail.privateemail.com", 465, "mail.privateemail.com", 993),
    "zoho": ("smtp.zoho.com", 465, "imap.zoho.com", 993),
    "outlook": ("smtp.office365.com", 587, "outlook.office365.com", 993),
}
COLS = {
    "address": ("email", "e-mail", "address", "login", "user", "username", "mailbox", "account"),
    "password": ("password", "pass", "pwd", "app password", "app_password", "secret"),
    "smtp_host": ("smtp host", "smtp_host", "smtp server", "smtp_server", "smtp", "outgoing"),
    "smtp_port": ("smtp port", "smtp_port"),
    "imap_host": ("imap host", "imap_host", "imap server", "imap_server", "imap", "incoming"),
    "imap_port": ("imap port", "imap_port"),
    "from_name": ("first name", "first_name", "firstname", "name", "from name", "from_name", "display name", "sender name"),
}


EXCLUDE = {  # a header containing one of these can never be that field
    "address": ("password", "pass", "name"),
    "from_name": ("user", "login", "mail", "domain", "host", "server"),
    "smtp_host": ("port", "user", "pass"),
    "imap_host": ("port", "user", "pass"),
    "password": ("hint", "reset"),
}


def _detect(headers: list[str]) -> dict:
    """Map our field names to the CSV's column indexes by header keywords:
    exact header matches first, then substring matches, never a header that
    carries one of the field's exclusion words."""
    low = [h.strip().lower().lstrip("\ufeff") for h in headers]
    out = {}
    for field, keys in COLS.items():
        excl = EXCLUDE.get(field, ())
        for exact in (True, False):
            for key in keys:
                for i, h in enumerate(low):
                    if i in out.values() or any(x in h for x in excl):
                        continue
                    if (h == key) if exact else (key in h):
                        out[field] = i
                        break
                if field in out:
                    break
            if field in out:
                break
    return out


def _slug(local: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", local.lower()).strip("_") or "mb"


def _env_lines() -> list[str]:
    return ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []


def _env_has(name: str) -> bool:
    return any(re.match(rf"^\s*(export\s+)?{re.escape(name)}=", l) for l in _env_lines())


def _quote(v: str) -> str:
    return "'" + v.replace("'", "'\"'\"'") + "'"


class RegistryError(Exception):
    pass


def _existing() -> dict:
    """agents/mailboxes.yaml as a dict. A file that exists but does not parse is
    an ERROR — never silently replaced (that would drop every imported mailbox)."""
    if not MB_FILE.exists():
        return {"mailboxes": []}
    try:
        data = yaml.safe_load(MB_FILE.read_text())
    except Exception as e:
        raise RegistryError(f"{MB_FILE} does not parse ({type(e).__name__}) — fix or move it before importing")
    if data is None:
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("mailboxes", []), list):
        raise RegistryError(f"{MB_FILE} is not a mapping with a 'mailboxes' list — fix or move it before importing")
    data.setdefault("mailboxes", [])
    return data


def _ids_in_use() -> set:
    """Every id and env name already spoken for: enabled AND disabled config
    entries (their SMTP_PASSWORD_<ID> must stay theirs), plus mailboxes.yaml."""
    ids = {m["id"] for m in MBX.mailboxes()}
    for i, m in enumerate(MBX.OUT.get("mailboxes") or []):
        if not isinstance(m, dict):
            continue
        addr = str(m.get("address") or "").strip().lower()
        ids.add(str(m.get("id") or (addr.split("@")[0] if addr else f"mb{i}")))
    ids |= {str(m.get("id")) for m in _existing()["mailboxes"] if isinstance(m, dict) and m.get("id")}
    return ids


def test_login(addr: str, pw: str, smtp_host: str, smtp_port: int, imap_host: str, imap_port: int) -> tuple[bool, str]:
    ctx = ssl.create_default_context()
    try:
        if int(smtp_port) == 465:
            with smtplib.SMTP_SSL(smtp_host, int(smtp_port), context=ctx, timeout=25) as s:
                s.login(addr, pw); s.noop()
        else:
            with smtplib.SMTP(smtp_host, int(smtp_port), timeout=25) as s:
                s.starttls(context=ctx); s.login(addr, pw); s.noop()
    except Exception as e:
        return False, f"SMTP login failed: {type(e).__name__}: {str(e)[:80]}"
    try:
        M = imaplib.IMAP4_SSL(imap_host, int(imap_port))
        M.login(addr, pw); M.select("INBOX", readonly=True); M.logout()
    except Exception as e:
        return False, f"IMAP login failed: {type(e).__name__}: {str(e)[:80]}"
    return True, "SMTP + IMAP OK"


def add_one(addr: str, pw: str, *, from_name: str = "", smtp_host: str = "", smtp_port: int = 0,
            imap_host: str = "", imap_port: int = 0, provider: str = "", verify: bool = True,
            dry_run: bool = False) -> tuple[bool, str]:
    addr = addr.strip().lower()
    if "@" not in addr:
        return False, f"{addr!r} is not an email address"
    if MBX.by_address(addr):
        return False, f"{addr} is already configured"
    try:
        _existing()
    except RegistryError as e:
        return False, str(e)
    if provider and provider in PRESETS:
        ph, pp, ih, ip = PRESETS[provider]
        smtp_host, smtp_port, imap_host, imap_port = smtp_host or ph, smtp_port or pp, imap_host or ih, imap_port or ip
    if not (smtp_host and smtp_port and imap_host and imap_port):
        return False, f"{addr}: no SMTP/IMAP hosts in the CSV — pass --provider google|namecheap|zoho|outlook"
    local = addr.split("@")[0]
    base = _slug(local)
    mid, n = base, 2
    used = _ids_in_use()
    while mid in used:
        mid = f"{base}{n}"; n += 1
    env_name = f"SMTP_PASSWORD_{mid.upper()}"
    if _env_has(env_name):
        return False, f"{addr}: {env_name} already exists in clawbot.env — pick another id or remove the old line"
    if verify and not dry_run:
        ok, why = test_login(addr, pw, smtp_host, int(smtp_port), imap_host, int(imap_port))
        if not ok:
            return False, f"{addr}: {why} — not added (check the password / app password / IMAP enabled)"
    block = {"id": mid, "address": addr, "from_name": from_name or MBX.OUT.get("from_name", ""),
             "password_env": env_name, "anchor_date": "",
             "smtp_host": smtp_host, "smtp_port": int(smtp_port), "imap_host": imap_host, "imap_port": int(imap_port)}
    if dry_run:
        return True, f"{addr} → id {mid}, {env_name}, {smtp_host}:{smtp_port} / {imap_host}:{imap_port} (dry run)"
    with ENV_FILE.open("a") as f:
        f.write(f"\n{env_name}={_quote(pw)}\n")
    try:
        os.chmod(ENV_FILE, 0o600)
    except Exception:
        pass
    data = _existing()
    data["mailboxes"].append(block)
    _write_registry("# Sending mailboxes added by agents/add_mailboxes.py — addresses only, no secrets.\n"
                       "# Passwords live in deploy/clawbot.env under each password_env. Merged after config.yaml's list.\n"
                       + yaml.safe_dump(data, sort_keys=False))
    return True, f"{addr} → id {mid} ({env_name}) added; ramps from day 0 at its first send"


def import_csv(path: Path, provider: str, verify: bool, dry_run: bool, keep: bool) -> int:
    rows = list(csv.reader(path.open(newline="", encoding="utf-8-sig")))
    if not rows:
        print("empty CSV"); return 1
    cols = _detect(rows[0])
    if "address" not in cols or "password" not in cols:
        # never echo ANY cell: a headerless CSV's first row IS a password line
        headerless = any("@" in c for c in rows[0])
        print(f"could not find email + password columns in the header ({len(rows[0])} columns"
              + ("; the first line looks like a mailbox row, not a header" if headerless else "") + "). "
              "The first line must be a header like: Email,Password,SMTP Host,SMTP Port,IMAP Host,IMAP Port,First Name")
        return 1
    ok_n = bad_n = 0
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        g = lambda k: (r[cols[k]].strip() if k in cols and cols[k] < len(r) else "")
        ok, msg = add_one(g("address"), g("password"), from_name=g("from_name"),
                          smtp_host=g("smtp_host"), smtp_port=int(g("smtp_port") or 0),
                          imap_host=g("imap_host"), imap_port=int(g("imap_port") or 0),
                          provider=provider, verify=verify, dry_run=dry_run)
        print(("  ✅ " if ok else "  ❌ ") + msg)
        ok_n += ok; bad_n += (not ok)
    print(f"\n{ok_n} added, {bad_n} skipped.")
    if ok_n and not bad_n and not dry_run and not keep:
        try:
            path.unlink(); print(f"(deleted {path} — it held passwords)")
        except Exception:
            print(f"(could not delete {path}; delete it yourself — it holds passwords)")
    elif bad_n and not dry_run:
        print(f"(kept {path} because {bad_n} row(s) failed — fix them and re-run; it holds passwords, delete it when done)")
    if ok_n and not dry_run:
        print("\nNext: agents/deploy/health_check.sh  (mailboxes row must be OK)  ·  python3 agents/ramp.py\n"
              "Then commit the address list (no secrets in it):\n"
              "  git add agents/mailboxes.yaml && git commit -m 'mailboxes: add' && git push")
    return 0 if not bad_n else 1


def remove(addr: str) -> int:
    addr = addr.strip().lower()
    data = _existing()
    before = len(data["mailboxes"])
    data["mailboxes"] = [m for m in data["mailboxes"] if str(m.get("address", "")).lower() != addr]
    if len(data["mailboxes"]) == before:
        print(f"{addr} is not in agents/mailboxes.yaml (config.yaml entries are edited by hand)"); return 1
    _write_registry("# Sending mailboxes added by agents/add_mailboxes.py — addresses only, no secrets.\n"
                       + yaml.safe_dump(data, sort_keys=False))
    print(f"{addr} removed (its password line in clawbot.env is left for you to delete; its threads will be refused)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv"); ap.add_argument("--add"); ap.add_argument("--password")
    ap.add_argument("--name", default=""); ap.add_argument("--provider", choices=sorted(PRESETS), default="")
    ap.add_argument("--smtp", help="host:port"); ap.add_argument("--imap", help="host:port")
    ap.add_argument("--no-verify", action="store_true", help="skip the SMTP/IMAP login test")
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--keep-csv", action="store_true")
    ap.add_argument("--list", action="store_true"); ap.add_argument("--remove")
    a = ap.parse_args()
    if a.list:
        for m in MBX.mailboxes():
            print(f"{m['id']:<12} {m['address']:<36} pw:{'set' if MBX.password(m) else 'MISSING'}  anchor:{m['anchor_date'] or 'first send'}")
        return 0
    if a.remove:
        return remove(a.remove)
    if a.csv:
        return import_csv(Path(a.csv).expanduser(), a.provider, not a.no_verify, a.dry_run, a.keep_csv)
    if a.add:
        if not a.password:
            print("--add needs --password"); return 1
        sh, sp = (a.smtp.split(":") + ["0"])[:2] if a.smtp else ("", 0)
        ih, ip = (a.imap.split(":") + ["0"])[:2] if a.imap else ("", 0)
        ok, msg = add_one(a.add, a.password, from_name=a.name, smtp_host=sh, smtp_port=int(sp or 0),
                          imap_host=ih, imap_port=int(ip or 0), provider=a.provider,
                          verify=not a.no_verify, dry_run=a.dry_run)
        print(("✅ " if ok else "❌ ") + msg)
        return 0 if ok else 1
    ap.print_help(); return 1


if __name__ == "__main__":
    sys.exit(main())
