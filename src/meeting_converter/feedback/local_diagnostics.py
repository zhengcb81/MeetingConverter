"""Local diagnostics for the original MeetingConverter invocation."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import logging.handlers
import os
import sys
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache, wraps
from pathlib import Path
from typing import NoReturn

from ..feedback.diagnostic_storage import append_jsonl, is_transient_rollover_error
from ..feedback.feedback_runtime import (
    ADAPTER_VERSION,
    FEEDBACK_DIR_ENV,
    FEEDBACK_OUT_ENV,
    FEEDBACK_STATE_ROOT_ENV,
    bind_run_identity,
    current_run_identity,
    diagnostic_trace,
    redact_diagnostic,
    reset_run_identity,
    resolve_run_identity,
    resolve_state_root,
    validate_feedback_environment,
)

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_IMPLEMENTATION_FILES = (
    'audio/audio_utils.py',
    'cli/compare_engines.py',
    'cli/company_manager.py',
    'cli/feedback_owner.py',
    'cli/transcribe_cli.py',
    'cli/transcribe_command.py',
    'cli/transcribe_entry.py',
    'core/atomic_io.py',
    'core/config.py',
    'core/error_attribution.py',
    'engines/factory.py',
    'engines/fallback.py',
    'engines/mimo.py',
    'engines/provider_exchange.py',
    'engines/whisper.py',
    'feedback/action_ports.py',
    'feedback/action_store.py',
    'feedback/delivery.py',
    'feedback/diagnostic_storage.py',
    'feedback/feedback_runtime.py',
    'feedback/local_diagnostics.py',
    'feedback/file_evidence.py',
    'feedback/observation_projection.py',
    'feedback/observation_store.py',
    'feedback/operation.py',
    'feedback/owner.py',
    'feedback/publication_state.py',
    'feedback/schema.py',
    'feedback/session.py',
    'feedback/startup.py',
    'pipeline/batch.py',
    'pipeline/output.py',
    'pipeline/pipeline.py',
    'translation/translator.py',
)
_ROTATE_BYTES = 1024 * 1024
#: 标准 logging 的根包：所有生产模块的 logger 都挂在它下面。
PACKAGE_LOGGER = "meeting_converter"
_LOG_FILE_NAME = "meeting-converter.log"

_stderr_warned: set[str] = set()


def _stderr_notice(error_type: str) -> None:
    """One controlled warning per failure kind: a broken log never floods stderr."""
    if sys.stderr is None or error_type in _stderr_warned:
        return
    _stderr_warned.add(error_type)
    with suppress(OSError, ValueError):
        print(f"meeting-converter diagnostic_log_unavailable error_type={error_type}", file=sys.stderr)


class DiagnosticArgumentParser(argparse.ArgumentParser):
    """Preserve argparse's usage output and exit status with safe input excerpts."""

    def error(self, message: str) -> NoReturn:
        super().error(redact_diagnostic(message))


