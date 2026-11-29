"""Capture and publish the original outcomes of one transcription operation."""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from ..core.error_attribution import cause_types
from . import schema
from .feedback_runtime import ADAPTER_VERSION, describe_error
from .file_evidence import file_fingerprint, has_regular_file
from .local_diagnostics import record_failure
from .observation_projection import fallback_row, writer_rows
from .observation_store import FeedbackRecorder
from .publication_state import PublicationState
from .schema import evidence_ref_for, now
from .session import FeedbackSession, recorder_from_env

if TYPE_CHECKING:
    from ..core.atomic_io import WrittenOutput

logger = logging.getLogger(__name__)


def input_identity(path: Any) -> str:
    """一个输入文件的稳定、不透明身份。

    身份由解析后的路径散列而来：同一文件在重投时沿用原身份，而同一批里
    两个同名但来源不同的音频仍然可区分。路径本身不离开本仓。
    """
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = str(path)
    return hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:12]


class OperationFeedback:
    """一次转录操作在旁路上的投影。

    没有启用旁路时，所有方法都是空操作：业务代码不需要为它写分支。

    观察行先在内存里缓冲，只有 :meth:`flush` 才真正写盘。调用方必须在
    没有任何计时器打开时调用它，否则旁路自身的写入耗时会混进发布出去的
    耗时字段，改变三个产物文件的字节。
    """

    def __init__(
        self,
        recorder: Optional[FeedbackRecorder],
        *,
        input_id: str,
        requested_mode: str,
        force: bool,
        translator_ready: bool = True,
        translator_error_type: Optional[str] = None,
    ) -> None:
        self._recorder = recorder
        self.input_id = input_id
        self.step_id = f"meeting-operation/{input_id}/{uuid.uuid4().hex}"
        self.requested_mode = requested_mode
        self.force = bool(force)
        # 翻译意图由调用边界显式传入：不从翻译器对象缺席推导用户主动关闭。
        self._translator_unavailable = (
            requested_mode == schema.MODE_TRANSLATED and not translator_ready
        )
        self._translator_error_type = translator_error_type
        self._writers: Dict[str, Dict[str, Any]] = {}
        self._writer_paths: Dict[str, Path] = {}
        self._errors: List[Dict[str, Any]] = []
        self._engine_started = False
        self._stage = schema.STAGE_TRANSCRIPTION
        self._aborted = False
        self._unknown = False
        self._reused: Optional[Dict[str, Any]] = None
        self._finished = False
        self._pending: List[Dict[str, Any]] = []
        self._started_details: Optional[Dict[str, Any]] = None
        # 引擎回退事实（来自 FallbackEngine 的事件流）。
        self._fallback_engaged = False
        self._fallback_engine: Optional[str] = None
        self._primary_error: Optional[Dict[str, Any]] = None
        self._fallback_unavailable = False
        self._fallback_unavailable_error: Optional[Dict[str, Any]] = None

    # ── 事实 ──────────────────────────────────────────────────────

    def set_stage(self, stage: str) -> None:
        """记录当前处于哪个阶段（用于区分终态的失败原因）。"""
        self._stage = stage

    def note_engine_started(self) -> None:
        """引擎即将被调用。"""
        self._engine_started = True
        self._emit_transcription_started(schema.ENGINE_STARTED)

    def note_engine_not_started(self) -> None:
        """本轮没有调用引擎（命中已有原件的跳过规则）。"""
        self._engine_started = False
        self._emit_transcription_started(schema.ENGINE_NOT_STARTED)

    def note_engine_events(self, events: List[Mapping[str, Any]]) -> None:
        """接收引擎包装层（如 FallbackEngine）的降级事件。

        只接受结构化事实：主失败是否发生、备用引擎是否真的顶上、备用的
        类别名。异常正文留在本仓日志里，不进入投影。
        """
        for event in events or []:
            if not isinstance(event, Mapping):
                continue
            kind = event.get("event")
            if kind == "primary_failed":
                self._primary_error = {
                    "error_type": event.get("error_type"),
                    "cause_types": [
                        str(name) for name in (event.get("cause_types") or [])
                    ],
                }
            elif kind == "fallback_engaged":
                self._fallback_engaged = True
                engine = event.get("engine")
                self._fallback_engine = str(engine) if engine else None
            elif kind == "fallback_unavailable":
                self._fallback_unavailable = True
                self._fallback_unavailable_error = {
                    "error_type": event.get("error_type"),
                    "cause_types": [
                        str(name) for name in (event.get("cause_types") or [])
                    ],
                }

    def note_writer_not_run(self, role: str) -> None:
        """角色被请求了，但上游阶段（翻译器未能创建）根本没运行。"""
        self._note_writer(role, schema.WRITER_NOT_RUN)

    @property
    def enabled(self) -> bool:
        return self._recorder is not None

    def note_writer_committed(self, role: str, witness: Optional[WrittenOutput]) -> None:
        if self._recorder is None:
            return
        self._note_writer(role, schema.WRITER_COMMITTED)
        if witness is not None:
            self._writers[role].update(
                sha256=witness.sha256, bytes=witness.size, fingerprint_source="committed_writer",
            )

    def note_writer_failed(self, role: str, path: Path, error: BaseException) -> None:
        self._note_writer(role, schema.WRITER_FAILED, path)
        self._note_error(role, error)

    def note_writer_not_requested(self, role: str) -> None:
        self._note_writer(role, schema.WRITER_NOT_REQUESTED)

    def note_writer_not_produced(self, role: str, path: Path) -> None:
        self._note_writer(role, schema.WRITER_PRESENCE_UNKNOWN, path)

    def _note_writer(self, role: str, result: str, path: Optional[Path] = None) -> None:
        if self._recorder is None:
            return
        self._writers[role] = {
            "role": role,
            "result": result,
            "this_round": result == schema.WRITER_COMMITTED,
            "sha256": None,
            "bytes": None,
        }
        if path is not None:
            self._writer_paths[role] = path

    def note_reuse(self, translated: Path, bilingual: Path) -> None:
        """The original file already passed the production reuse check."""
        if self._recorder is not None:
            self._reused = {
                "original": True,
                "translated": has_regular_file(translated),
                "bilingual": has_regular_file(bilingual),
            }

    def note_abort(self) -> None:
        """本轮被异常中止：终态是失败，不是部分完成。"""
        self._aborted = True

    def mark_unknown(self) -> None:
        """本轮被中止，没有可信终态：终态保留 unknown。"""
        self._unknown = True

    def note_error(self, error: BaseException, location: Optional[str] = None) -> None:
        """记录本轮的一个原始异常（本仓自己保留细节）。"""
        self._note_error(None, error, location)

    def _note_error(
        self,
        role: Optional[str],
        error: BaseException,
        location: Optional[str] = None,
    ) -> None:
        if self._recorder is None:
            return
        error_type = type(error).__name__
        cause_chain = cause_types(error)
        if any(
            item["stage"] == self._stage and item["error_type"] == error_type
            and (role is None or item["role"] == role)
            and item.get("cause_types") == cause_chain
            for item in self._errors
        ):
            return
        self._errors.append(
            {
                "stage": self._stage,
                "role": role,
                "error_type": error_type,
                "cause_types": cause_chain,
                "location": location or schema.PIPELINE_ERROR_LOCATION,
            }
        )

    # ── 观察 ──────────────────────────────────────────────────────

    def start(self) -> None:
        """记录操作开始——它发生在结果可能出现之前。"""
        if self._recorder is None:
            return
        self._started_details = self._details_payload("started")
        self._pending.append(
            {
                "step_id": self.step_id,
                "check_id": schema.CHECK_ACTION_STARTED,
                "expected": "started",
                "actual": "started",
                "disposition": "expected",
                "evidence_ref": evidence_ref_for(self.input_id),
                "terminal_check_id": schema.TERMINAL_CHECK_ID,
                "details": self._started_details,
            }
        )
        # 开始行立刻落盘：此刻还没有任何计时器打开。
        self.flush()

    def finish(self, metrics: Optional[Mapping[str, Any]] = None) -> None:
        """记录本轮终态（先缓冲，由 :meth:`flush` 落盘）。"""
        if self._finished:
            return
        self._finished = True
        if self._recorder is None:
            return

        self._probe_writer_outputs()
        details = self._details_payload("finished", metrics=metrics)
        self._pending.extend(writer_rows(
            input_id=self.input_id, step_id=self.step_id, requested_mode=self.requested_mode,
            writers=self._writers, details=details,
        ))
        if self._primary_error or self._fallback_engaged or self._fallback_unavailable:
            self._pending.append(fallback_row(
                input_id=self.input_id, step_id=self.step_id,
                unavailable=self._fallback_unavailable, details=details,
            ))

        requested_expected = self._publication_state().requested_expected()
        requested_actual = self._publication_state().requested_actual()
        self._pending.append(
            {
                "step_id": self.step_id,
                "check_id": schema.CHECK_REQUESTED_OUTPUTS,
                "expected": requested_expected,
                "actual": requested_actual,
                "disposition": (
                    "unknown"
                    if requested_actual == schema.ACTUAL_UNKNOWN
                    else (
                        "expected"
                        if requested_expected == requested_actual
                        else "deviation"
                    )
                ),
                "issue_key": self._issue_key(requested_actual),
                "evidence_ref": evidence_ref_for(self.input_id),
                "details": details,
            }
        )

        outcome = self._publication_state().publication_actual()
        outcome_expected = (
            schema.EXPECTED_REUSED if self._reused is not None else schema.PUBLISHED_CURRENT
        )

        # 费用行先写，终态行最后写：这样一次没写完的旁路一定以“没有终态”
        # 收尾，消费方据此判定终态未知，而不会把半截记录读成可信终态。
        self._pending.append(
            {
                "step_id": self.step_id,
                "check_id": schema.CHECK_COST_RECEIPT,
                "expected": schema.COST_UNKNOWN,
                "actual": schema.COST_UNKNOWN,
                "disposition": "unknown",
                "evidence_ref": evidence_ref_for(self.input_id),
                "details": details,
            }
        )

        self._pending.append(
            {
                "step_id": self.step_id,
                "check_id": schema.CHECK_PUBLICATION_OUTCOME,
                "expected": outcome_expected,
                "actual": outcome,
                "disposition": (
                    "unknown"
                    if outcome == schema.ACTUAL_UNKNOWN
                    else (
                        "expected"
                        if outcome_expected == outcome
                        else "deviation"
                    )
                ),
                "evidence_ref": evidence_ref_for(self.input_id),
                "details": details,
            }
        )

    def flush(self) -> None:
        """把缓冲的观察写到旁路。

        调用方必须在没有任何计时器打开时调用它：旁路自身的写入耗时不属于
        被测量的那段工作。重复调用是安全的——同样的内容只写一次。

        写盘过程中出现的任何异常都不得替换业务结果：这里的异常一律记成
        不完整的诊断，业务的返回值与退出码不受影响。
        """
        if self._recorder is None or not self._pending:
            return
        pending, self._pending = self._pending, []
        for entry in pending:
            try:
                self._recorder.record(**entry)
            except Exception as exc:  # 旁路的常规异常不替换业务结果，但保留中断信号并记日志
                reason = f"feedback_write_failed:{type(exc).__name__}"
                facts = describe_error(exc, "core/feedback.py#OperationFeedback.flush")
                record_failure(
                    "feedback_projection", exc, notice=(logger, reason),
                    notice_context={"mc_feedback_failure": facts}, step_id=self.step_id,
                )
                self._recorder.note_failure(reason)

    # ── 内部 ──────────────────────────────────────────────────────

    def _emit_transcription_started(self, actual: str) -> None:
        if self._recorder is None:
            return
        self._pending.append(
            {
                "step_id": self.step_id,
                "check_id": schema.CHECK_TRANSCRIPTION_STARTED,
                "expected": actual,
                "actual": actual,
                "disposition": "expected",
                "evidence_ref": evidence_ref_for(self.input_id),
                "details": self._started_details,
            }
        )


    def _issue_key(self, requested_actual: str) -> Optional[str]:
        """根因已确认时才带 issue_key。

        ``stale-output-success`` 只覆盖“上一版确实留在了盘上”这一类；
        ``missing_translations``（连上一版都没有）与它可观察到的现象不同，
        责任层相同但没有可指认的旧件，因此不带 issue_key。
        """
        if requested_actual in (schema.ACTUAL_PREVIOUS_TRANSLATIONS, schema.ACTUAL_STALE_AND_MISSING):
            return schema.ISSUE_STALE_OUTPUT
        return None


    def _publication_state(self) -> PublicationState:
        return PublicationState(
            requested_mode=self.requested_mode,
            visibility_unknown=self._unknown,
            was_reused=self._reused is not None,
            aborted=self._aborted,
            stage=self._stage,
            translator_unavailable=self._translator_unavailable,
            writer_results={role: entry.get("result") for role, entry in self._writers.items()},
            fallback_engaged=self._fallback_engaged,
        )

    def _probe_writer_outputs(self) -> None:
        # Gather optional evidence only after the business timers have stopped.
        for role, path in self._writer_paths.items():
            present = has_regular_file(path)
            entry = self._writers[role]
            if entry["result"] == schema.WRITER_PRESENCE_UNKNOWN and present is not None:
                entry["result"] = schema.WRITER_PREVIOUS_KEPT if present else schema.WRITER_ABSENT
            if present:
                entry["sha256"], entry["bytes"] = file_fingerprint(path)

    def _details_payload(
        self, phase: str, metrics: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        """本仓自己的一条步骤日志：不含路径、逐字稿正文与凭证。"""
        payload: Dict[str, Any] = {
            "schema_version": schema.DETAIL_SCHEMA,
            "phase": phase,
            "input_id": self.input_id,
            "step_id": self.step_id,
            "requested_mode": self.requested_mode,
            "force": self.force,
            "projection_version": ADAPTER_VERSION,
            "recorded_at": now(),
        }
        if phase == "finished":
            payload["engine_started"] = self._engine_started
            payload["writers"] = [
                self._writers[role] for role in schema.ROLES if role in self._writers
            ]
            payload["errors"] = list(self._errors)
            payload["metrics"] = dict(metrics or {})
            payload["outcome"] = self._publication_state().publication_actual()
            payload["engine"] = {
                "fallback_engaged": self._fallback_engaged,
                "fallback_engine": self._fallback_engine,
                "primary_error": self._primary_error,
                "fallback_unavailable": self._fallback_unavailable,
                "fallback_unavailable_error": self._fallback_unavailable_error,
            }
            payload["translation"] = {
                "requested": self.requested_mode == schema.MODE_TRANSLATED,
                "ran": self.requested_mode == schema.MODE_TRANSLATED
                and not self._translator_unavailable,
                "unavailable": self._translator_unavailable,
                "unavailable_error_type": self._translator_error_type,
            }
            # 本仓没有用量收据：费用与用量保持未知，写明依据。
            payload["usage"] = {"known": False, "basis": schema.USAGE_UNKNOWN_BASIS}
            if self._reused is not None:
                payload["reused_outputs"] = dict(self._reused)
        return payload


def begin_operation(
    *,
    audio_path: Any,
    translate_requested: bool,
    force: bool,
    translator_ready: bool = True,
    translator_error_type: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    session: Optional[FeedbackSession] = None,
) -> OperationFeedback:
    """开始一次转录操作的反馈投影。

    没有启用旁路时返回一个空操作对象：调用方不需要为它写任何分支。
    旁路目的地不合法时同样返回空操作对象——旁路永远不能让主任务失败。
    翻译意图（请求与否、翻译器是否真的可用）由调用边界显式传入。
    """
    try:
        recorder = recorder_from_env(environ) if session is None else session.recorder
    except Exception as exc:  # 防御：投影永远不成为业务失败的原因
        record_failure("feedback_initialization", exc, notice=(logger, f"反馈旁路不可用: {type(exc).__name__}"))
        recorder = None
    mode = schema.MODE_TRANSLATED if translate_requested else schema.MODE_ORIGINAL_ONLY
    try:
        input_id = input_identity(audio_path)
    except Exception as exc:
        record_failure("input_identity", exc)
        input_id = hashlib.sha256(str(audio_path).encode("utf-8", "replace")).hexdigest()[:12]
    return OperationFeedback(
        recorder,
        input_id=input_id,
        requested_mode=mode,
        force=force,
        translator_ready=translator_ready,
        translator_error_type=translator_error_type,
    )
