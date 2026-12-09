"""core/output.py - 三文件输出逻辑（完整性安全写入）。

输出完整性边界：

- 译文/双语 writer 在任何写盘动作之前校验段落数与译文数一致，
  不一致抛 ``OutputCountMismatchError``（含 expected/actual），
  不再依赖 ``zip`` 静默丢弃多出的尾段；
- 三个 writer 都先在内存中完整渲染，再写入同目录临时文件，
  flush/close 成功后用 ``os.replace`` 原子替换目标；渲染、写入或
  替换任一阶段失败都会尽力删除临时文件并保留目标旧字节（close
  自身失败时强关底层 fd 再清理；极端情况下仍可能残留临时文件，
  但目标旧字节始终不受影响）；
- 只保证单文件原子性：三个输出文件之间没有跨文件事务。pipeline
  按原文→翻译→对照顺序调用，任一文件替换成功后后续文件失败时，
  已替换的文件保持新内容、失败文件保持旧内容，调用方需要整体重跑。
"""

from __future__ import annotations

import json
import re
from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from ..core.atomic_io import WrittenOutput, atomic_write_text
from ..core.paths import windows_long_path
from ..feedback.diagnostic_storage import append_jsonl
from .formatter import fmt_ts

#: 原文文件的头部分隔线：writer 写出的原文以它开头的那一段为准。
_HEADER_SEPARATOR = "=" * 60
_TIMESTAMP_LINE = re.compile(r"^\[(\d+:\d{2}:\d{2}) -> (\d+:\d{2}:\d{2})\]$")
_LANGUAGE_LINE = re.compile(r"^(.*?)\s*\(([0-9]+(?:\.[0-9]+)?)%\)$")
_CLOCK_LINE = re.compile(r"^(\d+):([0-5][0-9]):([0-5][0-9])$")

#: 译文断点台账的目录名：与产品文件同树，用点前缀让常规列举看不见它。
_CHECKPOINT_DIRNAME = ".mc-translation"


class OutputCountMismatchError(ValueError):
    """translations 数量与段落数不一致；expected=段落数，actual=译文数。"""

    def __init__(self, expected: int, actual: int):
        super().__init__(
            f"translations 数量与段落数不一致: expected {expected}, actual {actual}"
        )
        self.expected = expected
        self.actual = actual


def _check_paired_lengths(paragraphs: list, translations: List[str]) -> None:
    expected = len(paragraphs)
    actual = len(translations)
    if expected != actual:
        raise OutputCountMismatchError(expected, actual)


def _render_original(paragraphs: list, meta: dict, timestamps: bool) -> str:
    lines = [
        f"音频文件: {meta['filename']}\n",
        f"检测语言: {meta['language']} ({meta['language_prob']:.1%})\n",
        f"音频时长: {fmt_ts(meta['duration'])}\n",
        f"段落数量: {len(paragraphs)}\n",
        f"转写时间: {meta['elapsed']:.1f}秒\n",
        f"{'=' * 60}\n\n",
    ]
    for para in paragraphs:
        if timestamps:
            lines.append(f"[{fmt_ts(para.start)} -> {fmt_ts(para.end)}]\n")
        lines.append(para.text + "\n\n")
    return "".join(lines)


def _render_translated(
    paragraphs: list, translations: List[str], meta: dict, timestamps: bool
) -> str:
    _check_paired_lengths(paragraphs, translations)
    lines = [
        f"音频文件: {meta['filename']}\n",
        f"翻译引擎: DeepSeek ({meta.get('translator_model', 'N/A')})\n",
        f"公司背景: {meta.get('company_name', '未识别')}\n",
        f"{'=' * 60}\n\n",
    ]
    for para, trans in zip(paragraphs, translations):
        if timestamps:
            lines.append(f"[{fmt_ts(para.start)} -> {fmt_ts(para.end)}]\n")
        lines.append(trans + "\n\n")
    return "".join(lines)


