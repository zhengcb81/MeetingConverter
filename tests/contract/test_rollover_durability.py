"""S6 统一轮转与持久化韧性合规套件：R01–R05（真物理场景，真子进程）。

本仓写入器绑定：``append_jsonl``（os.fsync + 文件锁 + 延迟轮转）套上
journal 语义——失败不抛给业务路径，按目的地去重告警一次。R04 用真双
OS 进程竞态；R05 用真实子进程 + 双只读日志目录，机器入口 stdout 保持
纯 JSON 协议。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from meeting_converter.feedback.diagnostic_storage import append_jsonl
from tools.anti_trick_gate_spec.compliance_rollover import assert_rollover_durability

REPO = Path(__file__).resolve().parents[2]
WORKER = REPO / "tests" / "rollover_worker.py"
OWNER = REPO / "feedback_owner.py"

#: R04：保留代数覆盖全部轮转（0 丢失的前提），阈值小到必然多次轮转。
R04_ROTATE_BYTES = 2048
R04_GENERATIONS = 24


class _DurabilityJournal:
    """append_jsonl 的诊断语义封装：失败不抛出，按目的地告警一次。"""

    def __init__(self, path: Path, max_bytes: int):
        self._path = path
        self._max = max_bytes
        self._warned = False

    def __call__(self, record: dict) -> None:
        line = (json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
        try:
            append_jsonl(self._path, line, rotate_bytes=self._max)
        except (OSError, ValueError) as error:
            if not self._warned:
                self._warned = True
                print(
                    f"meeting-converter diagnostic_log_unavailable error_type={type(error).__name__}",
                    file=sys.stderr,
                )


def _writer_factory(path: Path, max_bytes: int):
    return _DurabilityJournal(path, max_bytes)


def _worker_command(index: int, log_dir: Path, events: int):
    command = [
        sys.executable, "-B", str(WORKER),
        str(log_dir), str(events), str(R04_ROTATE_BYTES), str(R04_GENERATIONS),
    ]
    env = {
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "*",
        "RESEARCH_FEEDBACK_STATE_ROOT": str(log_dir / f"unused-state-{index}"),
    }
    return command, env


def _owner_command(kind: str, work_dir: Path) -> list[str]:
    command = [
        sys.executable, "-B", str(OWNER),
        "--db", str(work_dir / f"r05-{kind}.sqlite"),
    ]
    if kind == "success":
        # 只读机器查询：不触 stdin，退出码 0，stdout 是纯 JSON 协议。
        command.extend(("get-action", "r05-no-such-action"))
    else:
        # stdin 为 DEVNULL：JSON 解析失败是确定性失败路径，退出码 2。
        command.append("reconcile")
    return command


@pytest.mark.e2e_offline
def test_rollover_durability_r01_to_r05(tmp_path):
    """R01–R05 全场景一次跑齐：读锁不丢事件、暂态/永久分离、fsync、
    真双进程竞态 0 丢失、双只读目录下退出码与 stdout 协议保持。"""
    report = assert_rollover_durability(
        writer_factory=_writer_factory,
        worker_cmd_factory=_worker_command,
        r05_success_cmd=_owner_command("success", tmp_path),
        r05_failure_cmd=_owner_command("failure", tmp_path),
        r05_primary_env_var="RESEARCH_FEEDBACK_STATE_ROOT",
        r05_fallback_env_var="RESEARCH_FEEDBACK_DIR",
        r05_base_env={
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "NO_PROXY": "*",
        },
        r05_cwd=tmp_path,
        r05_stderr_mode="human",
        work_dir=tmp_path / "rollover",
        max_bytes=2048,
        workers=2,
        events_per_worker=200,
        min_rotations=5,
    )
    scenarios = report["scenarios"]
    assert scenarios["R01"]["passed"] is True
    assert scenarios["R03"]["fsync_calls"] >= 1
    assert scenarios["R04"]["distinct_pids"] == 2
    assert scenarios["R04"]["records"] == 400
    assert scenarios["R04"]["archive_files"] >= 5
    assert scenarios["R05"]["success_exit_code"] == 0
    assert scenarios["R05"]["failure_exit_code"] == 2
