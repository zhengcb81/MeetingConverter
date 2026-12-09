"""D5: when both log destinations fail, the business result survives.

The diagnostics of this product are a sidecar: a command whose every log
path is unwritable must still produce its business exit code, its business
stdout, one controlled warning on stderr, and nothing else. The same run
must also leave no trace of the credentials it put on the wire.
"""

from __future__ import annotations

import json

import pytest
from e2e_harness import (
    COMPANY_MODULE,
    COMPARE_MODULE,
    TRANSCRIBE_MODULE,
    IsolatedRuntime,
    LoopbackProvider,
    synthetic_key,
    write_config,
    write_wav,
)

from tools.anti_trick_gate_spec.compliance_redaction import REDACTION_VECTORS
from tools.anti_trick_gate_spec.fixtures import (
    create_readonly_dir_blocker,
    remove_readonly_dir_blocker,
)

pytestmark = pytest.mark.e2e_offline


@pytest.fixture
def provider():
    with LoopbackProvider() as stub:
        yield stub


@pytest.fixture
def runtime(tmp_path):
    return IsolatedRuntime.create(tmp_path / "runtime")


@pytest.fixture
def recording(runtime):
    return write_wav(runtime.root / "input" / "meeting.wav")


def _every_text(runtime) -> list:
    """Everything the run could have written, as text."""
    texts = []
    for root in (runtime.state, runtime.output):
        if not root.exists():
            continue
        for item in sorted(root.rglob("*")):
            if item.is_file():
                texts.append(item.read_text(encoding="utf-8", errors="ignore"))
    return texts


def test_d5_dual_readonly_log_dirs_keep_the_business_result(runtime, tmp_path):
    """The management entry writes its catalog while both log paths are dead."""
    blockers = [
        create_readonly_dir_blocker(tmp_path / "blocked-state"),
        create_readonly_dir_blocker(tmp_path / "blocked-dir"),
    ]
    try:
        added = runtime.run(
            COMPANY_MODULE,
            "add",
            "示例公司",
            "--en",
            "Example Co",
            "--ticker",
            "0001.HK",
            "--sector",
            "离线测试",
            env_extra={
                "RESEARCH_FEEDBACK_STATE_ROOT": str(blockers[0]),
                "RESEARCH_FEEDBACK_DIR": str(blockers[1]),
            },
        )
    finally:
        for blocker in blockers:
            remove_readonly_dir_blocker(blocker)

    # The business result is intact: the catalog was written and reported.
    assert added.returncode == 0, (added.stdout, added.stderr)
    assert "已添加: 示例公司" in added.stdout
    assert (runtime.root / "companies.yaml").exists()
    # stdout stays a business channel: the diagnostics never touch it.
    assert "diagnostic" not in added.stdout
    # The controlled warning appears once, on stderr.
    assert "diagnostic_log_unavailable" in added.stderr
    assert added.stderr.count("diagnostic_log_unavailable") == 1


def test_d5_compare_failure_never_prints_a_report_or_returns_zero(runtime):
    """A broken configuration is a failure: empty stdout, non-zero exit."""
    (runtime.root / "config.json").write_text("[]", encoding="utf-8")
    recording = write_wav(runtime.root / "input" / "meeting.wav")

    result = runtime.run(COMPARE_MODULE, str(recording), "en")

    assert result.returncode != 0, (result.stdout, result.stderr)
    assert result.stdout == ""
    # The stderr keeps the redacted exception category and the tail of the
    # stack, without echoing the configuration it refused.
    assert "Traceback (most recent call last)" in result.stderr
    assert "ConfigError" in result.stderr


def test_d5_no_credential_reaches_any_stream_or_file(runtime, provider, recording):
    """The credentials and 32-class echoed vectors never leak to any stream or file."""
    echoed_vectors = " | ".join(
        [
            *(vec.sample for vec in REDACTION_VECTORS),
            f"api_key={synthetic_key('asr')}",
            f"Authorization: Bearer {synthetic_key('translation')}",
        ]
    )
    error_body = json.dumps({"error": {"message": echoed_vectors}}).encode("utf-8")
    provider.fail_on_translation(2, error_body=error_body)
    result = runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        write_config(runtime.root / "config.json", provider),
        "--output",
        runtime.output,
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    # The wire really carried them: the loopback saw both credentials.
    assert provider.of_kind("asr")[0].headers["api-key"] == synthetic_key("asr")
    assert provider.of_kind("translation")[0].headers["authorization"] == (
        f"Bearer {synthetic_key('translation')}"
    )

    # Non-vacuous check: the failure diagnostic was actually recorded across stderr,
    # rotating log, and JSONL journal.
    assert "TranslationError" in result.stderr
    journal_path = runtime.state / "logs" / "transcribe.jsonl"
    assert journal_path.exists()
    journal_rows = [
        json.loads(line)
        for line in journal_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(row.get("phase") in {"error", "warning", "completed"} for row in journal_rows), (
        journal_rows
    )
    log_files = [
        item
        for item in sorted((runtime.state / "logs").rglob("*"))
        if item.is_file() and item.suffix == ".log"
    ]
    assert log_files, list((runtime.state / "logs").rglob("*"))
    assert any("TranslationError" in item.read_text(encoding="utf-8", errors="ignore") for item in log_files)

    haystacks = [result.stdout, result.stderr, *(_every_text(runtime))]
    for secret in (synthetic_key("asr"), synthetic_key("translation")):
        assert all(secret not in text for text in haystacks), secret
    for vec in REDACTION_VECTORS:
        for forbidden in vec.forbidden_substrings:
            assert all(forbidden not in text for text in haystacks), (vec.vector_id, forbidden)
