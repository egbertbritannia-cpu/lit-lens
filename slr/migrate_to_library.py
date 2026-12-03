#!/usr/bin/env python
"""Compatibility wrapper delegating to `scripts/migrate_to_library.py`."""
from __future__ import annotations

import sys
from pathlib import Path

_SLR_ROOT = Path(__file__).resolve().parent
if str(_SLR_ROOT) not in sys.path:
    sys.path.insert(0, str(_SLR_ROOT))

from scripts.migrate_to_library import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
