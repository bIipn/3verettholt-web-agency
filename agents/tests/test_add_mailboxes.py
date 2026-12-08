#!/usr/bin/env python3
"""add_mailboxes.py: CSV import into a scratch env file + mailboxes.yaml, no secrets printed."""
import io, json, os, pathlib, shutil, subprocess, sys, tempfile
sd = pathlib.Path(tempfile.mkdtemp())
os.environ["CLAWBOT_STATE_DIR"] = str(sd); os.environ["CLAWBOT_ENV_FILE"] = str(sd / "clawbot.env")
os.environ["CLAWBOT_MAILBOXES"] = str(sd / "mailboxes.yaml"); os.environ.pop("RAMP_NOW", None)
root = pathlib.Path(__file__).resolve().parent.parent
csvp = sd / "boxes.csv"
csvp.write_text("Email,Password,SMTP Host,SMTP Port,IMAP Host,IMAP Port,First Name\n"
                "sam@youragency-sites.com,S3cret!pw,smtp.gmail.com,587,imap.gmail.com,993,the owner\n"
                "info@youragency-sites.com,Other'pw,smtp.gmail.com,587,imap.gmail.com,993,the owner\n"
                "info@youragency.co,Third pw,,,,,\n")
def run(*args):
    return subprocess.run([sys.executable, str(root / "add_mailboxes.py"), *args], capture_output=True, text=True, env=os.environ)
r = run("--csv", str(csvp), "--provider", "namecheap", "--no-verify", "--keep-csv")
out = r.stdout + r.stderr
env = (sd / "clawbot.env").read_text()
mby = (sd / "mailboxes.yaml").read_text()
checks = {
 "rc 0": r.returncode == 0,
 "three added": out.count("✅") == 3,
 "ids: sam, info, info2 (collision suffixed)": "id: sam" in mby and "id: info\n" in mby and "id: info2" in mby,
 "env names match ids": "SMTP_PASSWORD_SAM=" in env and "SMTP_PASSWORD_INFO=" in env and "SMTP_PASSWORD_INFO2=" in env,
 "passwords quoted safely (apostrophe)": "'Other'\"'\"'pw'" in env,
 "provider preset used when CSV hosts empty": "mail.privateemail.com" in mby,
 "CSV hosts kept when present": "smtp.gmail.com" in mby,
 "no password in stdout": "S3cret" not in out and "Third pw" not in out,
 "no secrets in mailboxes.yaml": "S3cret" not in mby and "Third pw" not in mby,
}
r2 = run("--csv", str(csvp), "--provider", "namecheap", "--no-verify", "--keep-csv")
checks["re-import skips duplicates"] = r2.stdout.count("already configured") == 3
sys.path.insert(0, str(root))
import importlib, lib.mailboxes as M
importlib.reload(M)
ids = [m["id"] for m in M.mailboxes()]
checks["registry merges config + yaml"] = ids[0] == "hey" and {"sam", "info", "info2"} <= set(ids)
checks["merged mailbox has its own hosts"] = M.smtp_settings(M.by_id("sam"))[:2] == ("smtp.gmail.com", 587)
r3 = run("--remove", "info@youragency-sites.com")
importlib.reload(M)
checks["--remove drops it"] = r3.returncode == 0 and M.by_address("info@youragency-sites.com") is None
hl = sd / "headerless.csv"; hl.write_text("zed@youragency-sites.com,Leaky!pw,smtp.gmail.com,587,imap.gmail.com,993\n")
r5 = run("--csv", str(hl), "--no-verify")
checks["headerless CSV refused without echoing the password"] = r5.returncode == 1 and "Leaky" not in (r5.stdout + r5.stderr) and "header" in r5.stdout
bad = sd / "mixed.csv"; bad.write_text("Email,Password\nok1@youragency-sites.com,pw1\nnot-an-email,pw2\n")
r6 = run("--csv", str(bad), "--provider", "namecheap", "--no-verify")
checks["CSV kept when a row failed"] = bad.exists() and "kept" in r6.stdout
r4 = run("--list")
checks["--list shows pw MISSING/set without values"] = "MISSING" in r4.stdout and "S3cret" not in r4.stdout
checks["registry written atomically: no temp file left beside mailboxes.yaml"] = not list(sd.glob(".mailboxes-*"))
# ── two hosts side by side: the live roster; and the alias / `was` mechanism for the day one moves ──
M.OUT["mailboxes"] = [{"id": "hey", "address": "hey@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD", "anchor_date": "2026-08-19",
   "smtp_host": "mail.privateemail.com", "smtp_port": 465, "imap_host": "mail.privateemail.com", "imap_port": 993},
  {"id": "owner", "address": "mailbox2@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_2", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993},
  {"id": "mailbox3", "address": "mailbox3@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_3", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993},
  {"id": "designs", "address": "mailbox4@youragency.com", "from_name": "Your Name", "password_env": "SMTP_PASSWORD_4", "anchor_date": "2026-09-18",
   "cold": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993}]   # a two-host roster; the shipped config has one mailbox
