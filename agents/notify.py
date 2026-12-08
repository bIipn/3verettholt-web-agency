#!/usr/bin/env python3
"""Push an agency update to the owner. Telegram (reuses the brief's creds) and/or
Slack webhook. Silent no-op if a channel isn't configured — never crashes a run.

  echo "text" | python3 agents/notify.py --title "web-design-agency"
  python3 agents/notify.py --title "Agency" --text "1 reply waiting"
"""
from __future__ import annotations
import argparse
import os
import sys

import requests

import yaml
from pathlib import Path

CFG = yaml.safe_load((Path(__file__).resolve().parent / "config.yaml").read_text())
CHANNEL = CFG.get("notify") or (CFG.get("fleet", {}) or {}).get("notify", "telegram")


def _scrub(text: str) -> str:
    """The bot token is IN the request URL, and requests puts the URL into its
    exception text — so a failed send printed the token straight into the gate
    log, which gets pasted around. Never let it out."""
    out = str(text)
    for v in (os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", "")):
        v = (v or "").strip()
        if len(v) > 6:
            out = out.replace(v, "[redacted]")
    return out


def telegram(msg: str):
    bot = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot or not chat:
        return False
    for i in range(0, len(msg), 3500):
        try:
            r = requests.post(f"https://api.telegram.org/bot{bot}/sendMessage",
                              json={"chat_id": chat, "text": msg[i:i + 3500],
                                    "disable_web_page_preview": True},
                              timeout=30)
        except Exception as e:  # network/DNS/timeout — a mute bot must be loud
            print(_scrub(f"[notify] FAILED: telegram request error: {type(e).__name__}: {e}"))
            return False
        if r.status_code != 200:
            print(_scrub(f"[notify] FAILED: telegram HTTP {r.status_code}: {r.text[:300]}"))
            return False
        try:
            ok = bool(r.json().get("ok"))
        except ValueError:
            print(_scrub(f"[notify] FAILED: telegram sent non-JSON: {r.text[:300]}"))
            return False
        if not ok:
            print(_scrub(f"[notify] FAILED: telegram API ok=false: {r.text[:300]}"))
            return False
    return True


def slack(msg: str):
    hook = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not hook:
        return False
    try:
        r = requests.post(hook, json={"text": msg}, timeout=30)
    except Exception as e:
        print(f"[notify] FAILED: slack request error: {type(e).__name__}: {e}")
        return False
    if r.status_code != 200 or r.text.strip() != "ok":
        print(f"[notify] FAILED: slack HTTP {r.status_code}: {r.text[:300]}")
        return False
    return True


def send(title: str, text: str) -> bool:
    body = f"🤖 {title}\n{text}".strip()
    if not text or not text.strip():
        return True  # nothing to say = stay quiet (bots shouldn't spam)
    sent = False
    if CHANNEL in ("telegram", "both"):
        sent = telegram(body) or sent
    if CHANNEL in ("slack", "both"):
        sent = slack(body) or sent
    if not sent:
        print(f"[notify] FAILED: no channel delivered this message (channel={CHANNEL}); "
              f"unsent text follows:\n{body}")
    return sent


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--text", default=None)
    args = ap.parse_args()
    text = args.text if args.text is not None else sys.stdin.read()
    send(args.title, text)
