"""tests/test_config_validator.py - config_validator 单元测试。"""

from __future__ import annotations

import pytest

from meeting_converter.core.config_validator import validate_config
from meeting_converter.core.exceptions import ConfigError


class TestValidateConfig:
    def test_valid_config(self, sample_config):
        """有效配置不应抛异常。"""
        validate_config(sample_config)

    def test_placeholder_api_key_raises(self, sample_config):
        sample_config["deepseek_api_key"] = "YOUR_API_KEY_HERE"
        with pytest.raises(ConfigError, match="未配置"):
            validate_config(sample_config)

    def test_invalid_base_url_raises(self, sample_config):
        sample_config["deepseek_base_url"] = "not-a-url"
        with pytest.raises(ConfigError, match="格式无效"):
            validate_config(sample_config)

    def test_invalid_mimo_url_raises(self, sample_config):
        sample_config["mimo_base_url"] = "ftp://invalid"
        with pytest.raises(ConfigError, match="格式无效"):
            validate_config(sample_config)

    def test_negative_merge_gap_raises(self, sample_config):
        sample_config["paragraph_merge_gap_sec"] = -1.0
        with pytest.raises(ConfigError, match="非负数"):
            validate_config(sample_config)

    def test_nonpositive_max_chars_raises(self, sample_config):
        sample_config["paragraph_max_chars"] = 0
        with pytest.raises(ConfigError, match=">= 1"):
            validate_config(sample_config)

    def test_one_character_limit_is_valid(self, sample_config):
        sample_config["paragraph_max_chars"] = 1
        validate_config(sample_config)

    def test_legacy_translate_batch_size_is_ignored(self, sample_config):
        """MC-02: 历史配置中的 translate_batch_size 作为未知键被静默忽略。"""
        sample_config["translate_batch_size"] = 10
        validate_config(sample_config)

    @pytest.mark.parametrize(
        "name",
        [
            "paragraph_merge_gap_sec",
            "translate_max_retries",
            "translate_api_timeout",
            "translate_paragraph_delay",
            "translate_max_tokens",
            "translate_temperature",
            "mimo_timeout",
            "mimo_max_retries",
            "mimo_max_base64_mb",
            "whisper_beam_size",
            "ffprobe_timeout",
        ],
    )
    def test_boolean_values_are_not_numbers(self, sample_config, name):
        sample_config[name] = True
        with pytest.raises(ConfigError, match=name):
            validate_config(sample_config)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("mimo_model", ""),
            ("mimo_model", "   "),
            ("mimo_model", 123),
            ("mimo_timeout", 0),
            ("mimo_timeout", -5),
            ("mimo_timeout", 1.5),
            ("mimo_max_retries", -1),
            ("mimo_max_retries", 1.5),
            ("mimo_max_base64_mb", 0),
            ("mimo_max_base64_mb", -2.0),
            ("mimo_max_base64_mb", float("inf")),
            ("mimo_max_base64_mb", float("nan")),
            ("whisper_beam_size", 0),
            ("whisper_beam_size", -1),
            ("whisper_beam_size", 2.5),
            ("whisper_vad_filter", "true"),
            ("whisper_vad_filter", 1),
            ("whisper_vad_filter", None),
            ("translate_temperature", -0.1),
            ("translate_temperature", 2.1),
            ("translate_temperature", float("inf")),
            ("translate_temperature", float("nan")),
        ],
    )
    def test_invalid_promoted_config_fields_raise(self, sample_config, field, value):
        sample_config[field] = value
        with pytest.raises(ConfigError, match=field):
            validate_config(sample_config)

    def test_valid_promoted_config_boundaries(self, sample_config):
        sample_config.update(
            {
                "mimo_model": "mimo-v3-asr",
                "mimo_timeout": 1,
                "mimo_max_retries": 0,
                "mimo_max_base64_mb": 0.5,
                "whisper_beam_size": 1,
                "whisper_vad_filter": False,
                "translate_temperature": 0.0,
            }
        )
        validate_config(sample_config)
        sample_config["translate_temperature"] = 2.0
        validate_config(sample_config)

    def test_valid_urls(self, sample_config):
        sample_config["deepseek_base_url"] = "https://api.deepseek.com"
        sample_config["mimo_base_url"] = "http://localhost:8080"
        validate_config(sample_config)
