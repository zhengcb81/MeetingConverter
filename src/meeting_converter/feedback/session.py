"""Bind one feedback recorder to the current invocation."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from .delivery import DeliveringRecorder
from .feedback_runtime import (
    FEEDBACK_DIR_ENV,
    FEEDBACK_OUT_ENV,
    current_run_identity,
    resolve_run_identity,
    resolve_state_root,
)
from .local_diagnostics import record_failure
from .observation_store import FeedbackRecorder

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeedbackSession:
    """Carry one original invocation's delivery into its file operations."""

    recorder: Optional[FeedbackRecorder]


def resolve_delivery_dir(environ: Optional[Mapping[str, str]] = None) -> Path:
    """默认交付的公开收件目录。

    ``RESEARCH_FEEDBACK_DIR`` 直接指定隔离的公开收件目录；否则用
    ``RESEARCH_FEEDBACK_STATE_ROOT`` 指定的状态根（隔离测试把本机状态根映射
    到临时目录）下的 ``observations``；两者都没有时用本机默认状态根。
    """
    env = os.environ if environ is None else environ
    raw_dir = env.get(FEEDBACK_DIR_ENV)
    if isinstance(raw_dir, str) and raw_dir.strip():
        return Path(raw_dir.strip())
    return resolve_state_root(env) / "observations"


def recorder_from_env(
    environ: Optional[Mapping[str, str]] = None,
) -> Optional[FeedbackRecorder]:
    """为此调用建立独立的 recorder。

    宿主通过 ``RESEARCH_FEEDBACK_OUT`` 指定单次旁路文件时沿用既有单次文件
    模式（OUT 优先于一切）；否则默认交付到 owner 自有的持久收件目录
    （``RESEARCH_FEEDBACK_DIR`` 指定隔离收件目录，或状态根下的
    ``observations``）。运行与尝试身份可以由宿主通过
    ``RESEARCH_FEEDBACK_RUN_ID`` / ``RESEARCH_FEEDBACK_ATTEMPT_ID`` 提供。
    目的地不合法时返回 None：旁路永远不能让主任务失败。
    """
    env = os.environ if environ is None else environ
    if environ is None:
        run_id, attempt_id = current_run_identity(env)
    else:
        # An explicit mapping is this call's own identity, not the ambient one.
        run_id, attempt_id = resolve_run_identity(env)

    raw = env.get(FEEDBACK_OUT_ENV)
    if isinstance(raw, str) and raw.strip():
        try:
            return FeedbackRecorder(raw.strip(), run_id=run_id, attempt_id=attempt_id)
        except Exception as exc:
            # 目的地不合法（例如没有文件名的盘符）：旁路不可用，但主任务照常。
            record_failure("feedback_destination", exc, notice=(logger, f"反馈旁路目的地不可用: {type(exc).__name__}"))
            return None

    try:
        return DeliveringRecorder(
            resolve_delivery_dir(env), run_id=run_id, attempt_id=attempt_id,
            recovery_dir=resolve_state_root(env) / "recovery",
        )
    except Exception as exc:
        record_failure("feedback_destination", exc, notice=(logger, f"反馈交付目录不可用: {type(exc).__name__}"))
        return None
