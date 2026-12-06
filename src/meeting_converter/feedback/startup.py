"""Capture startup outcomes before any transcription handler or provider is loaded."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Mapping, Optional, Sequence

from .feedback_runtime import ADAPTER_VERSION, describe_error
from .local_diagnostics import record_failure
from .observation_store import FeedbackRecorder
from .schema import (
    CHECK_RUN_STARTED,
    CHECK_STARTUP_OUTCOME,
    CLI_ERROR_LOCATION,
    DETAIL_SCHEMA,
    STARTUP_ACCEPTED,
    USAGE_UNKNOWN_BASIS,
    now,
)
from .session import FeedbackSession, recorder_from_env

logger = logging.getLogger(__name__)


class StartupFeedback:
    """普通启动的收据：身份先于参数解析与一切副作用建立。

    ``run-started`` 行在构造时立即落盘：进程强停之后，新进程仍能读回这次
    尝试与它的未确认区间。启动终态区分请求拒绝、初始化失败与本地 I/O 失败；
    解析未完成时只记录能确定的身份与阶段。旁路不可用时全部为空操作。
    """

    def __init__(self, recorder: Optional[FeedbackRecorder]) -> None:
        self._session = FeedbackSession(recorder)
        self._finished = False
        hex_part = uuid.uuid4().hex[:12]
        self._step_id = f"mc-startup/{hex_part}"
        if recorder is None:
            self._evidence_ref = ""
            return
        self._evidence_ref = f"mc-startup/{hex_part}"
        recorder.record(
            step_id=self._step_id,
            check_id=CHECK_RUN_STARTED,
            expected="started",
            actual="started",
            disposition="expected",
            evidence_ref=self._evidence_ref,
            terminal_check_id=CHECK_STARTUP_OUTCOME,
            details={
                "schema_version": DETAIL_SCHEMA,
                "phase": "started",
                "step_id": self._step_id,
                "projection_version": ADAPTER_VERSION,
                "recorded_at": now(),
            },
        )

    @property
    def session(self) -> FeedbackSession:
        return self._session

    @property
    def step_id(self) -> str:
        return self._step_id

    @property
    def enabled(self) -> bool:
        return self._session.recorder is not None

    def record_outcome(
        self,
        actual: str,
        *,
        stage: str,
        exit_code: int,
        errors: Sequence[BaseException] = (),
        engine_started: bool = False,
        translation_attempted: bool = False,
        translate_requested: Optional[bool] = None,
        translator_ready: Optional[bool] = None,
        translator_error_type: Optional[str] = None,
        engine_choice: Optional[str] = None,
    ) -> None:
        """记录启动终态（解析拒绝/初始化失败/本地 I/O 失败/受理）。

        确知未调用的边界写 ``invocations`` 的未发送事实；异常只保留脱敏的
        类别链与本仓相对代码位置。
        """
        if self._session.recorder is None or self._finished:
            return
        self._finished = True
        details: Dict[str, Any] = {
            "schema_version": DETAIL_SCHEMA,
            "phase": "startup",
            "step_id": self._step_id,
            "stage": stage,
            "exit_code": exit_code,
            "errors": [describe_error(error, CLI_ERROR_LOCATION) for error in errors],
            "invocations": {
                "engine_started": engine_started,
                "translation_attempted": translation_attempted,
            },
            "usage": {"known": False, "basis": USAGE_UNKNOWN_BASIS},
            "projection_version": ADAPTER_VERSION,
            "recorded_at": now(),
        }
        if translate_requested is not None:
            details["translate_requested"] = bool(translate_requested)
        if translator_ready is not None:
            details["translator_ready"] = bool(translator_ready)
        if translator_error_type:
            details["translator_error_type"] = translator_error_type
        if engine_choice:
            details["engine"] = engine_choice
        self._session.recorder.record(
            step_id=self._step_id,
            check_id=CHECK_STARTUP_OUTCOME,
            expected=STARTUP_ACCEPTED,
            actual=actual,
            evidence_ref=self._evidence_ref,
            details=details,
        )

    def finalize(self) -> None:
        """进程终局：交付模式补一次发布并写 ``.ready``；失败不影响业务。"""
        recorder = self._session.recorder
        if recorder is None:
            return
        finalize = getattr(recorder, "finalize_delivery", None)
        if finalize is None:
            return
        try:
            finalize()
        except Exception as exc:  # 交付失败不影响业务返回，但必须留下本仓诊断
            record_failure("feedback_delivery", exc)
            recorder.note_failure(f"feedback_write_failed:{type(exc).__name__}")


def begin_startup(
    environ: Optional[Mapping[str, str]] = None,
) -> StartupFeedback:
    """普通入口的启动收据；先建立身份，再谈解析与副作用。"""
    try:
        recorder = recorder_from_env(environ)
    except Exception as exc:  # 防御：投影永远不成为业务失败的原因
        record_failure("feedback_initialization", exc, notice=(logger, f"反馈启动旁路不可用: {type(exc).__name__}"))
        recorder = None
    return StartupFeedback(recorder)
