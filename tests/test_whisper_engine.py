"""WhisperEngine 单元测试。"""

from __future__ import annotations

import wave

import pytest

from meeting_converter.engines.base import Segment, TranscriptionResult
from meeting_converter.engines.whisper import WhisperEngine


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "recording.data"
    with wave.open(str(path), "wb") as recording:
        recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        recording.writeframes(b"\x00\x10" * 3200)
    return path


class TestWhisperEngineTranscribe:
    def test_returns_transcription_result(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        result = engine.transcribe(media)
        assert isinstance(result, TranscriptionResult)

    def test_segments_converted_correctly(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        result = engine.transcribe(media)
        assert len(result.segments) == 3
        assert isinstance(result.segments[0], Segment)
        assert result.segments[0].start == 0.0
        assert result.segments[0].end == 2.5
        assert result.segments[0].text == "Our revenue in the third quarter"

    def test_whitespace_only_segments_filtered(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        result = engine.transcribe(media)
        assert all(s.text.strip() for s in result.segments)
        assert len(result.segments) == 3

    def test_language_and_probability_propagated(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        result = engine.transcribe(media)
        assert result.language == "en"
        assert result.language_probability == 0.98

    def test_duration_propagated(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        result = engine.transcribe(media)
        assert result.duration == 8.0

    def test_language_passed_to_model(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        engine.transcribe(media, language="zh")
        _, kwargs = mock_whisper_model.transcribe.call_args
        assert kwargs["language"] == "zh"

    def test_initial_prompt_passed_to_model(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        engine.transcribe(media, initial_prompt="financial terms: revenue")
        _, kwargs = mock_whisper_model.transcribe.call_args
        assert kwargs["initial_prompt"] == "financial terms: revenue"

    def test_no_language_omits_kwarg(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        engine.transcribe(media)
        _, kwargs = mock_whisper_model.transcribe.call_args
        assert "language" not in kwargs
        assert "initial_prompt" not in kwargs

    def test_default_transcribe_kwargs(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        engine.transcribe(media)
        _, kwargs = mock_whisper_model.transcribe.call_args
        assert kwargs["beam_size"] == 5
        assert kwargs["vad_filter"] is True
        assert kwargs["vad_parameters"] == {"min_silence_duration_ms": 500}

    def test_custom_beam_size_and_vad_filter_disabled(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model, beam_size=3, vad_filter=False)
        engine.transcribe(media)
        _, kwargs = mock_whisper_model.transcribe.call_args
        assert kwargs["beam_size"] == 3
        assert kwargs["vad_filter"] is False
        assert "vad_parameters" not in kwargs

    def test_selected_bytes_are_decoded_without_using_filename_suffix(self, mock_whisper_model, media):
        engine = WhisperEngine(mock_whisper_model)
        before = media.read_bytes()
        engine.transcribe(media)
        args, _ = mock_whisper_model.transcribe.call_args
        assert args[0].size == 3200
        assert args[0].dtype.name == "float32" and all(args[0] == 0.125)
        assert media.read_bytes() == before

    def test_pyav_without_legacy_metadata_option_reads_real_pcm(self, media, mock_whisper_model, monkeypatch):
        import av

        native_open = av.open

        def current_open(file, mode, *, options, io_open):
            return native_open(file, mode=mode, options=options, io_open=io_open)

        monkeypatch.setattr(av, "open", current_open)
        engine = WhisperEngine(mock_whisper_model)
        engine.transcribe(media)
        audio, = mock_whisper_model.transcribe.call_args.args
        assert audio.dtype.name == "float32" and audio.size == 3200
        assert all(audio == 0.125)

    def test_bad_input_is_reported_before_model_invocation(self, mock_whisper_model, tmp_path):
        from meeting_converter.core.exceptions import AudioProcessError

        source = tmp_path / "plain.wav"
        source.write_text("This is a text note.", encoding="utf-8")
        engine = WhisperEngine(mock_whisper_model)
        with pytest.raises(AudioProcessError) as caught:
            engine.transcribe(source)
        assert (caught.value.process, caught.value.stage) == ("pyav", "prepare_media")
        mock_whisper_model.transcribe.assert_not_called()

    def test_implements_engine_protocol(self, mock_whisper_model):
        from meeting_converter.engines.base import TranscriptionEngine

        engine = WhisperEngine(mock_whisper_model)
        assert isinstance(engine, TranscriptionEngine)
