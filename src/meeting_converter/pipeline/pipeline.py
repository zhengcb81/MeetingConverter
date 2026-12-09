"""core/pipeline.py - 单文件转写主流程。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from ..core.atomic_io import WrittenOutput
from ..core.exceptions import TranslationError
from ..core.metrics import Timer, TranscribeMetrics
from ..engines.base import EngineEventSource, Segment
from ..feedback.file_evidence import file_fingerprint
from ..feedback.local_diagnostics import operation_scope, record_event, record_failure
from ..feedback.operation import begin_operation
from ..feedback.schema import (
    ROLE_BILINGUAL,
    ROLE_ORIGINAL,
    ROLE_TRANSLATED,
    STAGE_OUTPUT,
    STAGE_TRANSCRIPTION,
    STAGE_TRANSLATION,
)
from ..feedback.session import FeedbackSession
from ..pipeline.formatter import fmt_ts
from ..pipeline.output import (
    LoadedOriginal,
    OriginalFormatError,
    append_translation_checkpoint,
    clear_translation_checkpoint,
    load_original,
    load_translation_checkpoint,
    translation_checkpoint_path,
    write_bilingual,
    write_original,
    write_translated,
)

logger = logging.getLogger(__name__)


# ── 段落合并 ──────────────────────────────────────────────────────


class Paragraph:
    """转写段落，包含时间戳和文本。"""

    def __init__(self):
        self.start = 0.0
        self.end = 0.0
        self.segments: list[Segment] = []
        self.text = ""

    def add_segment(self, seg: Segment):
        if not self.segments:
            self.start = seg.start
        self.end = seg.end
        self.segments.append(seg)
        self.text += seg.text.strip() + " "

    def finalize(self):
        self.text = self.text.strip()


def merge_into_paragraphs(segments_iter, gap_threshold=2.0, max_chars=2000):
    """将 whisper 段落合并为更大的逻辑段落。"""
    paragraphs = []
    current = Paragraph()
    prev_end = 0.0
    sentence_enders = set(".!?。！？")

    for seg in segments_iter:
        text = seg.text.strip()
        if not text:
            continue
        gap = seg.start - prev_end if prev_end > 0 else 0
        cur_len = len(current.text)

        should_split = False
        if current.segments:
            if gap > gap_threshold:
                should_split = True
            elif current.text and current.text[-1] in sentence_enders and cur_len > 100:
                should_split = True
            elif cur_len + len(text) > max_chars:
                should_split = True

        if should_split:
            current.finalize()
            paragraphs.append(current)
            current = Paragraph()

        current.add_segment(Segment(start=seg.start, end=seg.end, text=text))
        prev_end = seg.end

    if current.segments:
        current.finalize()
        paragraphs.append(current)

    return paragraphs


# ── 主流程 ────────────────────────────────────────────────────────


def transcribe_one(
    engine,
    audio_path: Path,
    output_dir: Path,
    translator_obj=None,
    language: Optional[str] = None,
    timestamps: bool = False,
    initial_prompt: Optional[str] = None,
    company_context: str = "",
    corrections: Optional[dict] = None,
    merge_gap_sec: float = 2.0,
    paragraph_max_chars: int = 2000,
    force: bool = False,
    translate_requested: Optional[bool] = None,
    translator_ready: Optional[bool] = None,
    translator_error_type: Optional[str] = None,
    feedback_session: Optional[FeedbackSession] = None,
) -> Optional[dict]:
    """转写单个音频文件，返回结果摘要或 None（跳过时）。

    已有原文但缺译文/对照时，只补翻译：直接复用盘上的原文，不重跑 STT，
    因此不重复支付转写费用（原文的字节也不会被改写）。

    Args:
        engine: 转写引擎实例
        audio_path: 音频文件路径
        output_dir: 输出目录
        translator_obj: 翻译器实例（None 表示不翻译）
        language: 语言代码（None 表示自动检测）
        timestamps: 是否输出时间戳
        initial_prompt: 转写提示词
        company_context: 公司背景知识
        corrections: 纠正规则
        merge_gap_sec: 段落合并间隔（秒）
        paragraph_max_chars: 段落最大字符数
        force: 是否强制重新处理
        translate_requested: 用户是否请求了翻译；缺省时按旧口径从翻译器对象
            是否存在推导。显式传入时，翻译器缺席不再被当成主动关闭翻译。
        translator_ready: 翻译器是否真的创建成功（请求了翻译而创建失败时为
            False，反馈据此区分"翻译未运行"与"翻译运行了但失败"）。
        translator_error_type: 翻译器创建失败的脱敏异常类别。

    Returns:
        结果摘要 dict 或 None（文件已存在且未 force）
    """
    stem = audio_path.stem
    original_file = output_dir / f"{stem}_原文.txt"
    translated_file = output_dir / f"{stem}_翻译.txt"
    bilingual_file = output_dir / f"{stem}_中英对照.txt"
    checkpoint_file = translation_checkpoint_path(output_dir, stem)

    if translate_requested is None:
        translate_requested = translator_obj is not None
    if translator_ready is None:
        translator_ready = translator_obj is not None
    translator_unavailable = bool(translate_requested) and not translator_ready

    feedback = begin_operation(
        audio_path=audio_path,
        translate_requested=translate_requested,
        translator_ready=translator_ready,
        translator_error_type=translator_error_type,
        force=force,
        session=feedback_session,
    )
    feedback.start()
    identity = {"step_id": feedback.step_id, "input_id": feedback.input_id}
    record_event("file", "started", **identity)

    existing_original = (not force) and original_file.exists()
    # 已有原文但缺译文或对照：只补翻译，跳过 STT，不重付转写费用。
    # 断点台账还在时同样续跑：上一轮被强杀，已付费的译文不能作废。
    resume_translation = (
        existing_original
        and translate_requested
        and translator_obj is not None
        and (
            not (translated_file.exists() and bilingual_file.exists())
            or checkpoint_file.exists()
        )
    )

    if existing_original and not resume_translation:
        logger.info(f"跳过 (已完成): {audio_path.name}")
        feedback.note_engine_not_started()
        feedback.note_reuse(translated_file, bilingual_file)
        feedback.finish()
        feedback.flush()
        record_event("file", "reused", **identity)
        return None

    resumed: Optional[LoadedOriginal] = None
    if resume_translation:
        try:
            candidate = load_original(original_file)
        except (OSError, UnicodeError, OriginalFormatError) as exc:
            # 读不回原文就老实重跑整轮：不能拿半对的原文去翻译。
            record_failure(
                "original_reuse",
                exc,
                notice=(logger, f"已有原文无法复用，回退完整转写: {type(exc).__name__}"),
            )
            resume_translation = False
        else:
            resumed = candidate
            feedback.note_engine_not_started()
            logger.info(
                f"复用已有原文，跳过转写: {audio_path.name} ({len(resumed.paragraphs)} 段)"
            )

    logger.info(f"\n{'=' * 60}")
    logger.info(f"{'续译' if resume_translation else '转写'}: {audio_path.name}")
    logger.info(f"{'=' * 60}")

    total_timer = Timer()
    metrics = TranscribeMetrics(filename=audio_path.name)

    try:
        with total_timer:
            stt_timer = Timer()
            try:
                with stt_timer:
                    if resumed is not None:
                        # 已有原文：直接用它跑翻译，引擎一次都不调用。
                        paragraphs = resumed.paragraphs
                        lang = resumed.language
                        lang_prob = resumed.language_probability
                        duration = resumed.duration
                        logger.info(
                            f"语言: {lang} ({lang_prob:.1%})  时长: {fmt_ts(duration)}"
                        )
                    else:
                        feedback.set_stage(STAGE_TRANSCRIPTION)
                        feedback.note_engine_started()
                        with operation_scope(feedback.step_id, feedback.input_id):
                            record_event("transcription", "invoking")
                            result = engine.transcribe(
                                str(audio_path), language=language, initial_prompt=initial_prompt,
                            )
                            record_event("transcription", "completed")
                        lang, lang_prob, duration = (
                            result.language,
                            result.language_probability,
                            result.duration,
                        )
                        logger.info(f"语言: {lang} ({lang_prob:.1%})  时长: {fmt_ts(duration)}")

                        if result.paragraph_level:
                            paragraphs = result.segments
                        else:
                            logger.info("合并段落...")
                            paragraphs = merge_into_paragraphs(
                                result.segments,
                                gap_threshold=merge_gap_sec,
                                max_chars=paragraph_max_chars,
                            )
                    # 段落数与字数在计时区间内如实记账：失败路径上的步骤日志
                    # 因此仍然是这一轮的真实事实，而不是一片 0。
                    metrics.paragraphs = len(paragraphs)
                    metrics.text_length = sum(len(para.text) for para in paragraphs)
            finally:
                # 引擎抛错时耗时照样记账：失败路径的步骤日志说得清工作了多久，
                # 消费方因此能区分“立刻失败”与“干了一会儿才失败”。
                metrics.stt_elapsed = stt_timer.elapsed
            # 主失败/回退事实在计时器关闭后取走：只搬内存结构，不占计时区间。
            _drain_engine_events(engine, feedback)
            metrics.duration = duration
            logger.info(f"转写完成: {len(paragraphs)} 段, {stt_timer.elapsed:.1f}秒")

            # 原文先落盘：转写已经付费，先把它写下来，翻译这一段被强杀时
            # 冷恢复只需要补译文，不必再付一次转写。
            meta = {
                "filename": audio_path.name,
                "language": lang,
                "language_prob": lang_prob,
                "duration": duration,
                "elapsed": metrics.stt_elapsed,
                "company_name": company_context.split("\n")[0] if company_context else "",
                "translator_model": translator_obj.model if translator_obj else "N/A",
            }

            output_timer = Timer()
            try:
                with output_timer:
                    feedback.set_stage(STAGE_OUTPUT)
                    record_event("output", "writing", **identity)
                    orig = output_dir / f"{stem}_原文.txt"
                    if resume_translation:
                        # 原文沿用上一轮：这一轮的原文就是盘上这份，
                        # 译文与它对齐，字节不改写。
                        feedback.note_writer_committed(
                            ROLE_ORIGINAL, _existing_witness(original_file)
                        )
                        record_event("output", "reused", role=ROLE_ORIGINAL, **identity)
                        logger.info(f"  原文: {orig}")
                    else:
                        try:
                            witness = write_original(orig, paragraphs, meta, timestamps, receipt=feedback.enabled)
                        except BaseException as exc:
                            # 连 BaseException 也记这一行：写盘中被打断时消费方
                            # 仍能看到这个角色的失败事实，异常照常向上抛。
                            feedback.note_writer_failed(ROLE_ORIGINAL, orig, exc)
                            raise
                        feedback.note_writer_committed(ROLE_ORIGINAL, witness)
                        record_event("output", "committed", role=ROLE_ORIGINAL, **identity)
                        logger.info(f"  原文: {orig}")
            finally:
                metrics.output_elapsed = output_timer.elapsed

            # 翻译
            translations = None
            translation_failed = False
            paid_total = 0
            if translator_obj:
                logger.info(
                    f"\n翻译中 (DeepSeek {translator_obj.model}, "
                    f"公司: {company_context.split(chr(10))[0] if company_context else '无'})"
                )
                feedback.set_stage(STAGE_TRANSLATION)
                record_event("translation", "invoking", **identity)
                sources = [para.text for para in paragraphs]
                # 台账里已经付过费的段落不再请求：冷恢复只补没付过的段落。
                already_paid = load_translation_checkpoint(checkpoint_file, sources)
                newly_paid = 0

                def _record_paid(index: int, translation: str) -> None:
                    nonlocal newly_paid
                    append_translation_checkpoint(
                        checkpoint_file, index, sources[index], translation
                    )
                    newly_paid += 1

                trans_timer = Timer()
                try:
                    with trans_timer:
                        try:
                            with operation_scope(feedback.step_id, feedback.input_id):
                                translations = translator_obj.translate_paragraphs(
                                    sources,
                                    company_context=company_context,
                                    corrections=corrections,
                                    progress_callback=lambda c, n: logger.info(f"  翻译: {c}/{n}"),
                                    completed=already_paid,
                                    on_completed=_record_paid,
                                )
                        except TranslationError as e:
                            message = f"翻译失败，跳过翻译文件: {type(e).__name__}"
                            with operation_scope(feedback.step_id, feedback.input_id):
                                record_failure("translation", e, notice=(logger, message))
                            feedback.note_error(e)
                            translations = None
                            translation_failed = True
                finally:
                    metrics.translate_elapsed = trans_timer.elapsed
                paid_total = len(already_paid) + newly_paid
                if translations is not None:
                    record_event("translation", "completed", **identity)
                    logger.info(f"翻译完成: {trans_timer.elapsed:.1f}秒")

            # 输出
            output_timer = Timer()
            try:
                with output_timer:
                    feedback.set_stage(STAGE_OUTPUT)
                    record_event("output", "writing", **identity)
                    if translations is None:
                        if translation_failed:
                            # 本轮没有产出译文与对照：旧件仍在，或根本没有。
                            logger.info("  翻译失败，跳过翻译和中英对照文件")
                            feedback.note_writer_not_produced(ROLE_TRANSLATED, translated_file)
                            feedback.note_writer_not_produced(ROLE_BILINGUAL, bilingual_file)
                        elif translator_unavailable:
                            # 翻译被请求但翻译器没能创建：翻译从未运行。
                            logger.info("  翻译未运行（翻译器不可用），跳过翻译和中英对照文件")
                            feedback.note_writer_not_run(ROLE_TRANSLATED)
                            feedback.note_writer_not_run(ROLE_BILINGUAL)
                        else:
                            logger.info("  未启用翻译，跳过翻译和中英对照文件")
                            feedback.note_writer_not_requested(ROLE_TRANSLATED)
                            feedback.note_writer_not_requested(ROLE_BILINGUAL)
                    else:
                        tr = output_dir / f"{stem}_翻译.txt"
                        try:
                            witness = write_translated(tr, paragraphs, translations, meta, timestamps, receipt=feedback.enabled)
                        except BaseException as exc:
                            feedback.note_writer_failed(ROLE_TRANSLATED, tr, exc)
                            raise
                        feedback.note_writer_committed(ROLE_TRANSLATED, witness)
                        record_event("output", "committed", role=ROLE_TRANSLATED, **identity)
                        logger.info(f"  翻译: {tr}")

                        bi = output_dir / f"{stem}_中英对照.txt"
                        try:
                            witness = write_bilingual(bi, paragraphs, translations, meta, timestamps, receipt=feedback.enabled)
                        except BaseException as exc:
                            feedback.note_writer_failed(ROLE_BILINGUAL, bi, exc)
                            raise
                        feedback.note_writer_committed(ROLE_BILINGUAL, witness)
                        record_event("output", "committed", role=ROLE_BILINGUAL, **identity)
                        logger.info(f"  对照: {bi}")
                        if paid_total >= len(paragraphs):
                            # 每一段都付过费且已经落盘：台账不再需要，
                            # 删掉它，输出目录只剩产品文件。
                            clear_translation_checkpoint(checkpoint_file)
            finally:
                # writer 抛错时输出耗时照样记账：失败路径的步骤日志因此仍然
                # 说得清这一轮做了什么。
                metrics.output_elapsed += output_timer.elapsed

        metrics.total_elapsed = total_timer.elapsed
        logger.info(f"性能: {metrics.summary()}")
        feedback.finish(_metric_snapshot(metrics))
        record_event("file", "completed", **identity)
    except Exception as exc:
        # 异常终态是可知的：按阶段给出失败原因。
        metrics.total_elapsed = total_timer.elapsed
        _drain_engine_events(engine, feedback)
        feedback.note_abort()
        feedback.note_error(exc)
        feedback.finish(_metric_snapshot(metrics))
        with operation_scope(feedback.step_id, feedback.input_id):
            record_failure("file", exc)
        raise
    except BaseException as exc:
        # 被中止：没有可信终态，终态保留 unknown。
        metrics.total_elapsed = total_timer.elapsed
        _drain_engine_events(engine, feedback)
        feedback.mark_unknown()
        feedback.note_error(exc)
        feedback.finish(_metric_snapshot(metrics))
        record_event("file", "unconfirmed", **identity)
        raise
    finally:
        # 此刻没有任何计时器打开：旁路自身的写入耗时不进任何被发布的字段，
        # 启用与禁用两次运行的产物字节因此一致。
        feedback.flush()

    return {
        "input": str(audio_path),
        "paragraphs": metrics.paragraphs,
        "language": lang,
        "duration": duration,
        "elapsed": metrics.total_elapsed,
        "text_length": metrics.text_length,
        "rtf": metrics.rtf,
    }


# ── 反馈辅助 ──────────────────────────────────────────────────────


def _existing_witness(path: Path) -> Optional[WrittenOutput]:
    """盘上已有产物的字节凭据：复用原文时报的就是这份文件的真实指纹。"""
    digest, size = file_fingerprint(path)
    if digest is None or size is None:
        return None
    return WrittenOutput(digest, size)


def _drain_engine_events(engine, feedback) -> None:
    """把任意实现引擎公开事件协议的降级事实交给反馈投影。"""
    if not isinstance(engine, EngineEventSource):
        return
    try:
        events = engine.drain_engine_events()
    except Exception as exc:
        record_failure("engine_event_projection", exc)
        return
    if events:
        feedback.note_engine_events(events)


def _metric_snapshot(metrics: TranscribeMetrics) -> dict:
    """本轮 metrics 的投影：只给旁路，不新增业务状态库。"""
    return {
        "paragraphs": metrics.paragraphs,
        "duration": metrics.duration,
        "stt_elapsed": metrics.stt_elapsed,
        "translate_elapsed": metrics.translate_elapsed,
        "output_elapsed": metrics.output_elapsed,
        "total_elapsed": metrics.total_elapsed,
        "text_length": metrics.text_length,
    }
