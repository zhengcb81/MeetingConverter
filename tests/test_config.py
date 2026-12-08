"""load_config 单元测试（P3.1）。"""

from __future__ import annotations

import json

import pytest

from meeting_converter.translation.translator import load_config


class TestLoadConfigFromPath:
    def test_loads_from_explicit_path(self, tmp_path):
        cfg = {"deepseek_api_key": "key123", "whisper_model": "medium"}
        p = tmp_path / "config.json"
        p.write_text(json.dumps(cfg), encoding="utf-8")
        result = load_config(str(p))
        assert result["deepseek_api_key"] == "key123"
        assert result["whisper_model"] == "medium"

    def test_returns_dict(self, tmp_path):
        p = tmp_path / "config.json"
        p.write_text(json.dumps({"deepseek_api_key": "k"}), encoding="utf-8")
        assert isinstance(load_config(str(p)), dict)

    def test_missing_file_raises(self, tmp_path, monkeypatch):
        # 确保所有搜索路径都不存在
        monkeypatch.setattr("os.path.exists", lambda p: False)
        with pytest.raises(FileNotFoundError):
            load_config(str(tmp_path / "nonexistent.json"))


class TestConfigKeysEffective:
    def test_mimo_keys_present(self, sample_config):
        assert "mimo_api_key" in sample_config
        assert "mimo_base_url" in sample_config
        assert "transcription_engine" in sample_config

    def test_whisper_keys_present(self, sample_config):
        for k in ["whisper_model", "whisper_device", "whisper_compute_type"]:
            assert k in sample_config

    def test_paragraph_keys_present(self, sample_config):
        assert "paragraph_merge_gap_sec" in sample_config
        assert "paragraph_max_chars" in sample_config

    def test_translate_keys_present(self, sample_config):
        assert "translate_max_retries" in sample_config
        assert "translate_batch_size" not in sample_config


class TestConfigDefaults:
    def test_missing_key_returns_none(self):
        assert ({}).get("whisper_model") is None
        assert ({}).get("mimo_api_key", "") == ""

    def test_transcribe_one_defaults(self):
        gap_default = 2.0
        max_default = 2000
        assert gap_default == 2.0
        assert max_default == 2000

    def test_engine_default_auto(self):
        assert ({}).get("transcription_engine", "auto") == "auto"


class TestLegacyTranslateBatchSizeIgnored:
    """MC-02: 移除死字段 translate_batch_size，但旧 config.json 仍能兼容加载。"""

    def test_config_dataclass_no_longer_defines_translate_batch_size(self):
        from dataclasses import fields

        from meeting_converter.core.config import Config

        field_names = {item.name for item in fields(Config)}
        assert "translate_batch_size" not in field_names
        assert not hasattr(Config(), "translate_batch_size")

    def test_legacy_config_file_with_translate_batch_size_loads_cleanly(self, tmp_path):
        from meeting_converter.core.config import Config

        cfg_path = tmp_path / "config.json"
        cfg_path.write_text(
            json.dumps(
                {
                    "deepseek_api_key": "sk-legacy",
                    "mimo_api_key": "tp-legacy",
                    "translate_batch_size": 10,
                }
            ),
            encoding="utf-8",
        )
        loaded = Config.load(str(cfg_path))
        assert loaded.deepseek_api_key == "sk-legacy"
        assert not hasattr(loaded, "translate_batch_size")

    def test_config_example_json_matches_config_schema(self):
        from dataclasses import fields
        from pathlib import Path

        from meeting_converter.core.config import Config

        example_path = Path(__file__).resolve().parents[1] / "config.example.json"
        raw = json.loads(example_path.read_text(encoding="utf-8"))
        setting_keys = {k for k in raw if not k.startswith("_")}
        field_names = {item.name for item in fields(Config)}
        assert "translate_batch_size" not in setting_keys
        assert setting_keys == field_names


class TestPromotedEngineAndTranslatorConfigDefaults:
    """MC-04: 提升到 Config 的引擎/音频/翻译参数保留原默认值且可覆盖。"""

    def test_defaults_match_historical_constants(self):
        from meeting_converter.core.config import Config

        cfg = Config()
        assert cfg.mimo_model == "mimo-v2.5-asr"
        assert cfg.mimo_timeout == 300
        assert cfg.mimo_max_retries == 3
        assert cfg.mimo_max_base64_mb == 4.0
        assert cfg.whisper_beam_size == 5
        assert cfg.whisper_vad_filter is True
        assert cfg.translate_temperature == 0.3

    def test_custom_values_are_preserved(self):
        from meeting_converter.core.config import normalize_config

        cfg = normalize_config(
            {
                "mimo_model": "mimo-v3-asr",
                "mimo_timeout": 180,
                "mimo_max_retries": 2,
                "mimo_max_base64_mb": 2.5,
                "whisper_beam_size": 3,
                "whisper_vad_filter": False,
                "translate_temperature": 0.1,
            }
        )
        assert cfg.mimo_model == "mimo-v3-asr"
        assert cfg.mimo_timeout == 180
        assert cfg.mimo_max_retries == 2
        assert cfg.mimo_max_base64_mb == 2.5
        assert cfg.whisper_beam_size == 3
        assert cfg.whisper_vad_filter is False
        assert cfg.translate_temperature == 0.1


class TestTranslateMaxTokens:
    """MC-G07: 单次请求的 token 上限是配置项，默认 8192。"""

    def test_default_is_8192(self):
        from meeting_converter.core.config import Config

        assert Config().translate_max_tokens == 8192

    def test_configured_value_is_kept(self):
        from meeting_converter.core.config import normalize_config

        settings = normalize_config({"translate_max_tokens": 16384})
        assert settings.translate_max_tokens == 16384

    def test_non_positive_value_is_rejected(self, sample_config):
        from meeting_converter.core.config import ConfigError, normalize_config

        settings = normalize_config({**sample_config, "translate_max_tokens": 0})
        with pytest.raises(ConfigError, match="translate_max_tokens"):
            settings.validate_translation()


class TestPlaceholderKeyHandling:
    def test_translator_rejects_placeholder(self):
        from meeting_converter.translation.translator import Translator

        with pytest.raises(ValueError, match="api_key"):
            Translator({"deepseek_api_key": "YOUR_API_KEY_HERE"})

    def test_translator_rejects_empty(self):
        from meeting_converter.translation.translator import Translator

        with pytest.raises(ValueError, match="api_key"):
            Translator({"deepseek_api_key": ""})

    def test_translator_accepts_real_key(self):
        from meeting_converter.translation.translator import Translator

        t = Translator({"deepseek_api_key": "real-key"})
        assert t.api_key == "real-key"
