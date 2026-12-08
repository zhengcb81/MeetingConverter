"""模块级 apply_corrections 单元测试（P3.2/P5.2）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from subprocess_support import fixture_environment, run_child

from meeting_converter.translation.translator import apply_corrections

REPO = Path(__file__).resolve().parents[1]


class TestApplyCorrectionsBasic:
    def test_no_corrections_returns_original(self):
        assert apply_corrections("hello world", None) == "hello world"

    def test_empty_corrections_returns_original(self):
        assert apply_corrections("hello world", {}) == "hello world"

    def test_empty_text_returns_original(self):
        assert apply_corrections("", {"U7": "SU7"}) == ""

    def test_simple_replacement(self):
        assert (
            apply_corrections("I drove the U7 today", {"U7": "SU7"})
            == "I drove the SU7 today"
        )

    def test_no_match_returns_original(self):
        assert apply_corrections("no match here", {"U7": "SU7"}) == "no match here"


class TestEnglishWordBoundary:
    def test_word_boundary_protects_substring(self):
        text = "SU7 is already correct, but U7 needs fixing"
        result = apply_corrections(text, {"U7": "SU7"})
        assert "SU7 is already correct" in result
        assert "SU7 needs fixing" in result
        assert "SUSU7" not in result

    def test_case_sensitive(self):
        assert apply_corrections("u7 and U7", {"U7": "SU7"}) == "u7 and SU7"

    def test_multiple_occurrences(self):
        assert apply_corrections("U7 U7 U7", {"U7": "SU7"}) == "SU7 SU7 SU7"

    def test_punctuation_adjacent(self):
        assert (
            apply_corrections("saw the U7, then U7.", {"U7": "SU7"})
            == "saw the SU7, then SU7."
        )


class TestChineseReplacement:
    def test_chinese_key_replaces(self):
        assert (
            apply_corrections("小米发布了新车", {"小米": "小米集团"})
            == "小米集团发布了新车"
        )

    def test_chinese_long_key_priority(self):
        result = apply_corrections(
            "小米集团财报", {"小米": "Xiaomi", "小米集团": "Xiaomi Corp"}
        )
        assert result == "Xiaomi Corp财报"

    def test_chinese_mixed_with_english(self):
        result = apply_corrections("Q3营收同比增长30%", {"营收": "revenue"})
        assert "Q3revenue同比增长30%" == result

    def test_chinese_overlapping_and_chained_corrections(self):
        text = "可灵AI与可灵同时出现，小米集团和小米一起讨论小鹏汽车与小鹏"
        corrections = {
            "可灵": "可灵AI",
            "小米": "小米集团",
            "小鹏": "小鹏汽车",
        }
        result = apply_corrections(text, corrections)
        assert result == "可灵AI与可灵AI同时出现，小米集团和小米集团一起讨论小鹏汽车与小鹏汽车"
        assert "可灵AIAI" not in result
        assert "小米集团集团" not in result

    def test_preexisting_placeholder_token_is_not_corrupted(self):
        literal = "\x00CORR_0\x00"
        text = f"保留{literal}，可灵AI和可灵"
        result = apply_corrections(text, {"可灵": "可灵AI"})
        assert result == f"保留{literal}，可灵AI和可灵AI"

    def test_deterministic_across_different_pythonhashseed_subprocesses(self, tmp_path):
        script = (
            "import json\n"
            "import meeting_converter.translation.translator as tr\n"
            "direct_tokens = [\n"
            "    tr._make_placeholder(0, '可灵AI', '可灵', '可灵AI'),\n"
            "    tr._make_placeholder(0, '保留\\x00CORR_0\\x00', '可灵', '可灵AI'),\n"
            "]\n"
            "emitted_tokens = []\n"
            "orig_make = tr._make_placeholder\n"
            "def spy_make(idx, *avoid):\n"
            "    tok = orig_make(idx, *avoid)\n"
            "    emitted_tokens.append(tok)\n"
            "    return tok\n"
            "tr._make_placeholder = spy_make\n"
            "cases = [\n"
            "    ('可灵AI与可灵大模型以及可灵发布 U7 和 SU7，保留\\x00CORR_0\\x00',\n"
            "     {'可灵': '可灵AI', 'U7': 'SU7', '可灵大模型': '可灵AI大模型'}),\n"
            "    ('小米和小米集团推出可灵产品', {'小米': '小米集团', '可灵': '可灵AI'}),\n"
            "]\n"
            "results = [tr.apply_corrections(t, c) for t, c in cases]\n"
            "print(json.dumps({\n"
            "    'direct_tokens': direct_tokens,\n"
            "    'emitted_tokens': emitted_tokens,\n"
            "    'results': results,\n"
            "}, ensure_ascii=False))\n"
        )
        outputs = []
        for seed in ("1", "42"):
            env = {
                **fixture_environment(),
                "PYTHONPATH": str(REPO / "src"),
                "PYTHONHASHSEED": seed,
            }
            proc = run_child(
                [sys.executable, "-B", "-c", script],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                timeout=15,
            )
            assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
            outputs.append(json.loads(proc.stdout.decode("utf-8")))
        assert outputs[0] == outputs[1]
        assert outputs[0]["direct_tokens"] == ["\x00CORR_0\x00", "\x00CORR_0_1\x00"]
        assert outputs[0]["emitted_tokens"] == [
            "\x00CORR_0_1\x00",
            "\x00CORR_1\x00",
            "\x00CORR_0\x00",
            "\x00CORR_1\x00",
        ]
        assert outputs[0]["results"] == [
            "可灵AI与可灵AI大模型以及可灵AI发布 SU7 和 SU7，保留\x00CORR_0\x00",
            "小米集团和小米集团推出可灵AI产品",
        ]


class TestCleanOutputSimplified:
    """P3.4: _clean_output 仅 trim，不再误删合法翻译。"""

    def test_normal_translation_preserved(self, sample_config):
        from meeting_converter.translation.translator import Translator

        t = Translator(sample_config)
        assert t._clean_output("这是一段正常翻译") == "这是一段正常翻译"

    def test_starts_with_jiehe_preserved(self, sample_config):
        from meeting_converter.translation.translator import Translator

        t = Translator(sample_config)
        assert (
            t._clean_output("结合公司背景，营收增长30%") == "结合公司背景，营收增长30%"
        )

    def test_starts_with_step_preserved(self, sample_config):
        from meeting_converter.translation.translator import Translator

        t = Translator(sample_config)
        assert t._clean_output("第一步：分析财务数据") == "第一步：分析财务数据"

    def test_empty_returns_empty(self, sample_config):
        from meeting_converter.translation.translator import Translator

        t = Translator(sample_config)
        assert t._clean_output("") == ""
        assert t._clean_output(None) == ""

    def test_whitespace_stripped(self, sample_config):
        from meeting_converter.translation.translator import Translator

        t = Translator(sample_config)
        assert t._clean_output("  \n 翻译结果  \n") == "翻译结果"
