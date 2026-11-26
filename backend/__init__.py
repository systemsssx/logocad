"""LogoCAD backend package."""

from __future__ import annotations

import sys
from pathlib import Path


def get_bundle_dir() -> Path:
    """Resolve root directory containing bundled assets in both source and frozen modes."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent
