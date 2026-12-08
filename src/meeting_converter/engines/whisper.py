"""engines/whisper.py - faster-whisper 适配层，实现统一引擎接口。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ..audio.local_input import decode_whisper_audio
from ..core.config import DEFAULT_WHISPER_BEAM_SIZE, DEFAULT_WHISPER_VAD_FILTER
from ..engines.base import Segment, TranscriptionResult


class WhisperEngine:
    """基于 faster-whisper (CTranslate2) 的转写引擎。"""

    def __init__(
        self,
        model,
        *,
        beam_size: int = DEFAULT_WHISPER_BEAM_SIZE,
        vad_filter: bool = DEFAULT_WHISPER_VAD_FILTER,
    ):
        self._model = model
        self._beam_size = beam_size
        self._vad_filter = vad_filter

    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
    ) -> TranscriptionResult:
        kwargs: Dict[str, Any] = {
            "beam_size": self._beam_size,
            "vad_filter": self._vad_filter,
        }
        if self._vad_filter:
            kwargs["vad_parameters"] = {"min_silence_duration_ms": 500}
        if language:
            kwargs["language"] = language
        if initial_prompt:
            kwargs["initial_prompt"] = initial_prompt

        segments_iter, info = self._model.transcribe(decode_whisper_audio(audio_path), **kwargs)
        segments = [
            Segment(start=s.start, end=s.end, text=s.text.strip())
            for s in segments_iter
            if s.text.strip()
        ]
        return TranscriptionResult(
            language=info.language,
            language_probability=info.language_probability,
            duration=info.duration,
            segments=segments,
        )
