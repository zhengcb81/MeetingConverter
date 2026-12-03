"""MC-G01: ``--model`` / ``--compute-type`` must reach the Whisper engine owner.

Freezes the reproducible baseline difference and the corrected behavior:

* baseline (0cb9861f3): argparse hard-coded ``choices`` rejected
  ``--model large-v3-turbo`` / ``--compute-type int8_float16`` with exit 2 and
  zero engine calls.
* corrected: the CLI forwards every model/compute-type value to the engine
  owner; faster-whisper/CTranslate2 performs the capability verdict. Values the
  (stubbed) engine rejects surface as native diagnostics without faking a
  successful transcription.

All runs use the repository engine stub in a network-free child: zero model
downloads, zero transcription or translation spend, isolated per-test roots.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

OPTIONS_CHILD = r"""
import json
import socket
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

repo, root = Path(sys.argv[1]), Path(sys.argv[2])
stub_spec = json.loads(sys.argv[3])
options = sys.argv[4:]
sys.path.insert(0, str(repo / "src"))


def deny_network(*args, **kwargs):
    raise AssertionError("the MC-G01 options test must not use a real transport")


socket.socket.connect = deny_network
socket.socket.connect_ex = deny_network
socket.create_connection = deny_network
socket.getaddrinfo = deny_network

calls = []


class WhisperModel:
    '''Engine double: records final arguments, may reject like CT2 would.'''

    def __init__(self, model, *, device, compute_type):
        calls.append({"kind": "local_engine", "model": model,
                      "device": device, "compute_type": compute_type})
        if stub_spec.get("reject_model") == model:
            raise ValueError(f"Value error, model {model!r} is not a valid "
                             "CTranslate2 model or folder")
        if stub_spec.get("reject_compute") == compute_type:
            raise ValueError(f"Unsupported compute type: {compute_type}")

    def transcribe(self, *args, **kwargs):
        calls.append({"kind": "local_transcription"})
        segment = SimpleNamespace(start=0.0, end=1.0,
                                  text="Revenue rose during the quarter.")
        info = SimpleNamespace(language="en", language_probability=1.0,
                               duration=1.0)
        return [segment], info


sys.modules["faster_whisper"] = SimpleNamespace(WhisperModel=WhisperModel)

import meeting_converter.core.config as config  # noqa: E402
import meeting_converter.cli.transcribe_cli as transcribe_cli  # noqa: E402

config.runtime_root = lambda: root

with wave.open(str(root / "audio.wav"), "wb") as recording:
    recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
    recording.writeframes(b"\x00\x10" * 16000)
sys.argv = ["meeting-converter", str(root / "audio.wav"),
            "-o", str(root / "out"), *options]

exit_kind = None
try:
    main_result = transcribe_cli.main()
except SystemExit as exc:
    exit_kind = "SystemExit"
    code = exc.code
    exit_code = 0 if code is None else (code if isinstance(code, int) else 1)
else:
    exit_kind = "returned"
    exit_code = main_result if isinstance(main_result, int) else 0

(root / "result.json").write_text(json.dumps(
    {"exit_code": exit_code, "exit_kind": exit_kind, "calls": calls},
    ensure_ascii=False), encoding="utf-8")
