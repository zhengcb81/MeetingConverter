"""MiMoEngine 单元测试。"""

from __future__ import annotations

import base64
import json
import subprocess
import wave
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock

import pytest

from meeting_converter.audio.audio_utils import AudioProbe
from meeting_converter.core.exceptions import AudioProcessError, EngineError
from meeting_converter.engines.base import TranscriptionResult
from meeting_converter.engines.mimo import MiMoEngine

#: 只用于离线替身的合成密钥：本仓任何用例都不拿它访问真实服务。
OFFLINE_KEY = "offline-key"


class TestMiMoInit:
    def test_requires_api_key(self):
        with pytest.raises(ValueError, match="API key"):
            MiMoEngine(api_key="")

    def test_default_base_url(self):
        eng = MiMoEngine(api_key="key")
        assert "xiaomimimo.com" in eng._base_url

    def test_custom_base_url(self):
        eng = MiMoEngine(api_key="key", base_url="https://custom.example.com")
        assert eng._base_url == "https://custom.example.com"


class TestEncodeAudio:
    def test_wav_data_url(self, tmp_path):
        f = tmp_path / "a.wav"
        f.write_bytes(b"RIFFdata")
        eng = MiMoEngine(api_key="key")
        result = eng._encode_audio(f, "wav")
        assert result.startswith("data:audio/wav;base64,")
        b64_part = result.split(",", 1)[1]
        assert base64.b64decode(b64_part) == b"RIFFdata"

    def test_mp3_data_url(self, tmp_path):
        f = tmp_path / "a.mp3"
        f.write_bytes(b"ID3data")
        eng = MiMoEngine(api_key="key")
        result = eng._encode_audio(f, "mp3")
        assert result.startswith("data:audio/mpeg;base64,")


class TestBuildPayload:
    def test_structure(self):
        eng = MiMoEngine(api_key="key")
        payload = eng._build_payload("data:audio/wav;base64,abc", "zh")
        assert payload["model"] == "mimo-v2.5-asr"
        msg = payload["messages"][0]
        assert msg["role"] == "user"
        content = msg["content"][0]
        assert content["type"] == "input_audio"
        assert content["input_audio"]["data"] == "data:audio/wav;base64,abc"
        assert payload["asr_options"]["language"] == "zh"

    def test_auto_language(self):
        eng = MiMoEngine(api_key="key")
        payload = eng._build_payload("data", None)
        assert payload["asr_options"]["language"] == "auto"

    def test_auto_language_explicit(self):
        eng = MiMoEngine(api_key="key")
        payload = eng._build_payload("data", "auto")
        assert payload["asr_options"]["language"] == "auto"


class TestCallApi:
    def test_returns_content(self, mocker, tmp_path):
        eng = MiMoEngine(api_key="key", base_url="https://api.example.com")
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "识别结果文本"}}]}
        ).encode("utf-8")
        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_resp)
        mock_ctx.__exit__ = MagicMock(return_value=False)
        mocker.patch("meeting_converter.engines.mimo.urllib.request.urlopen", return_value=mock_ctx)
        result = eng._call_api("data:audio/wav;base64,abc", "zh")
        assert result == "识别结果文本"

    def test_api_key_header(self, mocker):
        eng = MiMoEngine(api_key="my-secret-key")
        mock_req = mocker.patch("meeting_converter.engines.mimo.urllib.request.Request")
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "x"}}]}
        ).encode("utf-8")
        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_resp)
        mock_ctx.__exit__ = MagicMock(return_value=False)
        mocker.patch("meeting_converter.engines.mimo.urllib.request.urlopen", return_value=mock_ctx)
        eng._call_api("data", None)
        headers = mock_req.call_args[1]["headers"]
        assert headers["api-key"] == "my-secret-key"
        assert "Bearer" not in headers.get("api-key", "")