class DiagnosticFormatter(logging.Formatter):
    """Keep user-facing progress useful without echoing transport credentials."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_diagnostic(super().format(record))


@lru_cache(maxsize=1)
def _implementation_sha256() -> str | None:
    try:
        sources = {name: hashlib.sha256((_PACKAGE_ROOT / name).read_bytes()).hexdigest() for name in _IMPLEMENTATION_FILES}
    except OSError:
        return None
    content = json.dumps(sources, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(content).hexdigest()


def _paths(name: str) -> tuple[Path, ...]:
    env = os.environ
    state = resolve_state_root(env)
    explicit = []
    for key in (FEEDBACK_OUT_ENV, FEEDBACK_DIR_ENV):
        configured = env.get(key, "").strip()
        if configured and not any(character < " " for character in configured):
            path = Path(configured)
            explicit.append(path.parent if key == FEEDBACK_OUT_ENV else path)
    roots = [state, *explicit] if env.get(FEEDBACK_STATE_ROOT_ENV, "").strip() else explicit or [state]
    return tuple(dict.fromkeys(root / "logs" / f"{name}.jsonl" for root in roots))


class _Journal:
    """One owned JSONL stream. The handle is reused so a broken log warns once."""

    def __init__(self, name: str):
        self._name = name
        self._failure_reported = False

    def write(self, fields: dict) -> None:
        run, attempt = current_run_identity()
        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "run_id": run,
            "attempt_id": attempt,
            "implementation": ADAPTER_VERSION,
            "projection_version": ADAPTER_VERSION,
            "implementation_sha256": _implementation_sha256(),
            **fields,
        }
        try:
            line = (json.dumps(row, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
        except (TypeError, ValueError, RecursionError) as error:
            self._report_unavailable(type(error).__name__)
            return
        failure = "OSError"
        for destination in _paths(self._name):
            try:
                append_jsonl(destination, line, rotate_bytes=_ROTATE_BYTES)
            except (OSError, ValueError) as error:
                failure = type(error).__name__
            else:
                return
        self._report_unavailable(failure)

    def _report_unavailable(self, error_type: str) -> None:
        if not self._failure_reported:
            self._failure_reported = True
            _stderr_notice(error_type)


_JOURNALS: dict[str, _Journal] = {}


def _journal(name: str) -> _Journal:
    """Reuse one journal per stream: a library call must not reopen it per event."""
    journal = _JOURNALS.get(name)
    if journal is None:
        journal = _Journal(name)
        _JOURNALS[name] = journal
    return journal


@dataclass(frozen=True)
class _Scope:
    journal: _Journal
    step_id: str | None = None
    input_id: str | None = None


_STEP: ContextVar[_Scope | None] = ContextVar("meeting_step", default=None)


class _RotatingDiagnosticHandler(logging.handlers.RotatingFileHandler):
    """A rotating file handler that survives a reader holding the old generation."""

    def doRollover(self) -> None:
        try:
            super().doRollover()
        except OSError as error:
            if not is_transient_rollover_error(error):
                raise
            # A reader still holds the current generation: keep writing to it
            # and try the rotation again on the next record.
            if self.stream is None and not self.delay:
                self.stream = self._open()

    def handleError(self, record: logging.LogRecord) -> None:
        _stderr_notice("log_write_failed")


def _file_handler() -> logging.Handler | None:
    try:
        destination = resolve_state_root(os.environ) / "logs" / _LOG_FILE_NAME
        destination.parent.mkdir(parents=True, exist_ok=True)
        handler = _RotatingDiagnosticHandler(
            destination, maxBytes=_ROTATE_BYTES, backupCount=2, encoding="utf-8"
        )
    except (OSError, ValueError):
        # 辅助通道缺席时静默降级：stderr 的受控告警由 journal 独占，
        # journal 仍会把每条诊断写进自己的目的地。
        return None
    handler.setFormatter(DiagnosticFormatter("%(asctime)s %(levelname)s %(message)s"))
    return handler


def _active_package_logger() -> str:
    """Resolve the active package root logger name (e.g. 'src.meeting_converter' for transcribe.py)."""
    parts = __name__.split(".")
    if len(parts) >= 3 and parts[-2] == "feedback":
        return ".".join(parts[:-2])
    return PACKAGE_LOGGER


def configure_package_logging(*, verbose: bool = False) -> logging.Logger:
    """Attach the standard logging to the package root and its rotating file.

    Progress still reaches stderr; the same records also land in one rotating
    file next to the diagnostic journal. When invoked from a source-checkout
    wrapper (``src.meeting_converter.*``), both sibling roots share one
    rotating file handler without disabling propagation to stderr.
    """
    level = logging.DEBUG if verbose else logging.INFO
    names = tuple(dict.fromkeys((PACKAGE_LOGGER, _active_package_logger())))
    loggers = [logging.getLogger(name) for name in names]
    for target in loggers:
        target.setLevel(level)
    existing = next(
        (
            handler
            for target in loggers
            for handler in target.handlers
            if isinstance(handler, _RotatingDiagnosticHandler)
        ),
        None,
    )
    handler = existing if existing is not None else _file_handler()
    if handler is not None:
        for target in loggers:
            if not any(isinstance(item, _RotatingDiagnosticHandler) for item in target.handlers):
                target.addHandler(handler)
    return loggers[-1]


def bootstrap_runtime(*, verbose: bool = False) -> logging.Logger:
    """Prepare the package runtime before an entry point does any work.

    Every production entry point calls this: the standard logging then has one
    root package logger and one rotating file next to the diagnostic journal.
    An illegal diagnostic destination stops the command right here: a command
    that promised to keep diagnostics must not run without them.
    """
    logger = configure_package_logging(verbose=verbose)
    validate_feedback_environment(os.environ)
    return logger


def report_bootstrap_failure(error: BaseException) -> int:
    """Fail closed when the diagnostic runtime cannot start.

    The message names the failure category only: the offending value stays out
    of the stream the caller reads. The rotating log keeps the same fact.
    """
    logging.getLogger(PACKAGE_LOGGER).warning(
        "meeting-converter diagnostic_runtime_unavailable error_type=%s",
        type(error).__name__,
    )
    if sys.stderr is not None:
        with suppress(OSError, ValueError):
            message = f"MeetingConverter 诊断环境不可用 ({type(error).__name__})"
            print(redact_diagnostic(message), file=sys.stderr)
    return 1


@contextmanager
def cli_diagnostics(name: str):
    """Bind this invocation without attaching a handler to process-global logging."""
    step_token = _STEP.set(_Scope(_journal(name)))
    identity = resolve_run_identity(os.environ)
    identity_token = bind_run_identity(identity, "invocation")
    try:
        yield identity
    finally:
        reset_run_identity(identity_token)
        _STEP.reset(step_token)


@contextmanager
def operation_scope(step_id: str, input_id: str):
    scope = _STEP.get() or _Scope(_journal("library"))
    token = _STEP.set(replace(scope, step_id=step_id, input_id=input_id))
    try:
        yield
    finally:
        _STEP.reset(token)


def record_event(stage: str, phase: str, **facts) -> None:
    """Write caller-owned status and input references without raw content."""
    scope = _STEP.get() or _Scope(_journal("library"))
    identity = {} if scope.step_id is None else {"step_id": scope.step_id, "input_id": scope.input_id}
    scope.journal.write({**identity, **facts, "stage": stage, "phase": phase})


def record_failure(
    stage: str,
    error: BaseException,
    *,
    notice: tuple[logging.Logger, str] | None = None,
    notice_context: dict | None = None,
    **facts,
) -> None:
    """Record the cause and owner stack without provider bodies or credentials."""
    trace = diagnostic_trace(error, stage)
    record_event(stage, "error", **facts, **trace)
    if notice is not None:
        logger, message = notice
        logger.warning("%s", redact_diagnostic(message), extra=notice_context)


def diagnosed_command(name: str):
    """Record the existing entry point while preserving its result/exit semantics."""
    def decorate(function):
        @wraps(function)
        def run(*args, **kwargs):
            with cli_diagnostics(name):
                record_event("command", "started")
                try:
                    result = function(*args, **kwargs)
                except SystemExit as exc:
                    if exc.code:
                        record_failure("command", exc)
                    record_event("command", "exited", exit_code=exc.code if type(exc.code) is int else None)
                    raise
                except Exception as exc:
                    record_failure("command", exc)
                    raise
                else:
                    record_event("command", "exited", exit_code=result if type(result) is int else 0)
                    return result
        return run
    return decorate