M._CACHE["key"] = None
live = M.mailboxes()
checks["live roster: hey (Namecheap) is primary, the three Workspace users beside it, on their own hosts"] = (
    live[0]["id"] == "hey" and M.smtp_settings(live[0])[:2] == ("mail.privateemail.com", 465)
    and {"owner", "mailbox3", "designs"} <= {m["id"] for m in live}
    and M.smtp_settings(M.by_id("owner"))[:2] == ("smtp.gmail.com", 587) and M.imap_settings(M.by_id("designs"))[:2] == ("imap.gmail.com", 993)
    and M.by_id("owner")["password_env"] == "SMTP_PASSWORD_2" and live[0]["aliases"] == [] and live[0]["was"] == [])
_saved = list(M.OUT.get("mailboxes") or [])
M.OUT["mailboxes"] = [{"id": "owner", "address": "mailbox2@youragency.com", "password_env": "SMTP_PASSWORD_2",
                       "smtp_host": "smtp.gmail.com", "smtp_port": 587, "imap_host": "imap.gmail.com", "imap_port": 993,
                       "aliases": ["hey@youragency.com", "Sales@youragency.com"], "was": ["hey", "sales"]}]
M._CACHE["key"] = None
ev = M.by_id("owner")
checks["aliases / was normalised (lower-cased, sorted)"] = ev["aliases"] == ["hey@youragency.com", "sales@youragency.com"] and ev["was"] == ["hey", "sales"]
checks["by_address(alias) and by_id(former id) resolve to the successor"] = (
    (M.by_address("hey@youragency.com") or {}).get("id") == "owner" and (M.by_id("sales") or {}).get("id") == "owner"
    and (M.by_address("SALES@youragency.com") or {}).get("id") == "owner")
checks["a thread started from an aliased address is the successor's — not an orphan; an unknown sender still is"] = (
    M.record_mailbox({"mailbox": "hey", "from": "hey@youragency.com", "to": "carole@example.com"})["id"] == "owner"
    and not M.record_mailbox({"mailbox": "sales"}).get("orphan")
    and M.record_mailbox({"mailbox": "gone", "from": "gone@youragency.com"}).get("orphan"))
checks["own_addresses covers the mailbox and its aliases"] = {"mailbox2@youragency.com", "hey@youragency.com", "sales@youragency.com"} <= M.own_addresses()
# a registry entry at an address config claims as an alias is no longer its own mailbox
(sd / "mailboxes.yaml").write_text((sd / "mailboxes.yaml").read_text()
    + "  - id: sales\n    address: sales@youragency.com\n    password_env: SMTP_PASSWORD_SALES\n    smtp_host: mail.privateemail.com\n    smtp_port: 465\n    imap_host: mail.privateemail.com\n    imap_port: 993\n")
M._CACHE["key"] = None
checks["a leftover registry entry at an aliased address is ignored (no second 'sales' mailbox)"] = (
    [m["id"] for m in M.mailboxes() if m["address"] == "sales@youragency.com"] == [] and M.by_id("sales")["id"] == "owner")
M.OUT["mailboxes"] = _saved; M._CACHE["key"] = None
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
if not ok:
    print(out[:1500]); print(mby[:800])
shutil.rmtree(sd, ignore_errors=True); sys.exit(0 if ok else 1)
