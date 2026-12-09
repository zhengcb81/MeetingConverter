"""D1: the main chain runs forward for real, end to end, offline.

The command under test is the real console entry point in a real child
process. The provider is a real socket on ``127.0.0.1:0``. The recording is
a real WAV that the native probe measures. What is asserted is the exact
wire protocol the command speaks and the exact bytes of the three products
it publishes.
"""

from __future__ import annotations

import base64
import json

import pytest
from e2e_harness import (
    COMPANY_MODULE,
    PARAGRAPH_MAX_CHARS,
    TRANSCRIBE_MODULE,
    TRANSCRIPT_PARAGRAPHS,
    IsolatedRuntime,
    LoopbackProvider,
    read_products,
    visible_entries,
    write_config,
    write_wav,
)

pytestmark = pytest.mark.e2e_offline

SEPARATOR = "=" * 60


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


def _transcribe(runtime, provider, recording, *extra, config_extra=None):
    config = write_config(
        runtime.root / "config.json", provider, **(config_extra or {})
    )
    return runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
        *extra,
    )


def test_d1_main_chain_produces_the_three_products_and_the_exact_requests(
    runtime, provider, recording
):
    """One run: probe, transcribe, translate, publish. Nothing is faked."""
    result = _transcribe(runtime, provider, recording)

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stdout == ""

    asr = provider.of_kind("asr")
    assert len(asr) == 1, provider.requests
    assert asr[0].path == "/asr"
    assert asr[0].headers["api-key"] == provider_key("asr")
    speech = json.loads(asr[0].body.decode("utf-8"))
    assert speech["model"] == "mimo-v2.5-asr"
    assert speech["asr_options"] == {"language": "en"}
    payload = speech["messages"][0]["content"][0]["input_audio"]["data"]
    assert payload.startswith("data:audio/wav;base64,")
    assert base64.b64decode(payload.split(",", 1)[1]) == recording.read_bytes()

    translations = provider.of_kind("translation")
    assert len(translations) == 4, provider.requests
    assert [item.path for item in translations] == ["/deepseek/v1/chat/completions"] * 4
    assert [item.source for item in translations] == list(TRANSCRIPT_PARAGRAPHS)
    assert translations[0].headers["authorization"] == f"Bearer {provider_key('translation')}"
    ask = json.loads(translations[0].body.decode("utf-8"))
    assert ask["model"] == "offline-loopback-model"
    assert ask["messages"][0]["role"] == "system"
    assert ask["messages"][1]["content"].endswith("【待翻译内容】\nRevenue rose 30%.")
    assert ask["max_tokens"] == 4096
    assert ask["temperature"] == 0.3

    products = read_products(runtime.output, "meeting")
    assert sorted(products) == ["bilingual", "original", "translated"]

    original = products["original"]
    lines = original.splitlines()
    assert lines[0] == "音频文件: meeting.wav"
    assert lines[1] == "检测语言: en (100.0%)"
    assert lines[2] == "音频时长: 00:00:01"
    assert lines[3] == "段落数量: 4"
    assert lines[4].startswith("转写时间: ") and lines[4].endswith("秒")
    assert lines[5] == SEPARATOR
    body = original.split(SEPARATOR + "\n\n", 1)[1]
    assert [block for block in body.split("\n\n") if block.strip()] == list(
        TRANSCRIPT_PARAGRAPHS
    )

    translated = products["translated"]
    translated_lines = translated.splitlines()
    assert translated_lines[0] == "音频文件: meeting.wav"
    assert translated_lines[1] == "翻译引擎: DeepSeek (offline-loopback-model)"
    assert translated_lines[2] == "公司背景: "
    assert translated_lines[3] == SEPARATOR
    translated_body = translated.split(SEPARATOR + "\n\n", 1)[1]
    assert [
        block for block in translated_body.split("\n\n") if block.strip()
    ] == [f"译文::{paragraph}" for paragraph in TRANSCRIPT_PARAGRAPHS]

    bilingual = products["bilingual"]
    bilingual_lines = bilingual.splitlines()
    assert bilingual_lines[0] == "音频文件: meeting.wav"
    assert bilingual_lines[1] == "翻译引擎: DeepSeek (offline-loopback-model)"
    assert bilingual_lines[2] == "公司背景: "
    assert bilingual_lines[3] == SEPARATOR
    assert bilingual.count("【原文】") == 4
    assert bilingual.count("【中文】") == 4
    assert bilingual.count("- " * 30) == 4

    # The ledger is dropped once every paragraph is paid for and published.
    assert visible_entries(runtime.output) == [
        "meeting_中英对照.txt",
        "meeting_原文.txt",
        "meeting_翻译.txt",
    ]


def provider_key(purpose: str) -> str:
    from e2e_harness import synthetic_key

    return synthetic_key(purpose)


def test_d1_command_line_arguments_win_over_the_configuration(runtime, provider, recording):
    """A flag on the command line beats the same setting in the file."""
    result = _transcribe(
        runtime,
        provider,
        recording,
        "--language",
        "zh",
        config_extra={"language": "en"},
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    speech = json.loads(provider.of_kind("asr")[0].body.decode("utf-8"))
    assert speech["asr_options"] == {"language": "zh"}
    products = read_products(runtime.output, "meeting")
    assert products["original"].splitlines()[1] == "检测语言: zh (100.0%)"


def test_d1_company_manager_entry_feeds_the_translation_request(runtime, provider):
    """The management entry writes the catalog the main chain then reads."""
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
    )
    assert added.returncode == 0, (added.stdout, added.stderr)
    assert (runtime.root / "companies.yaml").exists()

    corrected = runtime.run(
        COMPANY_MODULE,
        "correct",
        "示例公司",
        "--from",
        "Revenue",
        "--to",
        "收入",
    )
    assert corrected.returncode == 0, (corrected.stdout, corrected.stderr)

    recording = write_wav(runtime.root / "input" / "示例公司20260101.wav")
    result = _transcribe(runtime, provider, recording)

    assert result.returncode == 0, (result.stdout, result.stderr)
    ask = json.loads(provider.of_kind("translation")[0].body.decode("utf-8"))
    assert "【公司背景】" in ask["messages"][1]["content"]
    assert "公司: 示例公司 (Example Co)" in ask["messages"][1]["content"]

    products = read_products(runtime.output, "示例公司20260101")
    assert products["translated"].splitlines()[2] == "公司背景: 公司: 示例公司 (Example Co)"
    # The correction rule of the catalog is applied to the paid translation.
    assert "译文::收入 rose 30%." in products["translated"]


def test_d1_paragraph_budget_is_the_configured_one(runtime, provider, recording):
    """The paragraph budget comes from the file and shapes the paragraphs."""
    result = _transcribe(
        runtime, provider, recording, config_extra={"paragraph_max_chars": PARAGRAPH_MAX_CHARS}
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert len(provider.of_kind("translation")) == len(TRANSCRIPT_PARAGRAPHS)
    products = read_products(runtime.output, "meeting")
    assert "段落数量: 4" in products["original"]