raise SystemExit(exit_code)
"""


def _run_options_child(tmp_path: Path, *options: str, config: dict | None = None,
                       stub_spec: dict | None = None) -> tuple[subprocess.CompletedProcess, dict]:
    if config is not None:
        (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP")
           if key in os.environ}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               RESEARCH_FEEDBACK_DIR=str(tmp_path / "feedback"),
               RESEARCH_FEEDBACK_STATE_ROOT=str(tmp_path / "state"))
    process = subprocess.run(
        [sys.executable, "-B", "-c", OPTIONS_CHILD, str(REPO), str(tmp_path),
         json.dumps(stub_spec or {}), *options],
        cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=30,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    result = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    return process, result


def _engine_calls(result: dict) -> list[dict]:
    return [call for call in result["calls"] if call["kind"] == "local_engine"]


def _journal_rows(tmp_path: Path) -> list[dict]:
    rows = []
    for journal in (tmp_path / "feedback").glob("*.jsonl"):
        rows.extend(json.loads(line) for line in
                    journal.read_text(encoding="utf-8").splitlines())
    for journal in (tmp_path / "state").rglob("*.jsonl"):
        rows.extend(json.loads(line) for line in
                    journal.read_text(encoding="utf-8").splitlines())
    return rows


# --- 旧版基线差异（MC-G01 REMOVE）：新模型名/新计算类型曾被 argparse 硬编码拒绝 ---
# 旧版证据（0cb9861f3）：exit 2、stderr "invalid choice: 'large-v3-turbo'"、引擎调用 0 次。


def test_large_v3_turbo_int8_float16_reach_the_engine_owner(tmp_path):
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "large-v3-turbo", "--compute-type", "int8_float16",
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result) == [
        {"kind": "local_engine", "model": "large-v3-turbo",
         "device": "cpu", "compute_type": "int8_float16"},
    ]
    transcript = (tmp_path / "out" / "audio_原文.txt").read_text(encoding="utf-8")
    assert "Revenue rose during the quarter." in transcript


def test_distil_large_v3_and_compute_auto_reach_the_engine_owner(tmp_path):
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "distil-large-v3", "--compute-type", "auto",
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0] == {
        "kind": "local_engine", "model": "distil-large-v3",
        "device": "cpu", "compute_type": "auto",
    }


def test_local_model_directory_reaches_the_engine_owner(tmp_path):
    model_dir = tmp_path / "models" / "large-v3-turbo-ct2"
    model_dir.mkdir(parents=True)
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", str(model_dir), "--compute-type", "int8_float16",
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0]["model"] == str(model_dir)


def test_original_choice_values_still_accepted(tmp_path):
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "tiny", "--device", "cuda", "--compute-type", "float32",
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0] == {
        "kind": "local_engine", "model": "tiny",
        "device": "cuda", "compute_type": "float32",
    }


def test_absent_flags_still_use_the_packaged_defaults(tmp_path):
    _, result = _run_options_child(tmp_path, "--engine", "whisper", "--no-translate")
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0] == {
        "kind": "local_engine", "model": "small",
        "device": "cpu", "compute_type": "int8",
    }


def test_cli_flags_override_the_configured_defaults(tmp_path):
    config = {"whisper_model": "medium", "whisper_device": "cpu",
              "whisper_compute_type": "int8"}
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "large-v3-turbo", "--compute-type", "int8_float16",
        config=config,
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0]["model"] == "large-v3-turbo"
    assert _engine_calls(result)[0]["compute_type"] == "int8_float16"


def test_cli_partial_override_falls_back_to_configured_values(tmp_path):
    config = {"whisper_model": "medium", "whisper_device": "cpu",
              "whisper_compute_type": "int8_float16"}
    _, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "large-v3-turbo",
        config=config,
    )
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0] == {
        "kind": "local_engine", "model": "large-v3-turbo",
        "device": "cpu", "compute_type": "int8_float16",
    }


def test_config_file_alone_can_select_new_model_and_compute_type(tmp_path):
    config = {"whisper_model": "large-v3-turbo", "whisper_compute_type": "int8_float16"}
    _, result = _run_options_child(tmp_path, "--engine", "whisper", "--no-translate",
                                   config=config)
    assert result["exit_code"] == 0, result
    assert _engine_calls(result)[0] == {
        "kind": "local_engine", "model": "large-v3-turbo",
        "device": "cpu", "compute_type": "int8_float16",
    }


# --- 守门未越界：本卡只放开 --model/--compute-type，其余 argparse 门禁原样保留 ---


def test_invalid_device_value_is_still_rejected_by_argparse(tmp_path):
    process, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--device", "tpu",
    )
    assert result["exit_code"] == 2, (result, process.stderr)
    assert result["exit_kind"] == "SystemExit"
    assert _engine_calls(result) == []
    assert "invalid choice: 'tpu'" in process.stderr


# --- 失败反例：引擎确实不支持的值必须得到原生诊断，绝不假装转写成功 ---


def test_engine_rejected_compute_type_surfaces_native_diagnostic(tmp_path):
    process, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "large-v3-turbo", "--compute-type", "float64",
        stub_spec={"reject_compute": "float64"},
    )
    assert result["exit_code"] == 1, (result, process.stderr)
    attempted = _engine_calls(result)
    assert attempted == [{
        "kind": "local_engine", "model": "large-v3-turbo",
        "device": "cpu", "compute_type": "float64",
    }]
    # 原生诊断可见：stderr 报告引擎初始化失败的异常类别，诊断日志可读回该反例。
    assert "ValueError" in process.stderr
    rows = _journal_rows(tmp_path)
    assert any(row.get("stage") == "engine_init"
               and row.get("error_type") == "ValueError" for row in rows), rows
    assert not (tmp_path / "out" / "audio_原文.txt").exists()


def test_engine_rejected_model_surfaces_native_diagnostic(tmp_path):
    process, result = _run_options_child(
        tmp_path, "--engine", "whisper", "--no-translate",
        "--model", "definitely-not-a-real-model",
        stub_spec={"reject_model": "definitely-not-a-real-model"},
    )
    assert result["exit_code"] == 1, (result, process.stderr)
    assert _engine_calls(result)[0]["model"] == "definitely-not-a-real-model"
    assert "ValueError" in process.stderr
    rows = _journal_rows(tmp_path)
    assert any(row.get("stage") == "engine_init"
               and row.get("error_type") == "ValueError" for row in rows), rows
    assert not (tmp_path / "out" / "audio_原文.txt").exists()