class TestTranscribe:
    @pytest.fixture
    def audio_file(self, tmp_path):
        f = tmp_path / "meeting.mp3"
        f.write_bytes(b"\x00" * 1024)
        return f

    def test_invalid_media_never_reaches_provider(self, tmp_path, mocker):
        source = tmp_path / "invalid.m4a"
        source.write_bytes(b"this is not audio")
        engine = MiMoEngine(api_key="fake-key")
        call = mocker.patch.object(engine, "_call_api")
        with pytest.raises(AudioProcessError) as caught:
            engine.transcribe(str(source))
        assert caught.value.stage == "prepare_media"
        assert caught.value.process == "ffprobe"
        assert caught.value.returncode not in (None, 0)
        call.assert_not_called()
        assert source.read_bytes() == b"this is not audio"

    @pytest.mark.parametrize(("container", "submitted_suffix", "fail_at_provider"), [
        (".m4a", ".m4a", False), (".mkv", ".mkv", True),
        (".m4a", ".mp3", False), (".mkv", ".recording", False), (".mp2", ".mp3", False),
    ])
    def test_converts_actual_local_media_and_cleans_its_copy(
        self, tmp_path, mocker, container, submitted_suffix, fail_at_provider
    ):
        waveform = tmp_path / "capture.wav"
        with wave.open(str(waveform), "wb") as recording:
            recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            recording.writeframes(b"\0\0" * 8000)
        source = waveform.with_suffix(container)
        codec = "mp2" if container == ".mp2" else "aac"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", str(waveform), "-c:a", codec, str(source)],
            stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if submitted_suffix != container:
            submitted = source.with_suffix(submitted_suffix)
            source.rename(submitted)
            source = submitted
        original = source.read_bytes()
        engine = MiMoEngine(api_key="fake-key")
        encode = mocker.spy(engine, "_encode_audio")

        def offline_response(data, language):
            assert language == "en"
            prefix, encoded = data.split(",", 1)
            assert prefix == "data:audio/mpeg;base64"
            audio = base64.b64decode(encoded)
            assert audio.startswith(b"ID3") and audio != original
            if fail_at_provider:
                raise EngineError("offline provider failure")
            return "Quarterly update."

        provider = mocker.patch.object(engine, "_call_api", side_effect=offline_response)
        if fail_at_provider:
            with pytest.raises(EngineError, match="offline provider failure"):
                engine.transcribe(str(source), language="en")
        else:
            result = engine.transcribe(str(source), language="en")
            assert result.duration >= 0.5
            assert [segment.text for segment in result.segments] == ["Quarterly update."]
        provider.assert_called_once()
        converted = Path(encode.call_args.args[0])
        assert converted != source and converted.suffix == ".mp3"
        assert not converted.exists() and not converted.parent.exists()
        assert source.read_bytes() == original

    def test_native_audio_keeps_its_bytes_even_with_an_unknown_suffix(self, tmp_path, mocker):
        source = tmp_path / "recording.data"
        with wave.open(str(source), "wb") as recording:
            recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            recording.writeframes(b"\x00\x10" * 8000)
        original = source.read_bytes()
        engine = MiMoEngine(api_key="offline-key")
        provider = mocker.patch.object(engine, "_call_api", return_value="Local verification.")
        engine.transcribe(str(source))
        data, _language = provider.call_args.args
        prefix, audio = data.split(",", 1)
        assert prefix == "data:audio/wav;base64"
        assert base64.b64decode(audio) == source.read_bytes() == original

    def test_failed_transcode_removes_partial_copy_and_preserves_source(self, tmp_path, mocker):
        source = tmp_path / "recording.media"
        source.write_bytes(b"original fixture bytes")
        engine = MiMoEngine(api_key="offline-key")
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio",
                     return_value=AudioProbe("mov,mp4,m4a,3gp,3g2,mj2", 1.0))
        mocker.patch("meeting_converter.audio.audio_utils.tempfile.tempdir", str(tmp_path))
        provider = mocker.patch.object(engine, "_call_api")

        def conversion(command, **kwargs):
            Path(command[-1]).write_bytes(b"partial transcode")
            return CompletedProcess(command, 7)

        mocker.patch("meeting_converter.audio.audio_utils.subprocess.run", side_effect=conversion)
        with pytest.raises(AudioProcessError) as caught:
            engine.transcribe(str(source))
        assert (caught.value.process, caught.value.stage, caught.value.returncode) == (
            "ffmpeg", "prepare_media", 7,
        )
        assert list(tmp_path.iterdir()) == [source]
        assert source.read_bytes() == b"original fixture bytes"
        provider.assert_not_called()

    def test_supported_format_returns_result(self, mocker, audio_file):
        eng = MiMoEngine(api_key="key")
        mocker.patch.object(eng, "_call_api", return_value="营收增长30%。利润提升。")
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio", return_value=AudioProbe("mp3", 60.0, "mp3"))
        mocker.patch("meeting_converter.engines.mimo.estimate_base64_size_mb", return_value=0.001)
        result = eng.transcribe(str(audio_file), language="zh")
        assert isinstance(result, TranscriptionResult)
        assert result.language == "zh"
        assert result.language_probability == 1.0
        assert result.duration == 60.0
        assert len(result.segments) >= 1
        assert "营收增长" in result.segments[0].text

    def test_probe_failure_does_not_send_audio(self, mocker, audio_file):
        engine = MiMoEngine(api_key="synthetic-key")
        probe = AudioProcessError("bad audio", "duration_probe", 1)
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio", side_effect=probe)
        call_api = mocker.patch.object(engine, "_call_api")

        with pytest.raises(AudioProcessError):
            engine.transcribe(str(audio_file))
        call_api.assert_not_called()

    def test_missing_ffprobe_still_serves_a_small_recording(self, tmp_path, mocker):
        """缺 ffprobe 时限额内的原生音频照常送出：探测只是尽力而为。"""
        source = tmp_path / "meeting.mp3"
        source.write_bytes(b"\x00" * (1024 * 1024))
        engine = MiMoEngine(api_key=OFFLINE_KEY)
        provider = mocker.patch.object(engine, "_call_api", return_value="转写结果。")

        def run(args, **kwargs):
            raise FileNotFoundError("ffprobe")

        mocker.patch("meeting_converter.audio.audio_utils.subprocess.run", side_effect=run)
        result = engine.transcribe(str(source))
        provider.assert_called_once()
        assert result.duration == 0.0
        assert "转写结果" in result.segments[0].text

    def test_auto_language_returns_auto(self, mocker, audio_file):
        eng = MiMoEngine(api_key="key")
        mocker.patch.object(eng, "_call_api", return_value="文本")
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio", return_value=AudioProbe("mp3", 10.0, "mp3"))
        mocker.patch("meeting_converter.engines.mimo.estimate_base64_size_mb", return_value=0.001)
        result = eng.transcribe(str(audio_file))
        assert result.language == "auto"

    def test_chunked_transcription(self, mocker, tmp_path):
        f = tmp_path / "long.mp3"
        f.write_bytes(b"\x00" * (12 * 1024 * 1024))
        eng = MiMoEngine(api_key="key")
        chunk1 = tmp_path / "chunk0.mp3"
        chunk1.write_bytes(b"\x00")
        chunk2 = tmp_path / "chunk1.mp3"
        chunk2.write_bytes(b"\x00")
        mocker.patch("meeting_converter.engines.mimo.estimate_base64_size_mb", return_value=12.0)
        mocker.patch(
            "meeting_converter.engines.mimo.split_by_silence",
            return_value=[(chunk1, 0.0, 100.0), (chunk2, 100.0, 200.0)],
        )
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio", return_value=AudioProbe("mp3", 200.0, "mp3"))
        mocker.patch.object(eng, "_call_api", side_effect=["第一段。", "第二段。"])
        result = eng.transcribe(str(f), language="zh")
        assert "第一段" in result.segments[0].text
        assert "第二段" in "".join(s.text for s in result.segments)
        assert eng._call_api.call_count == 2

    def test_chunked_transcription_preserves_original_with_generated_name(self, mocker, tmp_path):
        audio = tmp_path / "mimo_chunk_original.mp3"
        audio.write_bytes(b"synthetic source")
        eng = MiMoEngine(api_key="synthetic-key")
        mocker.patch("meeting_converter.engines.mimo.estimate_base64_size_mb", return_value=12.0)
        mocker.patch("meeting_converter.engines.mimo.split_by_silence", return_value=[(audio, 0.0, 0.5)])
        mocker.patch("meeting_converter.audio.audio_utils._probe_audio", return_value=AudioProbe("mp3", 0.5, "mp3"))
        mocker.patch.object(eng, "_call_api", return_value="转写结果。")
        assert eng.transcribe(str(audio)).segments[0].text == "转写结果。"
        assert audio.read_bytes() == b"synthetic source"


