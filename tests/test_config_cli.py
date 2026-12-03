"""Use the actual config reader, CLI, engines and output in a network-free child."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import wave
from pathlib import Path
from typing import Union

import pytest

REPO = Path(__file__).resolve().parents[1]
MIMO_DEFAULT = "https://api.xiaomimimo.com/v1/chat/completions"
TOKEN_PLAN = "https://token-plan-cn.xiaomimimo.com/v1/chat/completions"
DEEPSEEK_DEFAULT = "https://api.deepseek.com/v1/chat/completions"

CLI_CHILD = r"""
import base64
import builtins
import json
import socket
import sys
import urllib.request
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

repo, root = Path(sys.argv[1]), Path(sys.argv[2])
options = sys.argv[3:]
sys.path.insert(0, str(repo / "src"))

def deny_network(*args, **kwargs):
    raise AssertionError("the configuration test cannot use a real transport")

socket.socket.connect = deny_network
socket.socket.connect_ex = deny_network
socket.create_connection = deny_network
socket.getaddrinfo = deny_network

called = []
speech_inputs = []

def fake_urlopen(request, *, timeout):
    body = json.loads(request.data)
    model = body["model"]
    speech = "asr_options" in body
    called.append({"kind": "speech" if speech else "translation",
                   "endpoint": request.full_url, "model": model, "timeout": timeout})
    if speech:
        data = body["messages"][0]["content"][0]["input_audio"]["data"]
        mime, encoded = data.split(",", 1)
        speech_inputs.append([mime, base64.b64decode(encoded)[:3].hex()])
    assert request.method == "POST"
    content = "Revenue rose during the quarter." if speech else "本季度营收增长。"
    return BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8"))

urllib.request.urlopen = fake_urlopen

class WhisperModel:
    def __init__(self, model, *, device, compute_type):
        called.append({"kind": "local_engine", "model": model,
                       "device": device, "compute_type": compute_type})

    def transcribe(self, audio, **kwargs):
        assert audio.size == 16000 and audio.dtype.name == "float32"
        called.append({"kind": "local_transcription", "language": kwargs["language"]})
        segments = [
            SimpleNamespace(start=0.0, end=0.4, text="Revenue rose"),
            SimpleNamespace(start=0.4, end=1.0, text="during the quarter."),
        ]
        info = SimpleNamespace(language="en", language_probability=1.0, duration=1.0)
        return segments, info

sys.modules["faster_whisper"] = SimpleNamespace(WhisperModel=WhisperModel)

import meeting_converter.core.config as config
import meeting_converter.translation.translator as translator
from meeting_converter.audio import audio_utils
import meeting_converter.cli.transcribe_command as transcribe

# The standard implicit file lookup uses only the owned test directory for
# both the historical module and the configuration owner it moves to.
config.runtime_root = lambda: root
probe_timeouts = []

native_probe = audio_utils._probe_audio

def probe_duration(path, *, timeout, stage):
    probe_timeouts.append(timeout)
    return native_probe(path, timeout=timeout, stage=stage)

audio_utils._probe_audio = probe_duration
raw_open = builtins.open
config_path = root / "config.json"
open_count = 0

def track_open(path, *args, **kwargs):
    global open_count
    if isinstance(path, (str, Path)) and Path(path) == config_path:
        open_count += 1
    return raw_open(path, *args, **kwargs)

builtins.open = track_open
sys.argv = ["transcribe.py", str(root / "audio.wav"), "-o", str(root / "out"), *options]
exit_code = transcribe.main()
cli_opens = open_count
builtins.open = raw_open
typed_endpoint = typed_error = None
if exit_code == 0 and "--no-translate" not in options:
    try:
        typed_endpoint = config.Config.load().mimo_base_url
    except (json.JSONDecodeError, config.ConfigError) as error:
        typed_error = type(error).__name__
