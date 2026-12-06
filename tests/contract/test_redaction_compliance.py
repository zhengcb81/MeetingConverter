"""S6 统一脱敏合规套件：32 个对抗向量 0 泄露，4 个正常文本零误伤。

向量与正例逐字取自规范冻结的共享套件
``tools.anti_trick_gate_spec.compliance_redaction``；本仓生产脱敏函数
``redact_diagnostic`` 直接接受 ``assert_redaction_compliance`` 机械断言。
"""

from __future__ import annotations

import time

import pytest

from meeting_converter.feedback.feedback_runtime import redact_diagnostic
from tools.anti_trick_gate_spec.compliance_redaction import (
    BENIGN_CASES,
    REDACTION_VECTORS,
    assert_redaction_compliance,
)


@pytest.mark.contract
def test_redaction_compliance_suite():
    """32/32 向量 0 泄露，4/4 正常文本零误伤（共享套件机械断言）。"""
    report = assert_redaction_compliance(redact_diagnostic)
    assert report.total_vectors == 32
    assert report.total_benign == 4


@pytest.mark.contract
@pytest.mark.parametrize("vector", REDACTION_VECTORS, ids=lambda v: v.vector_id)
def test_each_vector_leaves_no_credential(vector):
    output = redact_diagnostic(vector.sample)
    for secret in vector.forbidden_substrings:
        assert secret not in output, f"{vector.vector_id} 泄露敏感子串: {secret}"


@pytest.mark.contract
@pytest.mark.parametrize("case", BENIGN_CASES, ids=lambda c: c.case_id)
def test_each_positive_survives_untouched(case):
    output = redact_diagnostic(case.sample)
    for required in case.required_substrings:
        assert required in output, f"{case.case_id} 正常文本被误伤: {required}"


@pytest.mark.contract
def test_redaction_is_stable_under_repetition():
    """已经脱敏的文本再脱敏一次不会变形，也不会把占位符当成凭据吃掉。"""
    for vector in REDACTION_VECTORS:
        once = redact_diagnostic(vector.sample)
        assert redact_diagnostic(once) == once


@pytest.mark.contract
@pytest.mark.parametrize(
    ("case_id", "payload"),
    [
        ("hyphenated-run", "a-" * 8000 + "x"),
        ("quoted-hyphenated-run", '"' + "a-" * 8000 + 'x"'),
        ("bearer-alpha-run", "Bearer " + "a" * 8000),
        ("url-no-at-run", "https://" + "a" * 8000 + "x"),
        ("cookie-spaces", "Cookie:" + " " * 4000 + "x"),
        ("basic-spaces", "Basic " + " " * 4000 + "x"),
        ("auth-escaped-newlines", "Authorization: " + r"\n" * 4000 + "x"),
    ],
    ids=lambda item: item if isinstance(item, str) and len(item) < 40 else None,
)
def test_redaction_avoids_quadratic_redos_backtracking(case_id, payload):
    """P0-1: 对抗长串不能触发 O(n^2) 正则回溯。"""
    started = time.perf_counter()
    redact_diagnostic(payload)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert elapsed_ms < 250.0, f"{case_id} took {elapsed_ms:.1f} ms"


