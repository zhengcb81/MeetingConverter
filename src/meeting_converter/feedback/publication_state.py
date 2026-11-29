"""Determine output status from recorded publication facts without performing I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

from . import schema


@dataclass(frozen=True)
class PublicationState:
    requested_mode: str
    visibility_unknown: bool
    was_reused: bool
    aborted: bool
    stage: str
    translator_unavailable: bool
    writer_results: Mapping[str, Optional[str]]
    fallback_engaged: bool

    def requested_expected(self) -> str:
        if self.was_reused:
            return schema.EXPECTED_REUSED
        if self.requested_mode == schema.MODE_ORIGINAL_ONLY:
            return schema.EXPECTED_ORIGINAL_CURRENT
        return schema.EXPECTED_ALL_CURRENT

    def requested_actual(self) -> str:
        if self.visibility_unknown:
            return schema.ACTUAL_UNKNOWN
        if self.was_reused:
            return schema.EXPECTED_REUSED
        original = self.writer_results.get(schema.ROLE_ORIGINAL)
        if original != schema.WRITER_COMMITTED:
            if self.stage == schema.STAGE_TRANSCRIPTION:
                return schema.ACTUAL_TRANSCRIPTION_FAILED
            if self.stage == schema.STAGE_TRANSLATION:
                return schema.ACTUAL_TRANSLATION_FAILED
            return schema.ACTUAL_WRITE_FAILED
        if self.requested_mode == schema.MODE_ORIGINAL_ONLY:
            return schema.EXPECTED_ORIGINAL_CURRENT
        if self.translator_unavailable:
            # 翻译被请求但翻译器没能创建：与“翻译运行了但失败”分开。
            return schema.ACTUAL_TRANSLATION_UNAVAILABLE
        translated = self.writer_results.get(schema.ROLE_TRANSLATED)
        bilingual = self.writer_results.get(schema.ROLE_BILINGUAL)
        if translated == schema.WRITER_COMMITTED and bilingual == schema.WRITER_COMMITTED:
            return schema.EXPECTED_ALL_CURRENT
        not_produced = (schema.WRITER_PREVIOUS_KEPT, schema.WRITER_ABSENT)
        if translated in not_produced and bilingual in not_produced:
            if translated == schema.WRITER_PREVIOUS_KEPT and bilingual == schema.WRITER_PREVIOUS_KEPT:
                return schema.ACTUAL_PREVIOUS_TRANSLATIONS
            if schema.WRITER_ABSENT in (translated, bilingual):
                if schema.WRITER_PREVIOUS_KEPT in (translated, bilingual):
                    return schema.ACTUAL_STALE_AND_MISSING
                return schema.ACTUAL_MISSING_TRANSLATIONS
        if schema.WRITER_PRESENCE_UNKNOWN in (translated, bilingual) and schema.WRITER_FAILED not in (translated, bilingual):
            return schema.ACTUAL_UNKNOWN
        return schema.ACTUAL_PARTIAL

    def publication_actual(self) -> str:
        if self.visibility_unknown:
            return schema.ACTUAL_UNKNOWN
        if self.was_reused:
            return schema.EXPECTED_REUSED
        if self.aborted:
            # 本轮被异常中止：终态是失败，不是部分完成。
            if self.stage == schema.STAGE_TRANSCRIPTION:
                return schema.ACTUAL_TRANSCRIPTION_FAILED
            if self.stage == schema.STAGE_TRANSLATION:
                return schema.ACTUAL_TRANSLATION_FAILED
            # 写盘失败：已经提交了部分目标就是“部分提交”，一个都没提交才是
            # “写入失败”。两件不同的事，因此两个不同的终态词。
            if self.writer_results.get(schema.ROLE_ORIGINAL) == schema.WRITER_COMMITTED:
                return schema.PUBLISHED_PARTIAL
            return schema.ACTUAL_WRITE_FAILED
        requested = self.requested_actual()
        if requested in (
            schema.ACTUAL_TRANSCRIPTION_FAILED,
            schema.ACTUAL_TRANSLATION_FAILED,
            schema.ACTUAL_WRITE_FAILED,
        ):
            return requested
        if requested == self.requested_expected():
            if self.fallback_engaged:
                # 产物与请求一致，但走的是降级路径：成功与降级同时成立。
                return schema.PUBLISHED_DEGRADED
            return schema.PUBLISHED_CURRENT
        if requested == schema.ACTUAL_PARTIAL:
            # 提交了部分目标，另一个 writer 失败。
            return schema.PUBLISHED_PARTIAL
        # 本轮没有产出译文：只剩上一版，或根本没有。
        return schema.PUBLISHED_INCOMPLETE
