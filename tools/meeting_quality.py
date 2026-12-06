"""Static architecture evidence for the MeetingConverter owner (spec v2.0.0)."""

from __future__ import annotations

import sys
from pathlib import Path

from tools.anti_trick_gate_spec.evidence import (
    baseline,
    changed_inventory,
    compare,
    renamed_waivers,
)
from tools.anti_trick_gate_spec.static_scan import scan

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/contract/ratchet_baseline.json"

#: 声明为有意保留的上下文变量：调用身份由每次库调用自己绑定。
CONTEXT_VARIABLES = ("src/meeting_converter/feedback/feedback_runtime.py:_RUN_IDENTITY",)
#: 本仓受认可的日志/诊断原语：except 块调用它们即视为已处置。
#: ``record_failure`` 是 journal 诊断入口；``_note_failure``/``note_failure``
#: 是 recorder 的失败诊断漏斗（内部调用 record_failure 并记内存诊断）。
LOG_SINKS = ("record_failure", "_note_failure", "note_failure")
#: 每个生产入口必须调用的预导入诊断包装器（AT-14）。
BOOTSTRAP_FNS = ("bootstrap_runtime",)
#: 本仓配置的命名根 logger（AT-13a unrooted-logger 判定）。
ROOT_LOGGER = "meeting_converter"


def inspect():
    paths = sorted(path.name for path in ROOT.glob("*.py"))
    historical = [name for name in ("core", "engines") if (ROOT / name).is_dir()]
    return scan(
        ROOT,
        [*paths, *historical, "src/meeting_converter"],
        storage=["src/meeting_converter/feedback/action_store.py"],
        entry=["src/meeting_converter/cli/feedback_owner.py"],
        context=list(CONTEXT_VARIABLES),
        pyproject="pyproject.toml",
        log_sinks=list(LOG_SINKS),
        bootstrap_fns=list(BOOTSTRAP_FNS),
        root_logger=ROOT_LOGGER,
        ruleset="2",
    )


def recorded(result):
    """v2 基线视图：cycle_metrics、internal_import_edges 由 scan 对象自带。"""
    return baseline(result)


def regressions(result):
    before = _baseline_view(_read_baseline())
    after = recorded(result)
    return (
        compare(after, before) + renamed_waivers(after, before),
        changed_inventory(result, before, ROOT),
    )


def _read_baseline():
    import json

    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _baseline_view(document: dict) -> dict:
    """The shared comparator reads the finding list; v1 baselines keep working."""
    if document.get("schema") == "s6-static-baseline/2":
        return document
    return {**document, "schema": "s6-static-baseline/1"}


if __name__ == "__main__":
    if sys.argv[1:] != ["baseline"]:
        raise SystemExit("usage: python -m tools.meeting_quality baseline")
    import json

    print(json.dumps(recorded(inspect()), indent=2, sort_keys=True))
