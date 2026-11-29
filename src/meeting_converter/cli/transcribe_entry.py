"""Own transcribe startup, progress and finalization around the caller's command."""

from __future__ import annotations

import sys
from contextlib import contextmanager, suppress
from typing import Callable, Iterator

from ..feedback.local_diagnostics import cli_diagnostics, record_event, record_failure
from ..feedback.schema import STARTUP_INITIALIZATION_FAILED
from ..feedback.startup import (
    StartupFeedback,
    begin_startup,
)


@contextmanager
def transcribe_startup() -> Iterator[StartupFeedback]:
    """Keep one original startup open while the caller loads and runs its handler."""
    with cli_diagnostics("transcribe"):
        startup = begin_startup()
        record_event("command", "started", step_id=startup.step_id)
        try:
            yield startup
        finally:
            startup.finalize()


def fail_initialization(startup: StartupFeedback, error: Exception) -> int:
    startup.record_outcome(
        STARTUP_INITIALIZATION_FAILED, stage="initialize", exit_code=1, errors=(error,),
    )
    if sys.stderr is not None:
        with suppress(OSError, ValueError):
            print(f"MeetingConverter command failed ({type(error).__name__})", file=sys.stderr)
    return 1


def execute_transcribe(startup: StartupFeedback, command: Callable[[StartupFeedback], int]) -> int:
    """Retain command outcome while preserving its exit and wire output."""
    try:
        result = command(startup)
    except SystemExit as exc:
        record_event(
            "command", "exited", step_id=startup.step_id,
            exit_code=exc.code if type(exc.code) is int else None,
        )
        raise
    except Exception as exc:
        record_failure("command", exc)
        raise
    else:
        record_event("command", "exited", step_id=startup.step_id, exit_code=result)
        return result
