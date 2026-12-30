"""Entry point for Daily Radar morning briefing."""

from __future__ import annotations

import os
import pathlib
import sys

from fetchers import collect_all
from notifier import notify
from renderer import render
from summarizer import summarize
from transcriber import enrich_transcripts


def _load_dotenv() -> None:
    env_path = pathlib.Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def main() -> int:
    _load_dotenv()
    print("[1/5] Collecting maritime news, hot lists, verticals, and bloggers...")
    raw = collect_all()
    for line in raw.get("source_status", []):
        print("  ", line)

    print("[2/5] Extracting video transcripts (YouTube native / Bilibili Route A -> Route B -> meta)...")
    t_logs = enrich_transcripts(raw.get("bloggers", []))
    for line in t_logs:
        print("  ", line)

    print("[3/5] Summarizing and filtering with DeepSeek API...")
    briefing = summarize(raw)

    print("[4/5] Rendering editorial web report to docs/...")
    paths = render(briefing)
    for k, v in paths.items():
        print(f"   {k}: {v}")

    print("[5/5] Sending WeChat notification (if configured)...")
    notify(briefing)

    print("DONE.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
