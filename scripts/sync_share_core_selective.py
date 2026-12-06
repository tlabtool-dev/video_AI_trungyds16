#!/usr/bin/env python3
"""Legacy CLI shim -> delegates to factory.share_core_sync (Git SSoT)."""
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from factory.share_core_sync import main

if __name__ == "__main__":
    raise SystemExit(main())
