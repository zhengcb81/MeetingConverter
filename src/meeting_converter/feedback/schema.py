"""Observation, output and diagnostic wire vocabulary and pure record identities."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Tuple

OBSERVATION_SCHEMA = "feedback-observation/1"
DETAIL_SCHEMA = "meeting-converter-feedback-detail/1"
DELIVERY_SCHEMA = "feedback-delivery-ready/1"
OWNER = "meeting-converter"
DISPOSITIONS = ("expected", "deviation", "unknown")


CHECK_ACTION_STARTED = "action-started"
CHECK_TRANSCRIPTION_STARTED = "transcription-started"
CHECK_ENGINE_FALLBACK = "engine-fallback"
CHECK_WRITER_PREFIX = "writer-"
CHECK_REQUESTED_OUTPUTS = "requested-outputs"
CHECK_PUBLICATION_OUTCOME = "publication-outcome"
CHECK_COST_RECEIPT = "cost-receipt"
CHECK_RUN_STARTED = "run-started"
CHECK_STARTUP_OUTCOME = "startup-outcome"
TERMINAL_CHECK_ID = CHECK_PUBLICATION_OUTCOME


ROLE_ORIGINAL = "original"
ROLE_TRANSLATED = "translated"
ROLE_BILINGUAL = "bilingual"
ROLES = (ROLE_ORIGINAL, ROLE_TRANSLATED, ROLE_BILINGUAL)


MODE_ORIGINAL_ONLY = "original_only"
MODE_TRANSLATED = "translated_and_bilingual"
EXPECTED_ORIGINAL_CURRENT = "original_current"
EXPECTED_ALL_CURRENT = "original_translated_bilingual_current"
EXPECTED_REUSED = "reused_existing"
ACTUAL_PREVIOUS_TRANSLATIONS = "previous_translations_only"
ACTUAL_STALE_AND_MISSING = "stale_and_missing_translations"
ACTUAL_MISSING_TRANSLATIONS = "missing_translations"
ACTUAL_TRANSLATION_UNAVAILABLE = "translation_unavailable"
ACTUAL_PARTIAL = "partial_current"
ACTUAL_WRITE_FAILED = "write_failed"
ACTUAL_TRANSCRIPTION_FAILED = "transcription_failed"
ACTUAL_TRANSLATION_FAILED = "translation_failed"
ACTUAL_UNKNOWN = "unknown"
PUBLISHED_CURRENT = "published_current"
PUBLISHED_PARTIAL = "published_partial"
PUBLISHED_INCOMPLETE = "published_incomplete"
PUBLISHED_DEGRADED = "published_degraded"
WRITER_COMMITTED = "committed_this_round"
WRITER_NOT_REQUESTED = "not_requested"
WRITER_NOT_RUN = "not_run"
WRITER_PREVIOUS_KEPT = "previous_kept"
WRITER_ABSENT = "absent"
WRITER_FAILED = "failed"
WRITER_PRESENCE_UNKNOWN = "presence_unknown"
ENGINE_STARTED = "engine_started"
ENGINE_NOT_STARTED = "engine_not_started"
COST_UNKNOWN = "cost_unknown"
USAGE_UNKNOWN_BASIS = "no_usage_receipt"
STAGE_TRANSCRIPTION = "transcription"
STAGE_TRANSLATION = "translation"
STAGE_OUTPUT = "output"
STAGE_PARSING = "parsing"
STAGE_INPUT = "input"
STAGE_OUTPUT_DIR = "output_dir"
STAGE_ENGINE_INIT = "engine_init"
STAGE_BATCH = "batch"
PIPELINE_ERROR_LOCATION = "core/pipeline.py#transcribe_one"
CLI_ERROR_LOCATION = "transcribe.py#main"
STARTUP_ACCEPTED = "accepted"
STARTUP_REQUEST_REJECTED = "request_rejected"
STARTUP_INITIALIZATION_FAILED = "initialization_failed"
STARTUP_LOCAL_IO_FAILED = "local_io_failed"
FALLBACK_EXPECTED = "primary_only"
FALLBACK_ENGAGED = "fallback_engaged"
FALLBACK_UNAVAILABLE = "fallback_unavailable"
ISSUE_STALE_OUTPUT = "stale-output-success"


def nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and value != ""


def now() -> str:
    """本轮运行的 UTC 时间戳（秒精度）。"""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def evidence_ref_for(input_id: str, role: Optional[str] = None) -> str:
    """本仓能解释的逻辑证据引用。"""
    if role:
        return f"mc-output/{input_id}/{role}"
    return f"mc-output/{input_id}"


def observation_identity(record: Mapping[str, Any]) -> Tuple[str, ...]:
    """一行观察的去重身份：位置 + 内容。"""
    return (
        str(record.get("owner", "")),
        str(record.get("run_id", "")),
        str(record.get("attempt_id", "")),
        str(record.get("step_id", "")),
        str(record.get("check_id", "")),
        str(record.get("expected", "")),
        str(record.get("actual", "")),
        str(record.get("disposition", "")),
    )


def details_identity(record: Mapping[str, Any]) -> str:
    """一条 details 记录的内容身份。"""
    raw = json.dumps(
        record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return "fb-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
