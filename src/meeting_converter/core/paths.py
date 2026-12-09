"""Resolve the data directory for source and installed entry points."""

import os
from pathlib import Path


def runtime_root() -> Path:
    """A source checkout keeps colocated data; installed commands use their cwd."""
    repository = Path(__file__).resolve().parents[3]
    if (repository / "src" / "meeting_converter" / "core" / "paths.py").is_file():
        return repository
    return Path.cwd()


def windows_long_path(path) -> Path:
    """Return a path the Windows API accepts beyond the historic length cap.

    Everything past ``C:`` becomes a ``\\\\?\\`` path, and a UNC share becomes
    ``\\\\?\\UNC\\``. Other platforms get the path back unchanged.
    """
    if os.name != "nt":
        return Path(path)
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\", "\\\\?\\UNC\\")):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)
