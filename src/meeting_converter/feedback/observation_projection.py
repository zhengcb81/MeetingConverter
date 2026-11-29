"""Project already observed writer and fallback outcomes into wire rows."""

from __future__ import annotations

from typing import Any, Iterator, Mapping

from . import schema


def writer_rows(
    *, input_id: str, step_id: str, requested_mode: str,
    writers: Mapping[str, Mapping[str, Any]], details: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for role in schema.ROLES:
        entry = writers.get(role)
        if entry is None:
            continue
        expected = (
            schema.WRITER_NOT_REQUESTED
            if role != schema.ROLE_ORIGINAL and requested_mode == schema.MODE_ORIGINAL_ONLY
            else schema.WRITER_COMMITTED
        )
        actual = entry["result"]
        disposition = (
            "unknown" if actual == schema.WRITER_PRESENCE_UNKNOWN
            else "expected" if expected == actual else "deviation"
        )
        yield {
            "step_id": step_id,
            "check_id": f"{schema.CHECK_WRITER_PREFIX}{role}",
            "expected": expected,
            "actual": actual,
            "disposition": disposition,
            "evidence_ref": schema.evidence_ref_for(input_id, role),
            "details": details,
        }


def fallback_row(
    *, input_id: str, step_id: str, unavailable: bool, details: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "step_id": step_id,
        "check_id": schema.CHECK_ENGINE_FALLBACK,
        "expected": schema.FALLBACK_EXPECTED,
        "actual": schema.FALLBACK_UNAVAILABLE if unavailable else schema.FALLBACK_ENGAGED,
        "disposition": "deviation",
        "evidence_ref": schema.evidence_ref_for(input_id),
        "details": details,
    }
