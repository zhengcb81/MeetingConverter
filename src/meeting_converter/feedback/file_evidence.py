"""Inspect existing output evidence without writing or interpreting publication state."""

from __future__ import annotations

import hashlib
import stat
from pathlib import Path
from typing import Optional, Tuple


def has_regular_file(path: Path) -> Optional[bool]:
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None

def file_fingerprint(path: Path) -> Tuple[Optional[str], Optional[int]]:
    try:
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size
    except OSError:
        return None, None
