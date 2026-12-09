"""
translator.py - DeepSeek LLM 翻译模块 (v2)
支持段落级翻译，公司背景知识注入，LLM 自审校纠正。
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.request
from typing import Any, Mapping, Optional, Union

from ..core.config import Config, normalize_config
from ..core.config import load_config as load_config
from ..core.exceptions import TranslationError
from ..engines.provider_exchange import ProviderExchange
from ..feedback.local_diagnostics import record_failure

logger = logging.getLogger(__name__)

#: 单段翻译失败时写入的占位。段数必须与原文一致，失败段不留空。
TRANSLATION_FAILED_PLACEHOLDER = "[翻译失败 — 保留原文]"


SYSTEM_PROMPT_TRANSLATE = """你是专业的财务翻译专家，精通中英文。

任务：将英文翻译为中文，结合公司背景知识审校纠正后，只输出最终翻译结果。

规则：
1. 只输出最终校正后的中文翻译，不要输出审校过程、分析步骤、注释说明
2. 保持专业财务术语准确性
3. 公司名、产品名、人名保留英文原文
4. 数字和单位保持原样
5. 保持段落结构
6. 如果发现原文中公司名/产品名有明显拼写错误（如U7应为SU7），直接在翻译中纠正，不要解释

术语参考：revenue=营收, net profit=净利润, gross margin=毛利率, EBITDA=息税折旧摊销前利润, EPS=每股收益, YoY=同比, QoQ=环比, CapEx=资本开支, free cash flow=自由现金流, guidance=指引, dividend=股息, buyback=股票回购, R&D=研发, P/E=市盈率, market share=市场份额, ASP=平均售价, shipment=出货量, delivery=交付量, pre-order=预订"""


def _make_placeholder(idx: int, *avoid: str) -> str:
    """生成确定性且不与输入/替换文本冲突的占位符。"""
    suffix = 0
    while True:
        token = f"\x00CORR_{idx}\x00" if suffix == 0 else f"\x00CORR_{idx}_{suffix}\x00"
        if all(token not in item for item in avoid):
            return token
        suffix += 1


def apply_corrections(text: str, corrections: Optional[dict] = None) -> str:
    """应用公司知识库中的纠正规则（按长度降序，避免子串误替换）。

    英文 key 用 \\b 词边界；中文 key 用普通 replace。
    中文替换前先占位已有 right 值，避免"可灵"→"可灵AI"误伤已存在的"可灵AI"
    （否则会产生"可灵AIAI"）。
    """
    if not corrections or not text:
        return text
    sorted_corrs = sorted(corrections.items(), key=lambda x: len(x[0]), reverse=True)
    for idx, (wrong, right) in enumerate(sorted_corrs):
        if not wrong:
            continue
        if any("\u4e00" <= c <= "\u9fff" for c in wrong):
            if right:
                placeholder = _make_placeholder(idx, text, wrong, right)
                protected = text.replace(right, placeholder)
                protected = protected.replace(wrong, right)
                text = protected.replace(placeholder, right)
            else:
                text = text.replace(wrong, right)
        else:
            pattern = r"\b" + re.escape(wrong) + r"\b"
            text = re.sub(pattern, right, text)
    return text


class Translator:
    """DeepSeek LLM 翻译器 (带公司背景 + 自审校)"""

    def __init__(self, config: Union[Config, Mapping[str, Any]]):
        settings = normalize_config(config)
        if not settings.deepseek_api_key or settings.deepseek_api_key == "YOUR_API_KEY_HERE":
            raise ValueError("请在 MeetingConverter 的 config.json 中设置 deepseek_api_key")
        settings.validate_translation()
        self.api_key = settings.deepseek_api_key
        self.base_url = settings.deepseek_base_url
        self.model = settings.deepseek_model
        self.max_retries = settings.translate_max_retries
        self.api_timeout = settings.translate_api_timeout
        self.paragraph_delay = settings.translate_paragraph_delay
        self.max_tokens = settings.translate_max_tokens
        self.temperature = settings.translate_temperature

    def translate_paragraph(
        self, text: str, company_context: str = "", corrections: Optional[dict] = None
    ) -> str:
        if not text.strip():
            return ""

        max_attempts = max(1, self.max_retries)
        for attempt in range(max_attempts):
            exchange = ProviderExchange("translate_request", attempt + 1)
            try:
                raw = self._call_api(text, company_context, exchange=exchange)
                cleaned = self._clean_output(raw)
                return apply_corrections(cleaned, corrections)
            except Exception as e:
                if exchange.may_retry and attempt < max_attempts - 1:
                    wait = 2 ** (attempt + 1)
                    message = f"  翻译重试 {attempt + 1}/{max_attempts} ({wait}s): {type(e).__name__}"
                    exchange.record_failure(e, notice=(logger, message))
                    time.sleep(wait)
                else:
                    exchange.record_failure(e, notice=(logger, f"  翻译失败: {type(e).__name__}"))
                    raise TranslationError(f"翻译失败（{attempt + 1}次尝试后）") from e
        raise TranslationError(f"翻译失败（{max_attempts}次尝试后）")

    @staticmethod
    def _clean_output(text: str) -> str:
        """清理 LLM 输出（v3 简化）：保留 thinking 模式输出，仅去首尾空白。
        原 v2 启发式清洗会误删以"结合""第X步"开头的合法翻译。"""
        return text.strip() if text else ""

    def translate_paragraphs(
        self,
        paragraphs,
        company_context="",
        corrections=None,
        progress_callback=None,
        *,
        completed=None,
        on_completed=None,
    ):
        """逐段翻译。单段失败不再丢弃此前已付费的译文。

        失败段写入占位，译文段数因此始终与原文段数一致（下游 writer 的
        段数校验因此仍然成立）。

        ``completed`` 里已有的段落不再向供应商请求：这些译文已经付过费，
        冷恢复时不得重发。``on_completed`` 在每段成功之后立刻回报，调用方
        据此把已付费的译文落到盘上，被强杀时最多只丢最后一段。
        """
        results = []
        total = len(paragraphs)
        paid = completed or {}
        for i, para in enumerate(paragraphs):
            if progress_callback:
                progress_callback(i + 1, total)
            if i in paid:
                results.append(paid[i])
                continue
            try:
                translation = self.translate_paragraph(para, company_context, corrections)
            except Exception as exc:
                results.append(TRANSLATION_FAILED_PLACEHOLDER)
                record_failure(
                    "translate_paragraph",
                    exc,
                    notice=(logger, f"第 {i + 1}/{total} 段翻译失败: {type(exc).__name__}"),
                )
            else:
                results.append(translation)
                if on_completed is not None:
                    on_completed(i, translation)
            if i < total - 1:
                time.sleep(self.paragraph_delay)
        return results

    def _call_api(self, text: str, company_context: str = "", *, exchange: ProviderExchange | None = None) -> str:
        url = f"{self.base_url}/v1/chat/completions"
        user_content = "请翻译以下内容为中文，并审校纠正不合理之处。\n\n"
        if company_context:
            user_content += f"【公司背景】\n{company_context}\n\n"
        user_content += f"【待翻译内容】\n{text}"

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT_TRANSLATE},
                {"role": "user", "content": user_content},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        exchange = exchange if exchange is not None else ProviderExchange("translate_request", 1)
        result = exchange.read_json(urllib.request.urlopen, req, timeout=self.api_timeout)
        return result["choices"][0]["message"]["content"].strip()
