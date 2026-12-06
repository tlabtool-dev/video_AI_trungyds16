#!/usr/bin/env python3
"""Legacy module shim -> re-exports factory.aligner (Git SSoT)."""
import os
import sys
from pathlib import Path

for _cand in (
    Path(os.environ["TLABTOOL_REPO_ROOT"]) if os.environ.get("TLABTOOL_REPO_ROOT") else None,
    Path(__file__).resolve().parent.parent,
):
    if _cand and (_cand / "factory").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from factory.aligner import (  # noqa: F401
    detect_pauses_ffmpeg,
    extract_word_timestamps,
    find_keyword_timestamp,
    get_whisper_model,
    write_srt,
)
