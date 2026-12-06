#!/usr/bin/env python3
"""Legacy CLI shim -> delegates to factory.share_core_sync (Git SSoT)."""
import os
import sys
from pathlib import Path

for _cand in (
    Path(os.environ["TLABTOOL_REPO_ROOT"]) if os.environ.get("TLABTOOL_REPO_ROOT") else None,
    Path(__file__).resolve().parent.parent,
    Path.cwd(),
):
    if _cand and (_cand / "factory").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from factory.share_core_sync import main

if __name__ == "__main__":
    raise SystemExit(main())
