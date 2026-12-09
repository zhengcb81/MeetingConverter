"""D4: damaged upstream answers and damaged local state refuse cleanly.

Every scenario here hits one broken thing through a real boundary:

- the loopback sends headers and then really drops the stream, or lies
  about the Content-Length, or sends bytes that are not JSON;
- the recording is bad and the probe exits non-zero;
- the translation ledger on disk carries a torn line from a killed run and
  a line that was never valid JSON.

The command must answer each with a structured refusal, keep every
translation that was already paid for, and never put a second request on
the wire for the same broken exchange.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from e2e_harness import (
    TRANSCRIBE_MODULE,
    TRANSCRIPT_PARAGRAPHS,
    IsolatedRuntime,
    LoopbackProvider,
    ProbeStub,
    checkpoint_file,
    read_checkpoint,
    read_products,
    write_config,
    write_wav,
)

pytestmark = pytest.mark.e2e_offline

PLACEHOLDER = "[翻译失败 — 保留原文]"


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


def _run(runtime, provider, recording, *, env_extra=None, config_extra=None):
    config = write_config(runtime.root / "config.json", provider, **(config_extra or {}))
    return runtime.run(
        TRANSCRIBE_MODULE,
        recording,
        "--config",
        config,
        "--output",
        runtime.output,
        env_extra=env_extra,
    )


def _journal_errors(runtime) -> list:
    journal = runtime.state / "logs" / "transcribe.jsonl"
    if not journal.exists():
        return []
    rows = [
        json.loads(line)
        for line in journal.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [row for row in rows if row.get("phase") == "error"]


def test_d4_a_stream_that_drops_after_headers_is_a_structured_refusal(
    runtime, provider, recording
):
    """The provider sends 200 and vanishes: one request, one refusal."""
    provider.fault_on_translation(2, "drop_after_headers")
    result = _run(runtime, provider, recording)

    # The broken exchange was never retried: exactly one wire request for it.
    assert len(provider.of_kind("translation")) == 4, provider.requests
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stdout == ""

    # The paid paragraphs survived; only the broken one is a placeholder.
    products = read_products(runtime.output, "meeting")
    translated = products["translated"]
    assert translated.count(PLACEHOLDER) == 1
    assert "译文::Revenue rose 30%." in translated
    assert "译文::Gross margin expanded." in translated
    assert "译文::Guidance stayed strong." in translated
    # The refusal carries the structured, redacted category on stderr.
    assert "TranslationError" in result.stderr
    assert PLACEHOLDER not in result.stderr

    # The ledger keeps exactly the paragraphs that were paid for, so the
    # next run only has to ask for the broken one again.
    rows = read_checkpoint(runtime.output, "meeting")
    assert sorted(row["index"] for row in rows) == [0, 2, 3]
    errors = _journal_errors(runtime)
    assert any(row.get("stage") == "translate_paragraph" for row in errors), errors


def test_d4_a_content_length_that_lies_is_a_structured_refusal(runtime, provider, recording):
    """A truncated body is an incomplete read, not a translation."""
    provider.fault_on_translation(1, "truncated_content_length")
    result = _run(runtime, provider, recording)

    assert len(provider.of_kind("translation")) == 4
    assert result.returncode == 0, (result.stdout, result.stderr)
    products = read_products(runtime.output, "meeting")
    assert products["translated"].count(PLACEHOLDER) == 1
    assert "译文::Net profit increased." in products["translated"]
    errors = _journal_errors(runtime)
    refused = next(row for row in errors if row.get("stage") == "translate_paragraph")
    # The structured cause chain names the transport failure class.
    assert "IncompleteRead" in json.dumps(refused), refused


def test_d4_a_malformed_transcription_answer_never_repeats_the_post(
    runtime, provider, recording
):
    """An ASR answer that is not JSON fails once and never reposts."""
    provider.set_fault("malformed_json")
    result = _run(runtime, provider, recording)

    assert len(provider.of_kind("asr")) == 1, provider.requests
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert result.stdout == ""
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    errors = _journal_errors(runtime)
    assert any(row.get("error_type") == "EngineError" for row in errors), errors
    assert any(row.get("stage") == "mimo_request" for row in errors), errors


def test_d4_bad_audio_is_refused_by_a_failing_probe(runtime, provider, recording, tmp_path):
    """A probe that cannot read the recording refuses before any POST."""
    stub = ProbeStub(tmp_path / "probe-stub", mode="exit")
    with stub:
        result = _run(runtime, provider, recording, env_extra=stub.env_extras)

    assert provider.requests == []
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert not runtime.output.exists() or not list(runtime.output.glob("*.txt"))
    errors = _journal_errors(runtime)
    refused = next(row for row in errors if row.get("error_type") == "AudioProcessError")
    assert refused.get("process") == "ffprobe"
    assert "AudioProcessError" in result.stderr


def test_d4_a_torn_ledger_line_never_loses_the_paid_paragraph(runtime, provider, recording):
    """A killed run's torn line is skipped; the paid records still hold."""
    # A first run publishes the transcript only, so the cold run below
    # resumes from the ledger instead of paying for the probe again.
    first = _run(runtime, provider, recording, config_extra={"deepseek_api_key": ""})
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert len(provider.of_kind("asr")) == 1

    ledger = checkpoint_file(runtime.output, "meeting")
    paid = hashlib.sha256(TRANSCRIPT_PARAGRAPHS[0].encode("utf-8")).hexdigest()
    good = json.dumps(
        {"index": 0, "digest": paid, "translation": "译文::Revenue rose 30%."},
        ensure_ascii=False,
        sort_keys=True,
    )
    # What a killed run leaves behind: one whole record, one torn line and
    # one line that was never JSON at all.
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        good + "\n"
        + '{"index": 1, "digest": "abc", "transl'
        + "\nnot json at all\n"
        + good + "\n",
        encoding="utf-8",
    )

    result = _run(runtime, provider, recording)

    assert result.returncode == 0, (result.stdout, result.stderr)
    # The probe was not paid for again, and only the missing paragraphs
    # were requested.
    assert len(provider.of_kind("asr")) == 1
    sources = provider.translation_sources()
    assert sources == list(TRANSCRIPT_PARAGRAPHS[1:])

    products = read_products(runtime.output, "meeting")
    assert len(products) == 3
    # The translation from the ledger survived byte for byte.
    assert "译文::Revenue rose 30%." in products["translated"]
    assert "译文::Net profit increased." in products["translated"]
    assert products["translated"].count(PLACEHOLDER) == 0
    # Every paragraph is paid for and published: the ledger is gone.
    assert not ledger.exists()
