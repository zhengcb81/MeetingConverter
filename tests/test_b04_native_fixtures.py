"""B-04：Windows 上真实入口不得弹出任何可见控制台窗口。

夹具来自规范冻结的 ``fixtures.assert_no_new_console_windows``：以 Win32
``EnumWindows`` + 进程树 PID 过滤轮询当前测试进程及其全部子孙进程，新增
可见顶层窗口即失败。非 Windows 平台为安全 no-op（此处按 windows_only
只在本机跑）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from subprocess_support import fixture_environment, run_child

REPO = Path(__file__).resolve().parents[1]


def _run_owner_commands(tmp_path: Path) -> None:
    env = {
        **fixture_environment(),
        "RESEARCH_FEEDBACK_STATE_ROOT": str(tmp_path / "state"),
    }
    lookup = run_child(
        [sys.executable, "-B", str(REPO / "feedback_owner.py"),
         "--db", str(tmp_path / "owner.sqlite"), "get-action", "b04-no-such-action"],
        cwd=tmp_path, env=env, capture_output=True, timeout=30,
    )
    assert lookup.returncode == 0, lookup.stderr
    usage = run_child(
        [sys.executable, "-B", str(REPO / "transcribe.py"), "--help"],
        cwd=tmp_path, env=env, capture_output=True, timeout=30,
    )
    assert usage.returncode == 0, usage.stderr


@pytest.mark.e2e_offline
@pytest.mark.windows_only
@pytest.mark.skipif(os.name != "nt", reason="Windows native window semantics")
def test_owner_commands_spawn_zero_console_windows(tmp_path):
    from tools.anti_trick_gate_spec.fixtures import assert_no_new_console_windows

    result = assert_no_new_console_windows(lambda: _run_owner_commands(tmp_path))
    assert result["checked"] is True
    assert result["new_visible_windows"] == 0
    assert result["polls"] > 0
