#!/usr/bin/env python3
"""Legacy CLI shim -> delegates to factory.remaster_s1 (Git SSoT)."""
import os
import runpy
import sys
from pathlib import Path

for _cand in (
    Path(os.environ["TLABTOOL_REPO_ROOT"]) if os.environ.get("TLABTOOL_REPO_ROOT") else None,
    Path(__file__).resolve().parent.parent,
):
    if _cand and (_cand / "factory").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

if __name__ == "__main__":
    runpy.run_module("factory.remaster_s1", run_name="__main__")
