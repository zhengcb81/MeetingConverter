"""MeetingConverter 的文件读取、缺省值与显式校验入口。"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, fields
from typing import Any, Mapping, Optional, Union

from .exceptions import ConfigError
from .paths import runtime_root

DEFAULT_MIMO_URL = "https://api.xiaomimimo.com/v1/chat/completions"
DEFAULT_MIMO_MODEL = "mimo-v2.5-asr"
DEFAULT_MIMO_TIMEOUT = 300
DEFAULT_MIMO_MAX_RETRIES = 3
DEFAULT_MIMO_MAX_BASE64_MB = 4.0
DEFAULT_WHISPER_BEAM_SIZE = 5
DEFAULT_WHISPER_VAD_FILTER = True
DEFAULT_TRANSLATE_TEMPERATURE = 0.3
DEFAULT_FFPROBE_TIMEOUT = 30


@dataclass
class Config:
    """应用配置，带默认值和类型安全访问。"""

    # DeepSeek 翻译配置
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-v4-flash"

    # MiMo ASR 配置
    mimo_api_key: str = ""
    mimo_base_url: str = DEFAULT_MIMO_URL
    mimo_model: str = DEFAULT_MIMO_MODEL
    mimo_timeout: int = DEFAULT_MIMO_TIMEOUT
    mimo_max_retries: int = DEFAULT_MIMO_MAX_RETRIES
    mimo_max_base64_mb: float = DEFAULT_MIMO_MAX_BASE64_MB

    # Whisper 配置
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_beam_size: int = DEFAULT_WHISPER_BEAM_SIZE
    whisper_vad_filter: bool = DEFAULT_WHISPER_VAD_FILTER

    # 转写配置
    transcription_engine: str = "auto"
    language: Optional[str] = None
    paragraph_merge_gap_sec: float = 2.0
    paragraph_max_chars: int = 2000

    # 翻译配置
    translate_max_retries: int = 3
    translate_api_timeout: int = 120
    translate_paragraph_delay: float = 0.3
    translate_max_tokens: int = 8192
    translate_temperature: float = DEFAULT_TRANSLATE_TEMPERATURE

    # 本地音频检查
    ffprobe_timeout: int = DEFAULT_FFPROBE_TIMEOUT

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Config:
        """从字典构造配置，忽略未知键。"""
        known = {item.name for item in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    @classmethod
    def load(cls, config_path: Optional[str] = None) -> Config:
        """加载并显式验证配置。"""
        settings = cls.from_dict(load_config(config_path))
        _validate(settings)
        return settings

    def validate_transcription(self) -> None:
        """Check settings consumed regardless of the selected engine."""
        _validate_nonnegative_number("paragraph_merge_gap_sec", self.paragraph_merge_gap_sec)
        _validate_integer("paragraph_max_chars", self.paragraph_max_chars, minimum=1)

    def validate_translation(self) -> None:
        """Check translation settings only when translation is configured for use."""
        if self.deepseek_api_key == "YOUR_API_KEY_HERE":
            raise ConfigError("deepseek_api_key 未配置（仍为默认占位符）")
        _validate_url("deepseek_base_url", self.deepseek_base_url)
        _validate_integer("translate_max_retries", self.translate_max_retries, minimum=0)
        _validate_integer("translate_api_timeout", self.translate_api_timeout, minimum=1)
        _validate_nonnegative_number("translate_paragraph_delay", self.translate_paragraph_delay)
        _validate_integer("translate_max_tokens", self.translate_max_tokens, minimum=1)
        _validate_number_range(
            "translate_temperature", self.translate_temperature, minimum=0.0, maximum=2.0
        )

    def validate_mimo(self) -> None:
        """Validate the endpoint, request parameters, and local probe deadline for MiMo."""
        _validate_url("mimo_base_url", self.mimo_base_url)
        _validate_nonempty_string("mimo_model", self.mimo_model)
        _validate_integer("mimo_timeout", self.mimo_timeout, minimum=1)
        _validate_integer("mimo_max_retries", self.mimo_max_retries, minimum=0)
        _validate_positive_number("mimo_max_base64_mb", self.mimo_max_base64_mb)
        _validate_integer("ffprobe_timeout", self.ffprobe_timeout, minimum=1)

    def validate_whisper(self) -> None:
        """Validate Whisper decoding settings when Whisper is configured for use."""
        _validate_integer("whisper_beam_size", self.whisper_beam_size, minimum=1)
        _validate_boolean("whisper_vad_filter", self.whisper_vad_filter)


def load_config(config_path: Optional[str] = None) -> dict:
    """读取选定配置；只有未指定路径时才使用项目自己的 config.json。"""
    path = config_path if config_path is not None else runtime_root() / "config.json"
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ConfigError("配置必须是 JSON 对象")
    return data


def normalize_config(values: Optional[Union[Config, Mapping[str, Any]]] = None) -> Config:
    """应用本仓缺省值。各调用入口校验自己使用的配置。"""
    if isinstance(values, Config):
        return values
    if values is not None and not isinstance(values, Mapping):
        raise ConfigError("配置必须是 JSON 对象")
    return Config.from_dict(values or {})


def load_and_validate(config_path: Optional[str] = None) -> Config:
    """加载、验证并返回配置对象。"""
    return Config.load(config_path)


def validate_config(config: Mapping[str, Any]) -> None:
    """保留旧字典入口的显式配置校验。"""
    _validate(normalize_config(config))


def _validate(config: Config) -> None:
    config.validate_transcription()
    config.validate_translation()
    config.validate_mimo()
    config.validate_whisper()


def _validate_url(name: str, value: Any) -> None:
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        raise ConfigError(f"{name} 格式无效")


def _validate_nonempty_string(name: str, value: Any) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{name} 必须为非空字符串")


def _validate_boolean(name: str, value: Any) -> None:
    if type(value) is not bool:
        raise ConfigError(f"{name} 必须为布尔值")


def _validate_integer(name: str, value: Any, *, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise ConfigError(f"{name} 必须为整数且 >= {minimum}")


def _validate_nonnegative_number(name: str, value: Any) -> None:
    if (
        type(value) not in (int, float)
        or (isinstance(value, float) and not math.isfinite(value))
        or value < 0
    ):
        raise ConfigError(f"{name} 必须为有限的非负数")


def _validate_positive_number(name: str, value: Any) -> None:
    if (
        type(value) not in (int, float)
        or (isinstance(value, float) and not math.isfinite(value))
        or value <= 0
    ):
        raise ConfigError(f"{name} 必须为有限的正数")


def _validate_number_range(
    name: str, value: Any, *, minimum: float, maximum: float
) -> None:
    if (
        type(value) not in (int, float)
        or (isinstance(value, float) and not math.isfinite(value))
        or value < minimum
        or value > maximum
    ):
        raise ConfigError(f"{name} 必须为有限数值且在 [{minimum}, {maximum}] 范围内")