@pytest.mark.contract
@pytest.mark.parametrize(
    ("sample", "forbidden", "expected"),
    [
        (
            "{'Cookie': 'sid=synth_dict_sq_01; auth=synth_dict_sq_02'}",
            ("synth_dict_sq_01", "synth_dict_sq_02"),
            "{'Cookie': 'sid=[redacted]; auth=[redacted]'}",
        ),
        (
            '{"Cookie": "sid=synth_dict_dq_01; auth=synth_dict_dq_02"}',
            ("synth_dict_dq_01", "synth_dict_dq_02"),
            '{"Cookie": "sid=[redacted]; auth=[redacted]"}',
        ),
        (
            '{"cookie": "sid=synth_json_ck_01"}',
            ("synth_json_ck_01",),
            '{"cookie": "sid=[redacted]"}',
        ),
        (
            '{"Set-Cookie": "sid=synth_json_sc_01; HttpOnly"}',
            ("synth_json_sc_01",),
            '{"Set-Cookie": "sid=[redacted]; HttpOnly"}',
        ),
        (
            'Cookie: sid="synth_quoted_val_01"; csrf="synth_quoted_val_02"',
            ("synth_quoted_val_01", "synth_quoted_val_02"),
            'Cookie: sid="[redacted]"; csrf="[redacted]"',
        ),
        (
            "Cookie: sid='synth_sq_val_01'",
            ("synth_sq_val_01",),
            "Cookie: sid='[redacted]'",
        ),
        (
            "Cookie: a=synth_fold_01;\r\n  b=synth_fold_02",
            ("synth_fold_01", "synth_fold_02"),
            "Cookie: a=[redacted];\r\n  b=[redacted]",
        ),
        (
            "Cookie: synth_opaque_val_07",
            ("synth_opaque_val_07",),
            "Cookie: [redacted]",
        ),
        (
            "Authorization: Bearer abc123",
            ("abc123",),
            "Authorization: Bearer [redacted]",
        ),
        (
            "AWS_SECRET_ACCESS_KEY=synth_aws_09",
            ("synth_aws_09",),
            "AWS_SECRET_ACCESS_KEY=[redacted]",
        ),
    ],
)
def test_redaction_closes_dict_cookie_quoted_folded_short_bearer_and_aws_leaks(
    sample, forbidden, expected
):
    """P0-2: 字典/JSON Cookie、引号/折行/无等号 Cookie、短 Bearer 与多词环境变量秘钥零泄露。"""
    once = redact_diagnostic(sample)
    for secret in forbidden:
        assert secret not in once
    assert once == expected
    assert redact_diagnostic(once) == once


@pytest.mark.contract
@pytest.mark.parametrize(
    "prose",
    [
        "Basic EPS_2026",
        "Basic Understanding",
        "Bearer shares",
        "bearer bond",
        "max_token=8192",
    ],
)
def test_redaction_preserves_financial_and_technical_prose(prose):
    """P1-4: 财务与技术正文里的普通词汇和 token 上限参数不被误脱敏。"""
    assert redact_diagnostic(prose) == prose


@pytest.mark.contract
@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("[Cookie: sid=secret_123]", "[Cookie: sid=[redacted]]"),
        ("[Cookie: sid=[REDACTED]]", "[Cookie: sid=[REDACTED]]"),
        ('api_key="[REDACTED]]"', 'api_key="[REDACTED]]"'),
        ('{"password": "[REDACTED]]"}', '{"password": "[REDACTED]]"}'),
        (
            "{'Cookie': 'a=synth_rep_12\\r\\n  b=synth_rep_13'}",
            "{'Cookie': 'a=[redacted]\\r\\n  b=[redacted]'}",
        ),
    ],
)
def test_redaction_preserves_brackets_and_uppercase_redacted_placeholders(sample, expected):
    """P1-4: 不吞掉外层右方括号，对大写 [REDACTED]] 与转义折行 Cookie 保持幂等。"""
    once = redact_diagnostic(sample)
    assert once == expected
    assert redact_diagnostic(once) == once


@pytest.mark.contract
@pytest.mark.parametrize(
    "payload",
    [
        "Authorization: Bearer tok_123456\n " + "\\" * 8000 + "x",
        "token" + " " * 4000 + "=" + " " * 4000 + '"' + "a" * 4000,
    ],
)
def test_redaction_resists_backslash_and_unclosed_quote_redos(payload):
    """Round-2 ReDoS 回归：反斜杠续行与未闭合引号键值对必须在 50ms 内线性完成。"""
    import time

    redact_diagnostic("warmup")
    started = time.perf_counter()
    redact_diagnostic(payload)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert elapsed_ms < 50.0, f"ReDoS regression: {elapsed_ms:.2f}ms"