def _render_bilingual(
    paragraphs: list, translations: List[str], meta: dict, timestamps: bool
) -> str:
    _check_paired_lengths(paragraphs, translations)
    lines = [
        f"音频文件: {meta['filename']}\n",
        f"翻译引擎: DeepSeek ({meta.get('translator_model', 'N/A')})\n",
        f"公司背景: {meta.get('company_name', '未识别')}\n",
        f"{'=' * 60}\n\n",
    ]
    for para, trans in zip(paragraphs, translations):
        if timestamps:
            lines.append(f"[{fmt_ts(para.start)} -> {fmt_ts(para.end)}]\n")
        lines.append(f"【原文】\n{para.text}\n\n")
        lines.append(f"【中文】\n{trans}\n\n")
        lines.append(f"{'- ' * 30}\n\n")
    return "".join(lines)


def write_original(
    path: Path,
    paragraphs: list,
    meta: dict,
    timestamps: bool = False,
    *,
    receipt: bool = False,
) -> Optional[WrittenOutput]:
    """写入原文文件。渲染失败或写盘失败都不改动目标旧文件。"""
    content = _render_original(paragraphs, meta, timestamps)
    return atomic_write_text(Path(path), content, receipt=receipt)


def write_translated(
    path: Path,
    paragraphs: list,
    translations: List[str],
    meta: dict,
    timestamps: bool = False,
    *,
    receipt: bool = False,
) -> Optional[WrittenOutput]:
    """写入翻译文件。段落数与译文数不一致时在任何写盘前抛错。"""
    content = _render_translated(paragraphs, translations, meta, timestamps)
    return atomic_write_text(Path(path), content, receipt=receipt)


def write_bilingual(
    path: Path,
    paragraphs: list,
    translations: List[str],
    meta: dict,
    timestamps: bool = False,
    *,
    receipt: bool = False,
) -> Optional[WrittenOutput]:
    """写入中英对照文件。段落数与译文数不一致时在任何写盘前抛错。"""
    content = _render_bilingual(paragraphs, translations, meta, timestamps)
    return atomic_write_text(Path(path), content, receipt=receipt)


# ── 读回已有原文 ──────────────────────────────────────────────────


class OriginalFormatError(ValueError):
    """已有原文文件不是本仓写出的原文格式。"""


@dataclass(frozen=True)
class LoadedParagraph:
    """从已有原文文件读回的一段。"""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class LoadedOriginal:
    """已有原文文件的内容：头部元信息与段落。"""

    filename: str
    language: str
    language_probability: float
    duration: float
    elapsed: float
    paragraphs: List[LoadedParagraph]


def load_original(path: Path) -> LoadedOriginal:
    """读回本仓写出的原文文件，供断点续译复用已有段落。

    只认本仓自己的原文格式：头部分隔线在、头部字段可解析、段落数与头部
    一致时才返回。任何对不上都抛 ``OriginalFormatError``，由调用方回退到
    完整重跑，而不是拿一份半对的原文去翻译。
    """
    content = Path(path).read_text(encoding="utf-8")
    header, separator, body = content.partition(_HEADER_SEPARATOR + "\n")
    if not separator:
        raise OriginalFormatError("原文文件缺少本仓的头部分隔线")
    fields = {}
    for line in header.splitlines():
        key, _, value = line.partition(":")
        if key.strip():
            fields[key.strip()] = value.strip()
    language, probability = _parse_language(fields.get("检测语言", ""))
    duration = _parse_clock(fields.get("音频时长", ""))
    elapsed = _parse_elapsed(fields.get("转写时间", ""))
    expected = _parse_count(fields.get("段落数量", ""))
    blocks = [block for block in body.strip("\n").split("\n\n") if block.strip()]
    if len(blocks) != expected:
        raise OriginalFormatError("原文文件的段落数与头部不一致")
    return LoadedOriginal(
        filename=fields.get("音频文件", ""),
        language=language,
        language_probability=probability,
        duration=duration,
        elapsed=elapsed,
        paragraphs=[_parse_block(block) for block in blocks],
    )


