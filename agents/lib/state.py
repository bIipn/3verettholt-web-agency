"""Durable state — the spine of the loop (loop-engineering: state outside the
conversation). Everything the fleet learns lands in files, not memory.

Paths honor the same env vars the production box uses so dev and prod agree:
  CLAWBOT_STATE_DIR  -> where repo_state.json / run history live   (default: agents/state)
  AGENTS_DIR         -> where findings.json + decision_log.jsonl live for the
                        morning brief (default: CLAWBOT_STATE_DIR; prod: /home/owner/agents)
"""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
STATE_DIR = Path(os.getenv("CLAWBOT_STATE_DIR", HERE / "state")).expanduser()
AGENTS_DIR = Path(os.getenv("AGENTS_DIR", STATE_DIR)).expanduser()

REPO_STATE = STATE_DIR / "repo_state.json"
FINDINGS = AGENTS_DIR / "findings.json"
DECISIONS = AGENTS_DIR / "decision_log.jsonl"
RUN_LOG = STATE_DIR / "run_history.jsonl"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    AGENTS_DIR.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def append_jsonl(path: Path, obj) -> None:
    """Append one JSON record, newline-terminated.

    If a previous write was cut off mid-line (killed process, full disk), the
    file does not end in a newline and this record would be glued onto the
    broken one — every reader skips unparseable lines, so ONE torn write would
    silently swallow TWO records, and these files hold payments. Repair the
    ending first, and flush before returning so a crash can only ever lose the
    record being written, never the one before it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as f:
        try:
            if f.tell():
                f.seek(max(0, f.tell() - 1))
                if f.read(1) != "\n":
                    f.write("\n")
        except Exception:
            pass
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass


def log_run(summary: dict) -> None:
    summary = {"ts": now_iso(), **summary}
    append_jsonl(RUN_LOG, summary)
