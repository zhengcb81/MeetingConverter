"""Resolve the data directory for source and installed entry points."""

from pathlib import Path


def runtime_root() -> Path:
    """A source checkout keeps colocated data; installed commands use their cwd."""
    repository = Path(__file__).resolve().parents[3]
    if (repository / "src" / "meeting_converter" / "core" / "paths.py").is_file():
        return repository
    return Path.cwd()