def _parse_block(block: str) -> LoadedParagraph:
    """一段原文：带时间戳时首行是时间戳，其余行是正文。"""
    lines = block.split("\n")
    if len(lines) > 1:
        match = _TIMESTAMP_LINE.match(lines[0])
        if match:
            return LoadedParagraph(
                start=_parse_clock(match.group(1)),
                end=_parse_clock(match.group(2)),
                text="\n".join(lines[1:]),
            )
    return LoadedParagraph(start=0.0, end=0.0, text=block)


# ── 译文断点台账 ────────────────────────────────────────────────────────
# 一段译文一旦付过费就必须留在盘上：进程被杀之后，冷恢复只补没有付过费
# 的段落。台账逐段落追加（append + fsync），所以被强杀的运行最多丢掉
# 最后一段，已写下的段落不会丢。


def translation_checkpoint_path(output_dir: Path, stem: str) -> Path:
    """One recording's translation ledger, kept beside the products."""
    return Path(output_dir) / _CHECKPOINT_DIRNAME / f"{stem}.jsonl"


def _paragraph_digest(text: str) -> str:
    """The identity of one source paragraph: a resumed record must match it."""
    return sha256(text.encode("utf-8")).hexdigest()


def load_translation_checkpoint(path: Path, sources: Sequence[str]) -> Dict[int, str]:
    """Read the paid translations whose source paragraph still matches.

    A line a killed run left half-written is skipped instead of failing the
    whole recovery: the ledger stays usable and only the paragraphs that
    were never paid for are requested again.
    """
    completed: Dict[int, str] = {}
    try:
        raw = windows_long_path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return completed
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        index = record.get("index")
        digest = record.get("digest")
        translation = record.get("translation")
        if isinstance(index, bool) or not isinstance(index, int) or not isinstance(digest, str):
            continue
        if not isinstance(translation, str) or index < 0 or index >= len(sources):
            continue
        if digest != _paragraph_digest(sources[index]):
            continue
        completed[index] = translation
    return completed


def append_translation_checkpoint(path: Path, index: int, source: str, translation: str) -> None:
    """Record one paid paragraph before the next request goes out."""
    record = {"index": index, "digest": _paragraph_digest(source), "translation": translation}
    line = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    append_jsonl(Path(path), line)


def clear_translation_checkpoint(path: Path) -> None:
    """Drop the ledger once every paragraph is paid for and written out."""
    target = windows_long_path(path)
    for candidate in (target, target.with_name(target.name + ".lock")):
        with suppress(OSError):
            candidate.unlink()


def _parse_language(value: str) -> tuple:
    matched = _LANGUAGE_LINE.match(value)
    if not matched:
        raise OriginalFormatError("原文文件缺少可解析的检测语言")
    return matched.group(1), float(matched.group(2)) / 100


def _parse_clock(value: str) -> float:
    matched = _CLOCK_LINE.match(value)
    if not matched:
        raise OriginalFormatError("原文文件缺少可解析的时长")
    hours, minutes, seconds = (int(part) for part in matched.groups())
    return hours * 3600 + minutes * 60 + seconds


def _parse_elapsed(value: str) -> float:
    if not value.endswith("秒"):
        raise OriginalFormatError("原文文件缺少可解析的转写时间")
    seconds = _parse_number(value[:-1])
    if seconds is None:
        raise OriginalFormatError("原文文件缺少可解析的转写时间")
    return seconds


def _parse_count(value: str) -> int:
    text = value.strip()
    if not text or not text.isdigit():
        raise OriginalFormatError("原文文件缺少可解析的段落数量")
    return int(text)


def _parse_number(value: str) -> Optional[float]:
    """只认不带符号的十进制数字：其他写法一律当作缺字段。"""
    text = value.strip()
    if not text or not text.replace(".", "", 1).isdigit():
        return None
    return float(text)
