"""MeetingConverter CI must keep the original guardrails and execute the owner suites on both platforms."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
POLICY = ROOT / "tests/contract/test_policy.json"


def _workflow():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _triggers(data: dict) -> dict:
    triggers = data.get("on", data.get(True))
    assert isinstance(triggers, dict), "workflow must declare on: triggers"
    return triggers


def _covers(config: dict | None, branch: str) -> bool:
    if config is None:
        return True
    branches = config.get("branches")
    if branches is None:
        return True
    return branch in branches or "**" in branches


def test_push_trigger_runs_on_every_branch():
    """恢复的原护栏 1：全分支 push 都触发测试，不留静默分支。"""
    on = _triggers(_workflow())
    assert "push" in on, "missing trigger: push"
    config = on.get("push") or {}
    assert _covers(config, "master"), "push must cover the mainline"
    assert _covers(config, "feature/example"), "push must cover feature branches"


def test_module_pr_and_explicit_release_triggers():
    on = _triggers(_workflow())
    assert set(on["pull_request"]["branches"]) == {"master", "main"}
    assert "workflow_dispatch" in on


def test_native_platforms_use_the_policy_and_exact_checkout():
    """恢复的原护栏 2：双 OS 矩阵与策略 markexpr 一一对应，检出钉死受测树。"""
    job = _workflow()["jobs"]["test"]
    policy = json.loads(POLICY.read_bytes())["platforms"]
    rows = job["strategy"]["matrix"]["include"]
    assert {(row["runner"], row["platform"], row["marks"]) for row in rows} == {
        ("ubuntu-latest", "linux", policy["linux"]["markexpr"]),
        ("windows-latest", "windows", policy["windows"]["markexpr"]),
    }
    checkout, = (step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "${{ env.S6_REVISION }}"
    assert job["env"]["S6_REVISION"] == "${{ github.event.pull_request.head.sha || github.sha }}"
    assert 0 < job["timeout-minutes"] <= 15


def test_actual_discovery_and_execution_are_both_mandatory():
    job = _workflow()["jobs"]["test"]
    steps = job["steps"]
    assert not job.get("continue-on-error")
    pytest_steps = [step for step in steps if "python -m pytest " in step.get("run", "")]
    assert len(pytest_steps) == 2
    collect, run = pytest_steps
    assert "--collect-only" in collect["run"] and "--collect-only" not in run["run"]
    for step in pytest_steps:
        assert not step.get("if") and not step.get("continue-on-error")
        command = step["run"]
        assert command.endswith("tests/")
        assert '--s6-revision "$S6_REVISION"' in command
        assert '-m "$S6_MARKS"' in command
        assert "--cov=" not in command
        assert "${{ matrix.platform }}" in command, "evidence file names must include platform to prevent merge-multiple overwrites"


def test_dual_platform_coverage_ledger_is_mandatory():
    """恢复的原护栏 3：双平台证据汇聚后由 coverage --repo-root 联合核账。"""
    job = _workflow()["jobs"]["coverage"]
    command = job["steps"][-1]["run"]
    assert "anti_trick_gate_spec coverage" in command
    assert "--repo-root" in command
    assert "--platform linux" in command and "--platform windows" in command
    assert "--policy tests/contract/test_policy.json" in command
    assert not job.get("continue-on-error")


def test_every_setup_python_pins_the_single_version():
    """恢复的原护栏 4：全部 job 钉死同一 Python 版本。"""
    pinned = set()
    for job in _workflow()["jobs"].values():
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("actions/setup-python@"):
                pinned.add(step.get("with", {}).get("python-version"))
    assert pinned == {"3.13"}, pinned


def test_no_step_masks_failures():
    for name, job in _workflow()["jobs"].items():
        assert not job.get("continue-on-error"), name
        for step in job.get("steps", []):
            assert not step.get("continue-on-error"), f"{name}: {step}"
            expression = str(step.get("if", ""))
            assert "always(" not in expression, f"{name} always() masks failures: {expression}"


def test_every_job_has_bounded_timeout():
    for name, job in _workflow()["jobs"].items():
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int) and 0 < timeout <= 15, f"bad timeout on {name}: {timeout}"


def _eval_gha_release_gate(
    expr: str,
    *,
    event_name: str,
    release_check_result: str,
    release_check_run: str,
    cancelled: bool = False,
) -> bool:
    """Evaluate the GHA job-level `if:` including implicit success() semantics."""
    normalized = " ".join(expr.split())
    has_status_fn = any(
        token in normalized for token in ("success(", "failure(", "always(", "cancelled(")
    )
    if not has_status_fn and release_check_result != "success":
        return False
    env = {
        "!cancelled()": str(not cancelled),
        "github.event_name == 'push'": str(event_name == "push"),
        "needs.release_check.result == 'success'": str(release_check_result == "success"),
        "needs.release_check.outputs.run == 'true'": str(release_check_run == "true"),
    }
    python_expr = normalized
    for key, val in env.items():
        python_expr = python_expr.replace(key, val)
    python_expr = python_expr.replace("&&", " and ").replace("||", " or ")
    assert set(python_expr.replace("True", "").replace("False", "").replace("and", "").replace("or", "").strip("() ")) == set(), (
        f"Unexpected expression shape in job if: {normalized!r}"
    )
    return bool(eval(python_expr, {"__builtins__": {}}, {}))


def test_push_event_runs_static_test_and_coverage_when_release_check_is_skipped():
    """P0-3: push 时 release_check 为 skipped，static/test 仍必须运行且不被隐式 success() 跳过。"""
    jobs = _workflow()["jobs"]
    for job_name in ("static", "test"):
        job = jobs[job_name]
        assert job.get("needs") == "release_check"
        expr = str(job.get("if", ""))
        assert "!cancelled()" in expr, f"{job_name} must disable implicit success() on skipped needs"
        assert "always(" not in expr, f"{job_name} must not mask cancellations with always()"
        # push: release_check is skipped -> static and test MUST run
        assert _eval_gha_release_gate(
            expr, event_name="push", release_check_result="skipped", release_check_run=""
        ) is True
        # workflow_dispatch with run == 'true' -> MUST run
        assert _eval_gha_release_gate(
            expr, event_name="workflow_dispatch", release_check_result="success", release_check_run="true"
        ) is True
        # workflow_dispatch with run == 'false' (reused receipt) -> MUST skip
        assert _eval_gha_release_gate(
            expr, event_name="workflow_dispatch", release_check_result="success", release_check_run="false"
        ) is False
        # workflow_dispatch when release_check failed -> MUST skip
        assert _eval_gha_release_gate(
            expr, event_name="workflow_dispatch", release_check_result="failure", release_check_run="true"
        ) is False
        # pull_request -> MUST skip (PR uses scope + module)
        assert _eval_gha_release_gate(
            expr, event_name="pull_request", release_check_result="skipped", release_check_run=""
        ) is False
        # cancelled -> MUST skip
        assert _eval_gha_release_gate(
            expr, event_name="push", release_check_result="skipped", release_check_run="", cancelled=True
        ) is False

    # coverage runs whenever [static, test] both succeed (both push and workflow_dispatch)
    coverage_job = jobs["coverage"]
    assert set(coverage_job["needs"]) == {"static", "test"}
    assert "if" not in coverage_job or "push" in str(coverage_job["if"])

    # release_verified runs only on workflow_dispatch after all 4 upstream jobs succeed
    verified_job = jobs["release_verified"]
    assert set(verified_job["needs"]) == {"release_check", "static", "test", "coverage"}
    assert verified_job.get("if") == "github.event_name == 'workflow_dispatch'"