(root / "result.json").write_text(json.dumps({
    "calls": called, "speech_inputs": speech_inputs, "config_opens": cli_opens, "probe_timeouts": probe_timeouts,
    "typed_endpoint": typed_endpoint, "typed_error": typed_error,
}), encoding="utf-8")
raise SystemExit(exit_code)
"""


def _run_cli(root: Path, config: Union[dict, str], *options: str, expected_code=0, media_bytes=None) -> dict:
    config_text = config if isinstance(config, str) else json.dumps(config)
    (root / "config.json").write_text(config_text, encoding="utf-8")
    source = root / "audio.wav"
    if media_bytes is None:
        with wave.open(str(source), "wb") as sample:
            sample.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            sample.writeframes(b"\x00\x10" * 16000)
    else:
        source.write_bytes(media_bytes)
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP")
           if key in os.environ}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               RESEARCH_FEEDBACK_DIR=str(root / "feedback"),
               RESEARCH_FEEDBACK_STATE_ROOT=str(root / "state"))
    process = subprocess.run(
        [sys.executable, "-B", "-c", CLI_CHILD, str(REPO), str(root), *options],
        cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=20,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert process.returncode == expected_code, (process.stdout, process.stderr)
    result = json.loads((root / "result.json").read_text(encoding="utf-8"))
    assert result["config_opens"] == 1
    if expected_code == 0:
        original = (root / "out/audio_原文.txt").read_text(encoding="utf-8").strip().splitlines()
        assert original[0] == "音频文件: audio.wav"
        body = original[original.index("=" * 60) + 1:]
        assert "".join("".join(body).split()) == "Revenueroseduringthequarter."
    return result


@pytest.mark.parametrize("explicit_url", [None, TOKEN_PLAN, "https://mimo.invalid/custom/asr"])
def test_cli_engine_and_typed_load_agree_on_the_same_config(tmp_path, explicit_url):
    config = {"mimo_api_key": "fake-mimo-key", "deepseek_api_key": "fake-deepseek-key"}
    translation_url = DEEPSEEK_DEFAULT
    translation_model = "deepseek-v4-flash"
    timeout = 120
    if explicit_url is not None:
        config.update(mimo_base_url=explicit_url, deepseek_base_url="https://translation.invalid",
                      deepseek_model="fixture-explicit-model", translate_api_timeout=17,
                      ffprobe_timeout=11)
        translation_url = "https://translation.invalid/v1/chat/completions"
        translation_model = "fixture-explicit-model"
        timeout = 17
    outcome = _run_cli(tmp_path, config, "--engine", "mimo", "--language", "en")
    expected_mimo = explicit_url or MIMO_DEFAULT
    assert outcome["calls"] == [
        {"kind": "speech", "endpoint": expected_mimo, "model": "mimo-v2.5-asr", "timeout": 300},
        {"kind": "translation", "endpoint": translation_url,
         "model": translation_model, "timeout": timeout},
    ]
    assert outcome["typed_endpoint"] == expected_mimo
    assert outcome["probe_timeouts"] == [config.get("ffprobe_timeout", 30)]
    translated = (tmp_path / "out/audio_翻译.txt").read_text(encoding="utf-8").strip().splitlines()
    assert translated[-1] == "本季度营收增长。"
    assert (tmp_path / "out/audio_中英对照.txt").is_file()


def test_cli_explicit_parameters_override_the_config(tmp_path):
    config = {
        "transcription_engine": "mimo",
        "whisper_model": "medium",
        "whisper_device": "cpu",
        "whisper_compute_type": "int8",
        "language": "zh",
        "deepseek_api_key": "YOUR_API_KEY_HERE",
    }
    outcome = _run_cli(
        tmp_path, config, "--engine", "whisper", "--model", "tiny", "--device", "cuda",
        "--compute-type", "float16", "--language", "en", "--no-translate",
    )
    assert outcome["calls"] == [
        {"kind": "local_engine", "model": "tiny", "device": "cuda", "compute_type": "float16"},
        {"kind": "local_transcription", "language": "en"},
    ]
    assert {f.name for f in (tmp_path / "out").iterdir()} == {"audio_原文.txt"}


def test_cli_without_engine_flags_uses_the_config(tmp_path):
    config = {
        "transcription_engine": "whisper",
        "mimo_api_key": "synthetic-mimo-key",
        "whisper_model": "medium",
        "whisper_device": "cuda",
        "whisper_compute_type": "float16",
        "language": "en",
    }
    outcome = _run_cli(tmp_path, config, "--no-translate")
    assert outcome["calls"] == [
        {"kind": "local_engine", "model": "medium", "device": "cuda", "compute_type": "float16"},
        {"kind": "local_transcription", "language": "en"},
    ]


def test_explicit_auto_still_prefers_mimo(tmp_path):
    config = {"transcription_engine": "whisper", "mimo_api_key": "synthetic-mimo-key"}
    outcome = _run_cli(tmp_path, config, "--engine", "auto", "--no-translate")
    assert len(outcome["calls"]) == 1
    assert outcome["calls"][0]["kind"] == "speech"


def test_short_paragraphs_with_whisper_ignore_unused_provider_settings(tmp_path):
    result = _run_cli(
        tmp_path, {"paragraph_max_chars": 50, "deepseek_api_key": "YOUR_API_KEY_HERE",
                   "mimo_base_url": "unused", "ffprobe_timeout": 0},
        "--engine", "whisper", "--no-translate", "--language", "en",
    )
    assert [call["kind"] for call in result["calls"]] == ["local_engine", "local_transcription"]


def test_bad_translation_setting_does_not_discard_transcription_settings(tmp_path):
    config = {
        "transcription_engine": "whisper",
        "whisper_model": "medium",
        "deepseek_api_key": "synthetic-translation-key",
        "translate_max_retries": True,
    }
    result = _run_cli(tmp_path, config, "--language", "en")
    assert result["typed_error"] == "ConfigError"
    assert result["calls"] == [
        {"kind": "local_engine", "model": "medium", "device": "cpu", "compute_type": "int8"},
        {"kind": "local_transcription", "language": "en"},
    ]
    assert {f.name for f in (tmp_path / "out").iterdir()} == {"audio_原文.txt"}


def test_legacy_config_loader_is_the_owner_export(tmp_path):
    from meeting_converter.core.config import load_config
    from meeting_converter.translation.translator import load_config as legacy_load

    path = tmp_path / "custom.json"
    value = {"caller_note": "preserve unknown raw keys"}
    path.write_text(json.dumps(value), encoding="utf-8")
    assert legacy_load is load_config and legacy_load(str(path)) == value
    assert load_config.__module__ == "meeting_converter.core.config"



@pytest.mark.parametrize(("config", "error_type"), [
    ("{", "JSONDecodeError"),
    ("null", "ConfigError"),
    ([], "ConfigError"),
    ({"paragraph_max_chars": 0}, "ConfigError"),
])
def test_invalid_config_rejects_before_work(tmp_path, config, error_type):
    result = _run_cli(
        tmp_path, config, "--engine", "whisper", "--language", "en", expected_code=1
    )
    assert result["calls"] == []
    assert not (tmp_path / "out").exists()

    details, = (tmp_path / "feedback").glob("*.details.jsonl")
    rows = [json.loads(line) for line in details.read_text(encoding="utf-8").splitlines()]
    started, = [row for row in rows if row.get("phase") == "startup"]
    assert started["stage"] == "config"
    assert started["exit_code"] == 1
    assert started["invocations"] == {"engine_started": False, "translation_attempted": False}
    assert started["errors"][0]["error_type"] == error_type


def test_cli_records_media_decoder_failure_without_invoking_model(tmp_path):
    outcome = _run_cli(
        tmp_path, {}, "--engine", "whisper", "--no-translate", "--language", "en",
        expected_code=1, media_bytes=b"This is an ordinary text note.",
    )
    assert [call["kind"] for call in outcome["calls"]] == ["local_engine"]
    assert (tmp_path / "audio.wav").read_bytes() == b"This is an ordinary text note."
    assert not list((tmp_path / "out").glob("*.txt"))
    details, = (tmp_path / "feedback").glob("*.details.jsonl")
    finished = next(entry for entry in map(json.loads, details.read_text(encoding="utf-8").splitlines())
                    if entry.get("phase") == "finished")
    recorded, = [error for error in finished["errors"] if error.get("error_type") == "AudioProcessError"]
    assert (recorded["process"], recorded["process_step"]) == ("pyav", "prepare_media")


@pytest.mark.parametrize(("engine", "container"), [("mimo", "w64"), ("whisper", "wv")])
def test_cli_reads_a_self_contained_recording_by_content(tmp_path, engine, container):
    waveform = tmp_path / "tone.wav"
    with wave.open(str(waveform), "wb") as source:
        source.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        source.writeframes(bytes(32000))
    media = tmp_path / "capture"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(waveform), "-f", container, str(media)],
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    original = media.read_bytes()
    result = _run_cli(tmp_path, {"mimo_api_key": "offline", "paragraph_max_chars": 50},
                      "--engine", engine, "--language", "en", "--no-translate", media_bytes=original)
    if engine == "mimo":
        assert result["speech_inputs"] == [["data:audio/mpeg;base64", b"ID3".hex()]]
    else:
        assert [call["kind"] for call in result["calls"]] == ["local_engine", "local_transcription"]
    assert (tmp_path / "audio.wav").read_bytes() == original


@pytest.mark.parametrize("engine", ["mimo", "whisper"])
def test_cli_only_reads_the_selected_recording(tmp_path, engine):
    other = tmp_path / "second.wav"
    with wave.open(str(other), "wb") as source:
        source.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        source.writeframes(bytes(32000))
    playlist = b"ffconcat version 1.0\nfile 'second.wav'\n"
    result = _run_cli(tmp_path, {"mimo_api_key": "offline"}, "--engine", engine, "--no-translate",
                      expected_code=1, media_bytes=playlist)
    assert [call["kind"] for call in result["calls"]] == (["local_engine"] if engine == "whisper" else [])
    assert not list((tmp_path / "out").glob("*.txt"))


@pytest.mark.parametrize("engine", ["mimo", "whisper"])
def test_cli_uses_the_requested_short_paragraphs_in_the_output(tmp_path, engine):
    _run_cli(tmp_path, {"mimo_api_key": "offline", "paragraph_max_chars": 20},
             "--engine", engine, "--language", "en", "--no-translate")
    original = (tmp_path / "out/audio_原文.txt").read_text(encoding="utf-8")
    body = original.split("=" * 60 + "\n\n", 1)[1]
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    assert len(paragraphs) > 1
    assert all(len(p) <= 20 for p in paragraphs)
    if engine == "whisper":
        assert paragraphs == ["Revenue rose", "during the quarter."]
