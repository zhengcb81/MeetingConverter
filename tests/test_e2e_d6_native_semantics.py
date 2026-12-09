"""D6: native process and filesystem semantics, proven on the real chain.

The command must run headless (not one new visible console window), survive
output paths that carry ``#``, ``%``, spaces and unusual length, keep the
diagnostic journal consistent while two real processes write it at once,
and refuse to replace a directory that sits where a product belongs.
"""

from __future__ import annotations

import json

import pytest
from e2e_harness import (
    TRANSCRIBE_MODULE,
    IsolatedRuntime,
    LoopbackProvider,
    read_text_long,
    windows_long,
    write_config,
    write_wav,
)

from tools.anti_trick_gate_spec.fixtures import assert_no_new_console_windows

pytestmark = pytest.mark.e2e_offline


@pytest.fixture
def provider():
    with LoopbackProvider() as stub:
        yield stub


@pytest.fixture
def runtime(tmp_path):
    return IsolatedRuntime.create(tmp_path / "runtime")


def _run(runtime, provider, recording, output_dir, *, env_extra=None):
    config = write_config(runtime.root / "config.json", provider)
    return runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        output_dir,
        env_extra=env_extra,
    )


def test_d6_the_whole_chain_opens_no_visible_console_window(runtime, provider):
    """A full run through the real chain shows the user nothing new."""
    recording = write_wav(runtime.root / "input" / "meeting.wav")
    config = write_config(runtime.root / "config.json", provider)

    def run():
        return runtime.run(
            TRANSCRIBE_MODULE, recording, "--config", config, "--output", runtime.output
        )

    observed = assert_no_new_console_windows(run)
    result = observed["result"]
    assert result.returncode == 0, (result.stdout, result.stderr)
    if observed["checked"]:
        assert observed["new_visible_windows"] == 0, observed


def test_d6_output_paths_with_odd_characters_and_length(runtime, provider):
    """``#``, ``%``, spaces and a directory past the length cap all reach the disk."""
    odd_name = "会议 #1 100% 报告 (Q3)"
    recording = write_wav(runtime.root / "input" / f"{odd_name}.wav")
    plain_long_directory = (
        runtime.root
        / ("输出" + "长" * 60)
        / ("目录" + "长" * 60)
        / ("子层" + "长" * 60)
        / ("终点" + "长" * 60)
    )
    assert len(str(plain_long_directory)) > 260
    assert not str(plain_long_directory).startswith("\\\\?\\")
    long_directory = windows_long(plain_long_directory)
    long_directory.mkdir(parents=True, exist_ok=True)

    # Pass the plain >260-char path string to --output so transcribe_command's
    # windows_long_path(args.output) conversion is genuinely exercised.
    result = _run(runtime, provider, recording, str(plain_long_directory))

    assert result.returncode == 0, (result.stdout, result.stderr)
    # What the user sees is exactly the three products; the hidden ledger
    # directory may remain, but this recording's ledger is spent and gone.
    products = sorted(item.name for item in long_directory.iterdir() if not item.name.startswith("."))
    assert products == [
        f"{odd_name}_中英对照.txt",
        f"{odd_name}_原文.txt",
        f"{odd_name}_翻译.txt",
    ]
    assert not (long_directory / ".mc-translation" / f"{odd_name}.jsonl").exists()
    original = read_text_long(long_directory / f"{odd_name}_原文.txt")
    assert original.splitlines()[0] == f"音频文件: {odd_name}.wav"
    # The odd characters also survived the round trip through the provider.
    assert len(provider.of_kind("translation")) == 4


def test_d6_two_real_processes_share_the_journal_without_tearing(runtime, provider):
    """Concurrent commands leave a journal every reader can parse."""
    first = write_wav(runtime.root / "input" / "first.wav")
    second = write_wav(runtime.root / "input" / "second.wav")
    config = write_config(runtime.root / "config.json", provider)
    outputs = [runtime.root / "out-a", runtime.root / "out-b"]

    children = [
        runtime.spawn(
            TRANSCRIBE_MODULE, recording, "--config", config, "--output", output
        )
        for recording, output in ((first, outputs[0]), (second, outputs[1]))
    ]
    for child in children:
        stdout, stderr = child.communicate(timeout=180)
        assert child.returncode == 0, (stdout, stderr)

    journal = runtime.state / "logs" / "transcribe.jsonl"
    assert journal.exists()
    rows = []
    for line in journal.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))  # a torn line would raise here
    # Both commands really reported through the one journal.
    assert len(provider.of_kind("asr")) == 2
    started = [row for row in rows if row.get("phase") == "started"]
    assert len(started) >= 2, rows
    # No stray temporary files survived next to either product tree.
    for output in outputs:
        assert not list(output.glob("*.tmp"))
        assert not list(output.parent.glob(".meeting*.tmp"))


def test_d6_a_directory_in_the_product_seat_is_refused(runtime, provider):
    """A directory where the transcript belongs is refused, not replaced."""
    recording = write_wav(runtime.root / "input" / "meeting.wav")
    seat = runtime.output / "meeting_原文.txt"
    seat.mkdir(parents=True, exist_ok=True)
    (seat / "keep.txt").write_text("guard", encoding="utf-8")

    result = _run(runtime, provider, recording, runtime.output)

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert result.stdout == ""
    # The directory is intact: nothing replaced it, nothing leaked beside it.
    assert seat.is_dir()
    assert (seat / "keep.txt").read_text(encoding="utf-8") == "guard"
    assert not list(runtime.output.glob("*.tmp"))
