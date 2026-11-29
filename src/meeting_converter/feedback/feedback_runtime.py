"""Resolve the existing owner identity and project only safe execution diagnostics."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from bisect import bisect_left
from pathlib import Path
from typing import Any, Mapping

from ..core.error_attribution import cause_types
from ..core.exceptions import AudioProcessError
from ..core.paths import runtime_root

ADAPTER_VERSION = "meeting-converter-feedback/1.1.0"
FEEDBACK_OUT_ENV = "RESEARCH_FEEDBACK_OUT"
FEEDBACK_DIR_ENV = "RESEARCH_FEEDBACK_DIR"
FEEDBACK_STATE_ROOT_ENV = "RESEARCH_FEEDBACK_STATE_ROOT"
FEEDBACK_RUN_ID_ENV = "RESEARCH_FEEDBACK_RUN_ID"
FEEDBACK_ATTEMPT_ID_ENV = "RESEARCH_FEEDBACK_ATTEMPT_ID"

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_PROCESS_RUN_ID = "run-" + uuid.uuid4().hex[:12]
_AUTH_HEADER = re.compile(
    r"(?i)(\b(?:proxy-)?authorization[ \t]*:[\r\n \t]*(?:bearer|basic)[\r\n \t]+)\S+"
    r"(?:[ \t]*(?:\r\n|[\r\n])[ \t]+[^\r\n]*)*"
)
_ESCAPED_LAYOUT = re.compile(r"\\([rnt])")
_LAYOUT = {"r": "\r", "n": "\n", "t": "\t"}
_CREDENTIAL = re.compile(
    r"(?i)(?<=://)[^/@\s]+:[^/@\s]+(?=@)"
    r"|(?<![A-Za-z0-9])(?:sk-|tvly-|ghp_|AIza)[A-Za-z0-9_-]{12,}"
)


def _redact_authorization(text: str) -> str:
    # Legacy stderr may quote an argv value, turning its whitespace into
    # escapes. Match on a layout view, then change only the original secret.
    parts = []
    offsets = []
    cursor = 0
    for token in _ESCAPED_LAYOUT.finditer(text):
        parts.extend((text[cursor:token.start()], _LAYOUT[token[1]]))
        offsets.append(token.start() - len(offsets))
        cursor = token.end()
    if not offsets:
        return _AUTH_HEADER.sub(r"\1[redacted]", text)
    layout = "".join((*parts, text[cursor:]))
    result = []
    cursor = 0
    for match in _AUTH_HEADER.finditer(layout):
        start, end = match.end(1), match.end()
        start += bisect_left(offsets, start)
        end += bisect_left(offsets, end)
        result.extend((text[cursor:start], "[redacted]"))
        cursor = end
    result.append(text[cursor:])
    return "".join(result)


def redact_diagnostic(text: str) -> str:
    return _CREDENTIAL.sub("[redacted]", _redact_authorization(text))


def safe_identity(identity: str) -> str:
    """Preserve ordinary coordinates and map credential-bearing ones deterministically."""
    if redact_diagnostic(identity) == identity:
        return identity
    return "redacted-" + hashlib.sha256(identity.encode("utf-8", errors="surrogatepass")).hexdigest()


def default_state_root() -> Path:
    return runtime_root() / "output" / ".feedback"


def resolve_state_root(environ: Mapping[str, str]) -> Path:
    value = environ.get(FEEDBACK_STATE_ROOT_ENV)
    return Path(value.strip()) if isinstance(value, str) and value.strip() else default_state_root()


def resolve_run_identity(environ: Mapping[str, str]) -> tuple[str, str]:
    run_id = environ.get(FEEDBACK_RUN_ID_ENV)
    attempt_id = environ.get(FEEDBACK_ATTEMPT_ID_ENV)
    return (
        safe_identity(run_id) if isinstance(run_id, str) and run_id else _PROCESS_RUN_ID,
        safe_identity(attempt_id) if isinstance(attempt_id, str) and attempt_id else "attempt-1",
    )


def feedback_io_path(path: Path) -> Path:
    """Honor Windows long paths without changing a logical source coordinate."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(absolute)
    return Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)




def describe_error(error: BaseException, location: str) -> dict[str, Any]:
    """一条脱敏异常记录：类别、脱敏因果链与本仓相对代码位置。"""
    facts = {
        "error_type": type(error).__name__,
        "cause_types": cause_types(error),
        "location": location,
    }
    if isinstance(error, AudioProcessError):
        facts.update(process=error.process, process_step=error.stage, process_exit=error.returncode)
    return facts


def diagnostic_trace(error: BaseException, location: str) -> dict[str, Any]:
    """Retain the owner traceback frames and exception classes without error bodies."""
    frames = []
    cursor = error.__traceback__
    while cursor is not None:
        source = Path(cursor.tb_frame.f_code.co_filename)
        try:
            owner_file = source.relative_to(_PACKAGE_ROOT)
        except ValueError:
            pass
        else:
            frames.append(f"{owner_file.as_posix()}:{cursor.tb_lineno}")
        cursor = cursor.tb_next
    facts = describe_error(error, frames[-1] if frames else location)
    return {**facts, "frames": frames}
