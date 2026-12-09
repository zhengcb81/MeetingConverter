"""Establish the original execution journal before loading the command."""

from __future__ import annotations

from ..feedback.local_diagnostics import (
    bootstrap_runtime,
    record_failure,
    report_bootstrap_failure,
)
from .transcribe_entry import execute_transcribe, fail_initialization, transcribe_startup


def main() -> int:
    try:
        bootstrap_runtime()
    except Exception as error:
        record_failure("initialize", error)
        return report_bootstrap_failure(error)
    with transcribe_startup() as startup:
        try:
            from .transcribe_command import run_transcription
        except Exception as error:
            record_failure("initialize", error, step_id=startup.step_id)
            return fail_initialization(startup, error)
        return execute_transcribe(startup, run_transcription)


if __name__ == "__main__":
    raise SystemExit(main())
