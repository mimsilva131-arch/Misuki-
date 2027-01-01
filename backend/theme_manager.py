"""Compatibility wrapper for the canonical shared website theme manager.

The Flask site is started as `python backend/app.py`, which makes the
`backend/` directory first on Python's import path. Keeping a second,
file-only implementation here caused the website to read a stale local theme
instead of the PostgreSQL-backed state used by the Discord bot.

This module deliberately loads the canonical root-level theme_manager.py so
both sides always use the same database/local-fallback logic.
"""

from __future__ import annotations

import importlib.util
import os
import sys

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANONICAL_PATH = os.path.join(_ROOT_DIR, "theme_manager.py")

if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

_spec = importlib.util.spec_from_file_location(
    "_misuki_canonical_theme_manager",
    _CANONICAL_PATH,
)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Could not load canonical theme manager: {_CANONICAL_PATH}")

_canonical = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_canonical)

get_theme = _canonical.get_theme
set_theme = _canonical.set_theme
