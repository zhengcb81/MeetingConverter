"""Run the canonical v2 gate command for this repository.

The canonical strict scan command lives here and in the workflow. One source
of truth: CI and local runs execute exactly this argv via
``python tests/contract/run_static_gate.py [extra scan args...]``. The
strict/no-slack/zero-rule flags are the release-batch hard gates: AT-11/13/14
must stay at zero and the baseline must carry no slack.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = "tools.anti_trick_gate_spec"
STORAGE = "src/meeting_converter/feedback/action_store.py"
MACHINE_ENTRY = "src/meeting_converter/cli/feedback_owner.py"
SOURCES = ("src/meeting_converter", "company_manager.py", "compare_engines.py", "feedback_owner.py", "transcribe.py")
LOG_CONTEXTS = ("src/meeting_converter/feedback/feedback_runtime.py:_RUN_IDENTITY",)
LOG_SINKS = ("record_failure", "_note_failure", "note_failure")
BOOTSTRAP_FNS = ("bootstrap_runtime",)
ROOT_LOGGER = "meeting_converter"
ZERO_RULES = ("AT-11", "AT-13", "AT-14")


def scan_command(extra: list[str] | None = None) -> list[str]:
    """Assemble the canonical strict scan argv (identical to the workflow step)."""
    command = [
        sys.executable, "-m", SPEC, "scan",
        "--root", ".",
        "--pyproject", "pyproject.toml",
        "--storage", STORAGE,
        "--machine-entry", MACHINE_ENTRY,
    ]
    for name in SOURCES:
        command.extend(("--source", name))
    for name in LOG_CONTEXTS:
        command.extend(("--log-context", name))
    for name in LOG_SINKS:
        command.extend(("--log-sink", name))
    for name in BOOTSTRAP_FNS:
        command.extend(("--bootstrap-fn", name))
    command.extend(("--root-logger", ROOT_LOGGER))
    command.extend(("--baseline", "tests/contract/ratchet_baseline.json"))
    command.extend(("--strict", "--no-slack"))
    for rule in ZERO_RULES:
        command.extend(("--zero-rule", rule))
    if extra:
        command.extend(extra)
    return command


def main() -> int:
    completed = subprocess.run(scan_command(list(sys.argv[1:])), cwd=ROOT)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
