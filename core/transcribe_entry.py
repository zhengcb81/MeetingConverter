"""Compose the installed transcribe command inside the native startup lifecycle."""

from __future__ import annotations

import sys
from contextlib import suppress
from typing import Callable

from core.feedback import STARTUP_INITIALIZATION_FAILED, StartupFeedback, begin_startup
from core.local_diagnostics import cli_diagnostics, record_event, record_failure


def _installed_command(startup: StartupFeedback) -> int:
    try:
        from transcribe import run_transcription
    except Exception as error:
        record_failure("initialize", error, step_id=startup.step_id)
        startup.record_outcome(
            STARTUP_INITIALIZATION_FAILED, stage="initialize", exit_code=1, errors=(error,),
        )
        if sys.stderr is not None:
            with suppress(OSError, ValueError):
                print(f"MeetingConverter command failed ({type(error).__name__})", file=sys.stderr)
        return 1
    return run_transcription(startup)


def run_transcribe(command: Callable[[StartupFeedback], int] = _installed_command) -> int:
    """Retain one startup receipt and preserve the command's exit and wire output."""
    with cli_diagnostics("transcribe"):
        startup = begin_startup()
        record_event("command", "started", step_id=startup.step_id)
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
        finally:
            startup.finalize()
