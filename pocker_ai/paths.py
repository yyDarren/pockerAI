"""Resource and data locations for source and portable Windows builds."""
from __future__ import annotations

import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
SOURCE_ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = Path(sys.executable).resolve().parent if FROZEN else SOURCE_ROOT
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", DATA_ROOT / "_internal")) if FROZEN else SOURCE_ROOT


def resolve_model_path(value):
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return (BUNDLE_ROOT if FROZEN else SOURCE_ROOT) / path


def portable_model_path(value):
    path = Path(value)
    root = BUNDLE_ROOT if FROZEN else SOURCE_ROOT
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)
