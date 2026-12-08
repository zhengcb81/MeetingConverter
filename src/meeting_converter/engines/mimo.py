"""engines/mimo.py - MiMo-V2.5-ASR 引擎，基于小米 MiMo 开放平台 API。

API 文档: https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/audio/Speech-Recognition
"""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional

from ..audio.audio_utils import (
    cleanup_chunks,
    estimate_base64_size_mb,
    prepare_mimo_audio,
    split_by_silence,
)
from ..core.config import (
    DEFAULT_FFPROBE_TIMEOUT,
    DEFAULT_MIMO_MAX_BASE64_MB,
    DEFAULT_MIMO_MAX_RETRIES,
    DEFAULT_MIMO_TIMEOUT,
)
from ..core.config import DEFAULT_MIMO_MODEL as MIMO_MODEL
from ..core.config import DEFAULT_MIMO_URL as MIMO_API_URL
from ..core.error_attribution import raw_cause_types
from ..core.exceptions import MAX_CAUSE_TYPES, EngineError
from ..engines.base import TranscriptionResult
from ..engines.provider_exchange import ProviderExchange
from ..translation.text_merger import merge_text_into_paragraphs

logger = logging.getLogger(__name__)

MIME_MAP = {"wav": "audio/wav", "mp3": "audio/mpeg"}


def _source_location(error: BaseException) -> str:
    """本仓源码位置：只保留 ``engines/mimo.py:<line>``，不带绝对路径。

    供应商/标准库的帧不进入位置字段；取本文件里最深的一帧，便于定位到
    真正发起调用的那一行。
    """
    location = "engines/mimo.py#_call_api"
    tb = error.__traceback__
    while tb is not None:
        filename = tb.tb_frame.f_code.co_filename.replace("\\", "/")
        if filename.endswith("/engines/mimo.py") or filename == "engines/mimo.py":
            location = f"engines/mimo.py:{tb.tb_lineno}"
        tb = tb.tb_next
    return location


def _cause_chain(error: BaseException) -> List[str]:
    """原始异常的完整脱敏因果链（含自身类别，不含消息正文）。

    这个链会成为 ``EngineError.cause_types``：对业务层而言，原始异常就是
    EngineError 的底层原因，因此自身类别也在其中。投影侧只取底层部分时
    由投影侧自行截取。
    """
    chain = raw_cause_types(error)
    if isinstance(error, urllib.error.URLError) and isinstance(
        error.reason, BaseException
    ):
        name = type(error.reason).__name__
        if name not in chain:
            # 立即原因比最深的嵌套原因更贴近本次 transport 失败；链满时
            # 让位给它，保证总数仍不超过公共上限。
            if len(chain) >= MAX_CAUSE_TYPES:
                chain.pop()
            chain.append(name)
    return chain


def _diagnostic_fields(error: BaseException, prefix: str, status: Optional[int]) -> str:
    """一次失败的可公开字段：尝试序号、异常类型、HTTP 状态与源码位置。"""
    fields = [prefix, f"error_type={type(error).__name__}"]
    if status is not None:
        fields.append(f"http_status={status}")
    fields.append(f"location={_source_location(error)}")
    return " ".join(fields)


