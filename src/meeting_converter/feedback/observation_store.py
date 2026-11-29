"""Own the append-only observations and their durable detail records."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .diagnostic_storage import append_jsonl
from .feedback_runtime import ADAPTER_VERSION, feedback_io_path, safe_identity
from .local_diagnostics import record_event, record_failure
from .schema import (
    DISPOSITIONS,
    OBSERVATION_SCHEMA,
    OWNER,
    details_identity,
    nonempty_string,
    observation_identity,
)

logger = logging.getLogger(__name__)


def read_jsonl_rows(path: Path) -> List[dict]:
    """读取一个 JSONL 文件；读不到或不是 JSON 行时不给记录。"""
    try:
        path = feedback_io_path(path)
        if not path.is_file():
            return []
        raw = path.read_bytes()
    except OSError:
        return []
    records: List[dict] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


class FeedbackRecorder:
    """一次运行的单写者、只追加的 JSONL 落点。

    写失败永远不抛异常：它被记在 ``write_failures`` 与 ``diagnostics`` 上，
    并在本仓已有的本地诊断通道（logging）上报告，调用方保留自己的退出码、
    结果与重试行为。
    """

    def __init__(
        self,
        out_path: Any,
        *,
        run_id: str,
        attempt_id: str,
        version: str = ADAPTER_VERSION,
        owner: str = OWNER,
        details_path: Any = None,
        sink: Any = None,
        details_sink: Any = None,
    ) -> None:
        self.out_path = Path(out_path)
        self.details_path = (
            Path(details_path)
            if details_path is not None
            else self.out_path.with_name(self.out_path.name + ".details.jsonl")
        )
        self.run_id = safe_identity(run_id)
        self.attempt_id = safe_identity(attempt_id)
        self.version = version
        self.owner = owner
        # 注入的 sink 取代文件本身，用来在不改宿主权限模型的前提下演练
        # 一个写不进去的目的地。
        self._sink = sink
        self._details_sink = details_sink
        self.write_failures = 0
        self.diagnostics: List[str] = []
        self._written: set = set()
        self._details_written: set = set()
        self._scan_existing()

    # ── 读回上一轮已经写下的内容 ──────────────────────────────────

    def _scan_existing(self) -> None:
        for record in read_jsonl_rows(self.out_path):
            if "check_id" in record:
                self._written.add(observation_identity(record))
        for record in read_jsonl_rows(self.details_path):
            identifier = record.get("details_id")
            if isinstance(identifier, str):
                self._details_written.add(identifier)

    # ── 写 ────────────────────────────────────────────────────────

    def record(
        self,
        *,
        step_id: str,
        check_id: str,
        expected: str,
        actual: str,
        disposition: Optional[str] = None,
        issue_key: Optional[str] = None,
        evidence_ref: Optional[str] = None,
        details: Optional[Mapping[str, Any]] = None,
        parent_step_id: Optional[str] = None,
        origin_owner: Optional[str] = None,
        terminal_check_id: Optional[str] = None,
    ) -> bool:
        """追加一行观察。True 表示新的一行确实落盘了。"""
        try:
            return self._record(
                step_id=step_id,
                check_id=check_id,
                expected=expected,
                actual=actual,
                disposition=disposition,
                issue_key=issue_key,
                evidence_ref=evidence_ref,
                details=details,
                parent_step_id=parent_step_id,
                origin_owner=origin_owner,
                terminal_check_id=terminal_check_id,
            )
        except Exception as exc:  # 防御：投影永远不成为业务失败的原因
            self._note_failure(f"feedback_write_failed:{type(exc).__name__}", exc)
            return False

    def _record(
        self,
        *,
        step_id: str,
        check_id: str,
        expected: str,
        actual: str,
        disposition: Optional[str],
        issue_key: Optional[str],
        evidence_ref: Optional[str],
        details: Optional[Mapping[str, Any]],
        parent_step_id: Optional[str],
        origin_owner: Optional[str],
        terminal_check_id: Optional[str],
    ) -> bool:
        if not all(nonempty_string(value) for value in (step_id, check_id, expected, actual)):
            self._note_failure("feedback_write_failed:invalid_observation")
            return False
        if disposition is None:
            disposition = "expected" if expected == actual else "deviation"
        if disposition not in DISPOSITIONS:
            self._note_failure("feedback_write_failed:invalid_disposition")
            return False

        observation: Dict[str, Any] = {
            "schema_version": OBSERVATION_SCHEMA,
            "owner": self.owner,
        }
        if origin_owner and origin_owner != self.owner:
            observation["origin_owner"] = origin_owner
        observation.update(
            {
                "run_id": self.run_id,
                "attempt_id": self.attempt_id,
                "step_id": step_id,
                "check_id": check_id,
                "expected": expected,
                "actual": actual,
                "disposition": disposition,
            }
        )
        if issue_key:
            observation["issue_key"] = issue_key
        if evidence_ref:
            observation["evidence_ref"] = evidence_ref
        observation["version"] = self.version
        if parent_step_id:
            observation["parent_step_id"] = parent_step_id
        if terminal_check_id:
            observation["terminal_check_id"] = terminal_check_id

        identity = observation_identity(observation)
        if identity in self._written:
            # 重投同一份结果：沿用原身份，不新增行。
            return False

        if details is not None:
            detail_record = dict(details)
            identifier = details_identity(detail_record)
            detail_record["details_id"] = identifier
            if identifier in self._details_written:
                observation["details_ref"] = identifier
            elif self._append_jsonl(
                self.details_path, detail_record, sink=self._details_sink
            ):
                self._details_written.add(identifier)
                observation["details_ref"] = identifier
            # details 写不进去时不写 details_ref：不留下指向不存在记录的悬挂引用。

        if not self._append_jsonl(self.out_path, observation, sink=self._sink):
            # 这一行没有到达旁路：它在这里不留身份，之后的尝试仍可送达。
            return False
        self._written.add(identity)
        return True

    def _append_jsonl(
        self, path: Path, record: Mapping[str, Any], *, sink: Any = None
    ) -> bool:
        """追加一行 JSON。False 表示这行没有落到目的地。"""
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        if sink is not None:
            try:
                sink(line)
            except Exception as exc:
                self._note_failure(f"feedback_write_failed:{type(exc).__name__}", exc)
                return False
            return True
        try:
            append_jsonl(path, line.encode("utf-8"))
        except OSError as exc:
            self._note_failure(f"feedback_write_failed:{type(exc).__name__}", exc)
            return False
        return True

    def _note_failure(self, kind: str, error: BaseException | None = None) -> None:
        """记录一条不完整的诊断，并在本仓已有的本地诊断通道上报告。

        诊断留在 recorder 内存里，同时走 logging（stdout/stderr 的内容不受
        影响的是业务输出；本条是诊断，不是业务结果）。主任务的退出码、结果
        与重试行为完全不受影响。
        """
        self.write_failures += 1
        self.diagnostics.append(kind)
        if error is None:
            record_event("feedback_delivery", "error", diagnostic_code=kind)
        else:
            record_failure("feedback_delivery", error, diagnostic_code=kind)
        logger.warning("反馈旁路写入失败（不影响本次转录结果）: %s", kind)

    def note_failure(self, kind: str) -> None:
        """对外的诊断入口（供 flush 兜底使用）。"""
        self._note_failure(kind)
