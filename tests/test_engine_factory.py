"""引擎工厂单元测试。"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pytest

from meeting_converter.engines.base import TranscriptionEngine
from meeting_converter.engines.factory import create_engine
from meeting_converter.engines.fallback import FallbackEngine
from meeting_converter.engines.mimo import MiMoEngine
from meeting_converter.engines.whisper import WhisperEngine


@pytest.fixture
def fake_faster_whisper(mocker):
    """注入假的 faster_whisper 模块，避免真实依赖。"""
    fake_module = MagicMock()
    mocker.patch.dict(sys.modules, {"faster_whisper": fake_module})
    return fake_module


class TestCreateEngineWhisper:
    def test_returns_whisper_engine(self, fake_faster_whisper):
        engine = create_engine("whisper")
        assert isinstance(engine, WhisperEngine)
        assert isinstance(engine, TranscriptionEngine)

    def test_constructs_whisper_model_with_params(self, fake_faster_whisper):
        create_engine(
            "whisper",
            whisper_model="medium",
            whisper_device="cuda",
            whisper_compute_type="float16",
        )
        fake_faster_whisper.WhisperModel.assert_called_once_with(
            "medium", device="cuda", compute_type="float16"
        )

    def test_default_params(self, fake_faster_whisper):
        create_engine("whisper")
        fake_faster_whisper.WhisperModel.assert_called_once_with(
            "small", device="cpu", compute_type="int8"
        )

    def test_wires_whisper_beam_size_and_vad_filter_from_config(self, fake_faster_whisper):
        engine = create_engine(
            "whisper",
            config={"whisper_beam_size": 3, "whisper_vad_filter": False},
        )
        assert isinstance(engine, WhisperEngine)
        assert engine._beam_size == 3
        assert engine._vad_filter is False

    def test_rejects_invalid_whisper_config(self, fake_faster_whisper):
        from meeting_converter.core.exceptions import ConfigError

        with pytest.raises(ConfigError, match="whisper_beam_size"):
            create_engine("whisper", config={"whisper_beam_size": 0})
        with pytest.raises(ConfigError, match="whisper_vad_filter"):
            create_engine("whisper", config={"whisper_vad_filter": "yes"})

    def test_invalid_whisper_config_fails_before_importing_faster_whisper(self, monkeypatch):
        from meeting_converter.core.exceptions import ConfigError

        monkeypatch.setitem(sys.modules, "faster_whisper", None)
        with pytest.raises(ConfigError, match="whisper_beam_size"):
            create_engine("whisper", config={"whisper_beam_size": 0})
        with pytest.raises(ConfigError, match="whisper_vad_filter"):
            create_engine("whisper", config={"whisper_vad_filter": "yes"})


class TestCreateEngineMimo:
    def test_returns_mimo_engine(self, sample_config):
        engine = create_engine("mimo", sample_config)
        assert isinstance(engine, MiMoEngine)
        assert isinstance(engine, TranscriptionEngine)

    def test_missing_key_raises(self, fake_faster_whisper):
        with pytest.raises(ValueError, match="API key"):
            create_engine("mimo", {"mimo_api_key": ""})

    def test_placeholder_key_raises(self, fake_faster_whisper):
        with pytest.raises(ValueError, match="API key"):
            create_engine("mimo", {"mimo_api_key": "YOUR_API_KEY_HERE"})

    def test_uses_custom_base_url(self, sample_config):
        sample_config["mimo_base_url"] = "https://custom.mimo.com"
        engine = create_engine("mimo", sample_config)
        assert engine._base_url == "https://custom.mimo.com"

    def test_wires_promoted_mimo_settings_from_config(self, sample_config):
        sample_config.update(
            {
                "mimo_model": "mimo-v3-asr",
                "mimo_timeout": 90,
                "mimo_max_retries": 2,
                "mimo_max_base64_mb": 2.5,
            }
        )
        engine = create_engine("mimo", sample_config)
        assert engine._model == "mimo-v3-asr"
        assert engine._timeout == 90
        assert engine._max_retries == 2
        assert engine._max_base64_mb == 2.5


class TestCreateEngineAuto:
    def test_with_mimo_key_returns_fallback(self, sample_config, fake_faster_whisper):
        engine = create_engine("auto", sample_config)
        assert isinstance(engine, FallbackEngine)
        assert isinstance(engine, TranscriptionEngine)

    def test_without_mimo_key_returns_whisper(self, fake_faster_whisper):
        engine = create_engine("auto", {"mimo_api_key": ""})
        assert isinstance(engine, WhisperEngine)
        assert not isinstance(engine, FallbackEngine)

    def test_placeholder_key_falls_back_to_whisper(self, fake_faster_whisper):
        engine = create_engine("auto", {"mimo_api_key": "YOUR_API_KEY_HERE"})
        assert isinstance(engine, WhisperEngine)

    def test_no_config_returns_whisper(self, fake_faster_whisper):
        engine = create_engine("auto")
        assert isinstance(engine, WhisperEngine)


class TestCreateEngineInvalid:
    def test_unknown_engine_raises(self, fake_faster_whisper):
        with pytest.raises(ValueError, match="未知引擎"):
            create_engine("nonexistent")
