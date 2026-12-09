"""D3: the command is really killed, and the cold run pays only for what is missing.

A translation that was paid for must never be paid for twice. The command is
interrupted for real - the process tree is terminated, not asked to stop -
and the next run is a cold one: a new process, an empty in-memory state, and
the ledger on disk as the only memory.

The interruption happens while the provider holds the request open, so the
command is genuinely blocked in a transport call when it dies.
"""

from __future__ import annotations

import json
import time

import pytest
from e2e_harness import (
    TRANSCRIBE_MODULE,
    IsolatedRuntime,
    LoopbackProvider,
    ProbeStub,
    checkpoint_file,
    hard_kill_tree,
    is_pid_alive,
    read_checkpoint,
    read_products,
    write_config,
    write_wav,
)

pytestmark = pytest.mark.e2e_offline

WAIT_SECONDS = 30.0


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


def _wait_for(predicate, timeout: float = WAIT_SECONDS) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _start(runtime, provider, recording):
    config = write_config(runtime.root / "config.json", provider)
    return runtime.spawn(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
    )


def _finish(
    runtime, provider, recording, timeout: float = 120.0,
    config_override=None, env_extra=None,
):
    config = write_config(runtime.root / "config.json", provider, **(config_override or {}))
    return runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
        timeout=timeout,
        env_extra=env_extra,
    )


def test_d3_hard_kill_keeps_the_paragraphs_that_were_paid_for(runtime, provider, recording):
    """The command dies in the middle of the translation; the paid work stays."""
    provider.hang_on_translation(2)
    child = _start(runtime, provider, recording)

    assert _wait_for(lambda: len(provider.of_kind("translation")) >= 2), (
        provider.requests
    )
    survivors = hard_kill_tree(child.pid)
    child.wait(timeout=30)

    assert survivors == set(), survivors
    assert child.returncode != 0

    # The transcript was published before the translation started, so the cold
    # run does not have to pay for the transcription again.
    products = read_products(runtime.output, "meeting")
    assert "original" in products
    assert "段落数量: 4" in products["original"]

    # The first paragraph was paid for and is on disk in the ledger.
    rows = read_checkpoint(runtime.output, "meeting")
    assert len(rows) == 1, rows
    assert rows[0]["index"] == 0
    assert rows[0]["translation"].endswith("Revenue rose 30%.")
    assert checkpoint_file(runtime.output, "meeting").exists()


def test_d3_cold_recovery_pays_only_for_the_missing_paragraphs(runtime, provider, recording):
    """After the kill, the cold run requests the missing paragraphs only."""
    provider.hang_on_translation(2)
    child = _start(runtime, provider, recording)
    assert _wait_for(lambda: len(provider.of_kind("translation")) >= 2), provider.requests
    assert hard_kill_tree(child.pid) == set()
    child.wait(timeout=30)

    paid_before = provider.translation_sources()
    assert len(paid_before) == 2

    result = _finish(runtime, provider, recording)

    assert result.returncode == 0, (result.stdout, result.stderr)
    after = provider.translation_sources()
    # The killed run asked for the first two paragraphs; the cold run asks
    # only for the three that were not paid for, exactly once each.
    assert after[:2] == ["Revenue rose 30%.", "Net profit increased."]
    assert after[2:] == [
        "Net profit increased.",
        "Gross margin expanded.",
        "Guidance stayed strong.",
    ]
    assert after.count("Revenue rose 30%.") == 1
    # The transcript was reused, so the provider was not asked to transcribe.
    assert len(provider.of_kind("asr")) == 1

    products = read_products(runtime.output, "meeting")
    assert len(products) == 3
    assert "译文::Revenue rose 30%." in products["translated"]
    assert "译文::Guidance stayed strong." in products["translated"]
    # The ledger is dropped once every paragraph is paid for and published.
    assert not checkpoint_file(runtime.output, "meeting").exists()


def test_d3_a_failed_paragraph_is_retried_and_never_paid_for_twice(runtime, provider, recording):
    """One refused paragraph stays unpaid; the cold run pays for it once."""
    provider.fail_on_translation(2)
    result = _finish(runtime, provider, recording)

    assert result.returncode == 0, (result.stdout, result.stderr)
    products = read_products(runtime.output, "meeting")
    assert "[翻译失败 — 保留原文]" in products["translated"]
    # The three paragraphs that were paid for are on disk; the refused one is
    # not, so the ledger stays for the next run.
    rows = read_checkpoint(runtime.output, "meeting")
    assert sorted(row["index"] for row in rows) == [0, 2, 3]
    assert checkpoint_file(runtime.output, "meeting").exists()

    before = provider.translation_sources()
    recovery = _finish(runtime, provider, recording)

    assert recovery.returncode == 0, (recovery.stdout, recovery.stderr)
    after = provider.translation_sources()
    # Only the paragraph that was refused is asked for again.
    assert after[len(before):] == ["Net profit increased."]
    assert after.count("Revenue rose 30%.") == 1
    assert after.count("Gross margin expanded.") == 1

    products = read_products(runtime.output, "meeting")
    assert "[翻译失败 — 保留原文]" not in products["translated"]
    assert "译文::Net profit increased." in products["translated"]
    assert not checkpoint_file(runtime.output, "meeting").exists()


def test_d3_the_probe_timeout_is_a_structured_failure(runtime, provider, recording, tmp_path):
    """A probe that never answers is refused with a structured error."""
    stub = ProbeStub(tmp_path / "probe-stub", mode="hang")
    with stub:
        result = _finish(
            runtime, provider, recording, timeout=60.0,
            config_override={"ffprobe_timeout": 1},
            env_extra=stub.env_extras,
        )

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert provider.requests == []
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    journal = runtime.state / "logs" / "transcribe.jsonl"
    rows = [
        json.loads(line)
        for line in journal.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    errors = [row for row in rows if row.get("phase") == "error"]
    assert errors, rows
    assert any(row.get("error_type") == "AudioProcessError" for row in errors), errors
    refused = next(row for row in errors if row.get("error_type") == "AudioProcessError")
    assert (refused.get("process"), refused.get("process_step")) == ("ffprobe", "duration_probe")
    # The timed-out probe process was really spawned and reaped (0 orphan grandchildren).
    stub_pids = stub.recorded_pids()
    assert stub_pids, "expected ProbeStub to record its real OS PID"
    deadline = time.monotonic() + 5.0
    while any(is_pid_alive(pid) for pid in stub_pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert [pid for pid in stub_pids if is_pid_alive(pid)] == []