class MiMoEngine:
    """小米 MiMo-V2.5-ASR 语音识别引擎。"""

    def __init__(
        self,
        api_key: str,
        base_url: str = MIMO_API_URL,
        model: str = MIMO_MODEL,
        max_chars: int = 2000,
        *,
        ffprobe_timeout: float = DEFAULT_FFPROBE_TIMEOUT,
        timeout: float = DEFAULT_MIMO_TIMEOUT,
        max_retries: int = DEFAULT_MIMO_MAX_RETRIES,
        max_base64_mb: float = DEFAULT_MIMO_MAX_BASE64_MB,
    ):
        if not api_key:
            raise ValueError("MiMo API key 未配置")
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._max_chars = max_chars
        self._ffprobe_timeout = ffprobe_timeout
        self._timeout = timeout
        self._max_retries = max_retries
        self._max_base64_mb = max_base64_mb

    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
    ) -> TranscriptionResult:
        with prepare_mimo_audio(
            audio_path,
            timeout=self._ffprobe_timeout,
            max_base64_mb=self._max_base64_mb,
        ) as (prepared_path, fmt, duration):
            size_mb = estimate_base64_size_mb(prepared_path)
            if size_mb > self._max_base64_mb:
                text = self._transcribe_chunked(prepared_path, fmt, language, duration)
            else:
                audio_data = self._encode_audio(prepared_path, fmt)
                text = self._call_api(audio_data, language)

        segments = merge_text_into_paragraphs(text, self._max_chars)
        detected_lang = language if language and language != "auto" else "auto"
        return TranscriptionResult(
            language=detected_lang,
            language_probability=1.0,
            duration=duration,
            segments=segments,
            paragraph_level=True,
        )

    def _transcribe_chunked(
        self, audio_path: str, fmt: Optional[str], language: Optional[str], duration: float
    ) -> str:
        chunks = split_by_silence(
            audio_path,
            max_size_mb=self._max_base64_mb,
            total_duration=duration,
            output_format=fmt,
        )
        try:
            parts = []
            for chunk_path, _start, _end in chunks:
                audio_data = self._encode_audio(chunk_path, fmt)
                parts.append(self._call_api(audio_data, language))
            return "".join(parts)
        finally:
            cleanup_chunks(chunks, source=Path(audio_path))

    def _encode_audio(self, path, fmt: Optional[str]) -> str:
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        mime = MIME_MAP.get(fmt or "", "audio/mpeg")
        return f"data:{mime};base64,{b64}"

    def _build_payload(self, audio_data_url: str, language: Optional[str]) -> dict:
        asr_lang = language if language and language != "auto" else "auto"
        return {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {"data": audio_data_url},
                        }
                    ],
                }
            ],
            "asr_options": {"language": asr_lang},
        }

    def _call_api(self, audio_data_url: str, language: Optional[str]) -> str:
        max_attempts = max(1, self._max_retries)
        failure = None
        for attempt in range(max_attempts):
            exchange = ProviderExchange("mimo_request", attempt + 1)
            try:
                payload = self._build_payload(audio_data_url, language)
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    self._base_url,
                    data=data,
                    headers={
                        "Content-Type": "application/json",
                        "api-key": self._api_key,
                    },
                    method="POST",
                )
                result = exchange.read_json(urllib.request.urlopen, req, timeout=self._timeout)
                return result["choices"][0]["message"]["content"].strip()
            except Exception as e:
                # 只投影可公开的字段：供应商正文、请求原文和凭据留在
                # transport 边界内，不进入重试日志、失败消息或 traceback。
                diagnostic = _diagnostic_fields(
                    e, f"attempt={attempt + 1}/{max_attempts}", exchange.http_status
                )
                if exchange.may_retry and attempt < max_attempts - 1:
                    wait = 2 ** (attempt + 1)
                    message = f"MiMo API 重试 {attempt + 1}/{max_attempts} ({wait}s): {diagnostic}"
                    exchange.record_failure(e, notice=(logger, message))
                    time.sleep(wait)
                else:
                    attempts = attempt + 1
                    failure_text = _diagnostic_fields(e, f"attempts={attempts}", exchange.http_status)
                    exchange.record_failure(e)
                    failure = EngineError(
                        f"MiMo API 失败（{attempts}次尝试后）: {failure_text}"
                    )
                    # 业务层仍拿到原类型 EngineError；归因放在结构化属性上。
                    failure.attempts = attempts
                    failure.error_type = type(e).__name__
                    failure.http_status = exchange.http_status
                    failure.location = _source_location(e)
                    failure.cause_types = _cause_chain(e)
                    # 跳出 except 后再抛：连 __context__ 也不保留原始异常，
                    # 下游任何 traceback 形式都无法重新物化供应商正文。
                    break
        if failure is None:  # pragma: no cover - 循环必然以 return 或 failure 结束
            raise EngineError("MiMo API 失败（未知原因）")
        logger.error("%s", failure)
        raise failure from None