class TestMiMoPromotedConfigOptions:
    """MC-04: MiMoEngine 读取 model / timeout / max_retries / max_base64_mb 配置。"""

    def test_custom_model_and_timeout_sent_in_request(self, mocker):
        eng = MiMoEngine(
            api_key="synthetic-key",
            model="mimo-v3-asr",
            timeout=45,
        )
        captured = {}

        def fake_urlopen(req, timeout):
            captured["timeout"] = timeout
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            resp = MagicMock()
            resp.read.return_value = json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}
            ).encode("utf-8")
            ctx = MagicMock()
            ctx.__enter__ = MagicMock(return_value=resp)
            ctx.__exit__ = MagicMock(return_value=False)
            return ctx

        mocker.patch("meeting_converter.engines.mimo.urllib.request.urlopen", side_effect=fake_urlopen)
        assert eng._call_api("data:audio/wav;base64,abc", "zh") == "ok"
        assert captured["timeout"] == 45
        assert captured["payload"]["model"] == "mimo-v3-asr"

    @pytest.mark.parametrize(("max_retries", "expected_calls"), [(0, 1), (2, 2)])
    def test_custom_max_retries_controls_attempt_count(self, mocker, max_retries, expected_calls):
        eng = MiMoEngine(api_key="synthetic-key", max_retries=max_retries)
        opener = mocker.patch(
            "meeting_converter.engines.mimo.urllib.request.urlopen",
            side_effect=TimeoutError("synthetic timeout"),
        )
        sleep = mocker.patch("meeting_converter.engines.mimo.time.sleep")
        with pytest.raises(EngineError) as caught:
            eng._call_api("data:audio/wav;base64,abc", "zh")
        assert opener.call_count == expected_calls
        assert caught.value.attempts == expected_calls
        assert sleep.call_count == expected_calls - 1

    def test_custom_max_base64_mb_triggers_chunking_with_configured_limit(self, mocker, tmp_path):
        audio = tmp_path / "medium.mp3"
        audio.write_bytes(b"\x00" * 1024)
        eng = MiMoEngine(api_key="synthetic-key", max_base64_mb=1.5)
        mocker.patch("meeting_converter.engines.mimo.estimate_base64_size_mb", return_value=2.0)
        splitter = mocker.patch(
            "meeting_converter.engines.mimo.split_by_silence",
            return_value=[(audio, 0.0, 10.0)],
        )
        mocker.patch(
            "meeting_converter.audio.audio_utils._probe_audio",
            return_value=AudioProbe("mp3", 10.0, "mp3"),
        )
        mocker.patch.object(eng, "_call_api", return_value="分段结果。")
        result = eng.transcribe(str(audio))
        assert result.segments[0].text == "分段结果。"
        splitter.assert_called_once_with(
            str(audio), max_size_mb=1.5, total_duration=10.0, output_format="mp3"
        )
