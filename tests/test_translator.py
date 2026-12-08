"""Translator 翻译路径单元测试（P3.2/P3.4）。"""

from __future__ import annotations

import json
from http.client import IncompleteRead
from io import BytesIO

import pytest

from meeting_converter.core.exceptions import ConfigError, TranslationError
from meeting_converter.translation.translator import (
    TRANSLATION_FAILED_PLACEHOLDER,
    Translator,
)


@pytest.fixture
def translator(sample_config):
    return Translator(sample_config)


class _Response:
    """一次成功响应的最小替身：只提供 reader 协议需要的东西。"""

    def __init__(self, body: bytes):
        self._body = body
        self.status = 200

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _capture_payload(captured: dict):
    """把真实请求体读进 captured，再回一个可用的响应。"""

    def open_request(request, timeout):
        captured.update(json.loads(request.data.decode("utf-8")))
        return _Response(
            json.dumps({"choices": [{"message": {"content": "译文"}}]}).encode("utf-8")
        )

    return open_request


class TestTranslateParagraphNoShortCircuit:
    """P3.2: 始终送 LLM，不再因 _is_mostly_chinese 短路。"""

    def test_mixed_sent_translated(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="公司Q3营收增长30%")
        result = translator.translate_paragraph("公司 Q3 revenue 同比增长30%")
        assert "营收" in result
        translator._call_api.assert_called_once()

    def test_pure_chinese_translated(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="营收增长30%")
        result = translator.translate_paragraph("营收同比增长百分之三十")
        assert "营收" in result
        translator._call_api.assert_called_once()

    def test_pure_english_translated(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="营收增长30%")
        result = translator.translate_paragraph("Revenue grew 30% year over year")
        assert "营收" in result
        translator._call_api.assert_called_once()

    def test_empty_text_returns_empty(self, translator, mocker):
        mock_api = mocker.patch.object(translator, "_call_api", return_value="x")
        assert translator.translate_paragraph("   ") == ""
        mock_api.assert_not_called()


