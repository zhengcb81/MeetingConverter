"""D2: a startup failure stops the command before it reaches the provider.

Three inputs must never turn into a provider request: a configuration that
cannot be read, an environment value that cannot name a path, and an input
that is not there. In every case the command exits non-zero, the provider is
never contacted, the rotating log is written, and the real home directory is
left exactly as it was.
"""

from __future__ import annotations

import json

import pytest
from e2e_harness import (
    TRANSCRIBE_MODULE,
    IsolatedRuntime,
    LoopbackProvider,
    home_entries,
    tree_entries,
    write_config,
    write_wav,
)

pytestmark = pytest.mark.e2e_offline


@pytest.fixture
def provider():
    with LoopbackProvider() as stub:
        yield stub


@pytest.fixture
def runtime(tmp_path):
    return IsolatedRuntime.create(tmp_path / "runtime")


def _rotating_log(runtime) -> str:
    log = runtime.state / "logs" / "meeting-converter.log"
    return log.read_text(encoding="utf-8") if log.exists() else ""


def _journal(runtime) -> list:
    journal = runtime.state / "logs" / "transcribe.jsonl"
    if not journal.exists():
        return []
    rows = []
    for line in journal.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def test_d2_broken_configuration_stops_before_any_provider_request(runtime, provider):
    """A configuration that cannot be read is refused, not worked around."""
    recording = write_wav(runtime.root / "input" / "meeting.wav")
    config = runtime.root / "config.json"
    config.write_text("{ this is not json", encoding="utf-8")
    before = home_entries()

    result = runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
    )

    assert result.returncode != 0, (result.stdout, result.stderr)
    assert provider.requests == []
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    assert "JSONDecodeError" in result.stderr or "ConfigError" in result.stderr
    # The rotating log keeps the failure, and the real home is untouched.
    assert "meeting-converter.log" in {item.name for item in (runtime.state / "logs").iterdir()}
    assert "JSONDecodeError" in _rotating_log(runtime)
    assert home_entries() == before
    assert tree_entries(runtime.home) == []


def test_d2_broken_configuration_never_silently_disables_translation(runtime, provider):
    """A refused configuration is a refusal, not a run without translation."""
    recording = write_wav(runtime.root / "input" / "meeting.wav")
    config = runtime.root / "config.json"
    config.write_text(json.dumps({"deepseek_api_key": "unused"}), encoding="utf-8")
    config.write_text("[]", encoding="utf-8")

    result = runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
    )

    assert result.returncode != 0, (result.stdout, result.stderr)
    assert provider.requests == []
    # The refusal is recorded as a refusal, with the stage that refused.
    errors = [row for row in _journal(runtime) if row.get("phase") == "error"]
    assert errors, _journal(runtime)
    assert errors[0]["stage"] == "config"
    assert errors[0]["error_type"] in {"ConfigError", "JSONDecodeError"}


def test_d2_missing_input_stops_before_any_provider_request(runtime, provider):
    """An input that is not there is refused before any work is done."""
    config = write_config(runtime.root / "config.json", provider)
    before = home_entries()

    result = runtime.run(
        TRANSCRIBE_MODULE,
        runtime.root / "input" / "absent.wav",
        "--config",
        config,
        "--output",
        runtime.output,
    )

    assert result.returncode != 0, (result.stdout, result.stderr)
    assert provider.requests == []
    assert "未找到音频文件" in result.stderr
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    assert home_entries() == before
    assert tree_entries(runtime.home) == []


def test_d2_illegal_environment_value_stops_before_any_provider_request(runtime, provider):
    """A destination no path can name is an illegal value."""
    recording = write_wav(runtime.root / "input" / "meeting.wav")
    config = write_config(runtime.root / "config.json", provider)
    before = home_entries()

    result = runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
        env_extra={"RESEARCH_FEEDBACK_OUT": str(runtime.state) + "\x01broken.jsonl"},
    )

    assert result.returncode != 0, (result.stdout, result.stderr)
    assert provider.requests == []
    assert "ConfigError" in result.stderr or "诊断环境不可用" in result.stderr
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    # The refusal is still written down instead of being lost: the rotating
    # log of the private data root keeps the failure category.
    rotating = runtime.state / "logs" / "meeting-converter.log"
    assert rotating.exists(), tree_entries(runtime.root)
    assert "diagnostic_runtime_unavailable" in rotating.read_text(encoding="utf-8")
    assert home_entries() == before
    assert tree_entries(runtime.home) == []