class TestTranslateParagraphCorrections:
    def test_corrections_applied_after_translation(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="I drove the U7")
        result = translator.translate_paragraph("原文", corrections={"U7": "SU7"})
        assert "SU7" in result
        assert "the SU7" in result

    def test_chinese_corrections_applied(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="小米发布新车")
        result = translator.translate_paragraph(
            "原文", corrections={"小米": "小米集团"}
        )
        assert "小米集团" in result

    def test_no_corrections_passes_through(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", return_value="营收增长")
        result = translator.translate_paragraph("orig", corrections=None)
        assert result == "营收增长"


class TestTranslateParagraphRetry:
    def test_incomplete_response_is_not_submitted_again(self, translator, mocker):
        class InterruptedResponse(BytesIO):
            def read(self, *_args):
                raise IncompleteRead(b"isolated provider fixture", 1)

        opener = mocker.patch("meeting_converter.translation.translator.urllib.request.urlopen", side_effect=lambda *a, **k: InterruptedResponse())
        sleep = mocker.patch("meeting_converter.translation.translator.time.sleep")
        with pytest.raises(TranslationError) as caught:
            translator.translate_paragraph("synthetic text")
        assert isinstance(caught.value.__cause__, IncompleteRead)
        opener.assert_called_once()
        sleep.assert_not_called()

    @pytest.mark.parametrize("fail_first", [False, True])
    def test_zero_retries_runs_one_attempt(self, mocker, fail_first):
        from meeting_converter.translation.translator import Translator

        translator = Translator({"deepseek_api_key": "synthetic-key", "translate_max_retries": 0})
        call = mocker.patch.object(translator, "_call_api", return_value="译文")
        if fail_first:
            call.side_effect = RuntimeError("synthetic failure")
        sleep = mocker.patch("meeting_converter.translation.translator.time.sleep")
        if fail_first:
            with pytest.raises(TranslationError):
                translator.translate_paragraph("原文")
        else:
            assert translator.translate_paragraph("原文") == "译文"
        call.assert_called_once()
        sleep.assert_not_called()

    def test_retries_on_failure(self, translator, mocker):
        mocker.patch.object(
            translator, "_call_api", side_effect=[Exception("net"), "结果"]
        )
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        result = translator.translate_paragraph("原文")
        assert result == "结果"
        assert translator._call_api.call_count == 2

    def test_raises_translation_error_after_max_retries(self, translator, mocker):
        mocker.patch.object(translator, "_call_api", side_effect=Exception("boom"))
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        with pytest.raises(TranslationError, match="翻译失败"):
            translator.translate_paragraph("原文")
        assert translator._call_api.call_count == translator.max_retries


class TestTranslateParagraphs:
    def test_translates_all(self, translator, mocker):
        mocker.patch.object(
            translator, "translate_paragraph", side_effect=["a", "b", "c"]
        )
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        result = translator.translate_paragraphs(["p1", "p2", "p3"])
        assert result == ["a", "b", "c"]

    def test_progress_callback_invoked(self, translator, mocker):
        mocker.patch.object(translator, "translate_paragraph", return_value="x")
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        calls = []
        translator.translate_paragraphs(
            ["p1", "p2"], progress_callback=lambda c, n: calls.append((c, n))
        )
        assert calls == [(1, 2), (2, 2)]


class TestTranslateParagraphsFailureIsolation:
    """MC-G07: 单段失败不再丢弃此前已付费的译文，段数仍与原文一致。"""

    def test_failed_paragraph_keeps_the_other_translations(self, translator, mocker):
        mocker.patch.object(
            translator,
            "translate_paragraph",
            side_effect=["译文1", TranslationError("段二失败"), "译文3", "译文4", "译文5"],
        )
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        result = translator.translate_paragraphs(["p1", "p2", "p3", "p4", "p5"])
        assert len(result) == 5
        assert result[0] == "译文1"
        assert result[1] == TRANSLATION_FAILED_PLACEHOLDER
        assert result[2:] == ["译文3", "译文4", "译文5"]

    def test_translation_count_stays_aligned_with_the_original(self, translator, mocker):
        """段数必须与原文段数一致：下游 writer 的段数校验因此仍然成立。"""
        mocker.patch.object(
            translator,
            "translate_paragraph",
            side_effect=["译文1", RuntimeError("provider down"), "译文3", "译文4", "译文5"],
        )
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        paragraphs = ["p1", "p2", "p3", "p4", "p5"]
        result = translator.translate_paragraphs(paragraphs)
        assert len(result) == len(paragraphs)
        assert result.count(TRANSLATION_FAILED_PLACEHOLDER) == 1

    def test_every_paragraph_failing_still_keeps_the_count(self, translator, mocker):
        mocker.patch.object(translator, "translate_paragraph", side_effect=TranslationError("boom"))
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        result = translator.translate_paragraphs(["p1", "p2"])
        assert result == [TRANSLATION_FAILED_PLACEHOLDER, TRANSLATION_FAILED_PLACEHOLDER]

    def test_failure_is_recorded_without_the_provider_body(self, translator, mocker, caplog):
        mocker.patch.object(translator, "translate_paragraph", side_effect=TranslationError("boom"))
        mocker.patch("meeting_converter.translation.translator.time.sleep")
        with caplog.at_level("WARNING"):
            translator.translate_paragraphs(["p1"])
        assert "TranslationError" in caplog.text
        assert "boom" not in caplog.text


class TestTranslateMaxTokens:
    """MC-G07: 单次请求的 token 上限可配置，默认 8192。"""

    def test_default_max_tokens(self, translator):
        assert translator.max_tokens == 8192

    def test_configured_max_tokens_is_used(self, sample_config):
        translator = Translator({**sample_config, "translate_max_tokens": 16384})
        assert translator.max_tokens == 16384

    def test_payload_carries_the_configured_limit(self, translator, mocker):
        captured = {}
        mocker.patch(
            "meeting_converter.translation.translator.urllib.request.urlopen",
            side_effect=_capture_payload(captured),
        )
        assert translator.translate_paragraph("原文") == "译文"
        assert captured["max_tokens"] == 8192

    def test_payload_limit_follows_the_configuration(self, sample_config, mocker):
        translator = Translator({**sample_config, "translate_max_tokens": 2048})
        captured = {}
        mocker.patch(
            "meeting_converter.translation.translator.urllib.request.urlopen",
            side_effect=_capture_payload(captured),
        )
        assert translator.translate_paragraph("原文") == "译文"
        assert captured["max_tokens"] == 2048

    def test_invalid_max_tokens_is_rejected(self, sample_config):
        with pytest.raises(ConfigError, match="translate_max_tokens"):
            Translator({**sample_config, "translate_max_tokens": 0})


class TestTranslateTemperature:
    """MC-04: 翻译采样温度来自配置，默认 0.3。"""

    def test_default_temperature(self, translator, mocker):
        captured = {}
        mocker.patch(
            "meeting_converter.translation.translator.urllib.request.urlopen",
            side_effect=_capture_payload(captured),
        )
        assert translator.temperature == 0.3
        assert translator.translate_paragraph("原文") == "译文"
        assert captured["temperature"] == 0.3

    def test_configured_temperature_is_sent_in_payload(self, sample_config, mocker):
        translator = Translator({**sample_config, "translate_temperature": 0.1})
        captured = {}
        mocker.patch(
            "meeting_converter.translation.translator.urllib.request.urlopen",
            side_effect=_capture_payload(captured),
        )
        assert translator.translate_paragraph("原文") == "译文"
        assert captured["temperature"] == 0.1

    def test_invalid_temperature_is_rejected(self, sample_config):
        with pytest.raises(ConfigError, match="translate_temperature"):
            Translator({**sample_config, "translate_temperature": 2.5})


class TestCleanOutputOnlyTrim:
    """P3.4: _clean_output 退化为 strip。"""

    @pytest.mark.parametrize(
        "text,expected",
        [
            ("翻译结果", "翻译结果"),
            ("  翻译  ", "翻译"),
            ("结合公司背景分析", "结合公司背景分析"),
            ("第一步：分析", "第一步：分析"),
            ("\n\n结果\n\n", "结果"),
        ],
    )
    def test_clean(self, translator, text, expected):
        assert translator._clean_output(text) == expected

    def test_empty(self, translator):
        assert translator._clean_output("") == ""
        assert translator._clean_output(None) == ""
