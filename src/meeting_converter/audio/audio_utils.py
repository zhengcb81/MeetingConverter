"""audio_utils.py - 音频格式检测、大小估算、静音切片（用于 MiMo 长音频处理）。"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from ..core.config import DEFAULT_FFPROBE_TIMEOUT, DEFAULT_MIMO_MAX_BASE64_MB
from ..core.exceptions import AudioProcessError, EngineError
from .local_input import run_local_media

logger = logging.getLogger(__name__)

MIMO_SUPPORTED = {"wav", "mp3"}
MAX_BASE64_MB = DEFAULT_MIMO_MAX_BASE64_MB


def detect_format(path) -> Optional[str]:
    """检测音频格式，返回 MiMo 支持的格式名或 None。"""
    ext = Path(path).suffix.lower().lstrip(".")
    return ext if ext in MIMO_SUPPORTED else None


@dataclass(frozen=True)
class AudioProbe:
    format: str
    duration: Optional[float]
    codec: Optional[str] = None


@contextmanager
def prepare_mimo_audio(
    path: str,
    *,
    timeout: float = DEFAULT_FFPROBE_TIMEOUT,
    max_base64_mb: float = MAX_BASE64_MB,
) -> Iterator[Tuple[str, Optional[str], float]]:
    """Yield a provider-compatible recording and duration, preserving the original.

    The format stays unknown when the probe is unavailable: the caller then
    falls back to the provider's default media type.
    """
    # 体积先判：限额内的原生格式本来就不需要切分，ffprobe 只用来补时长，
    # 因此它对限额内的音频是尽力而为，而不是准入条件。
    single_request = _fits_single_request(path, max_base64_mb=max_base64_mb)
    stage = "duration_probe" if detect_format(path) else "prepare_media"
    try:
        source = _probe_audio(path, timeout=timeout, stage=stage)
    except AudioProcessError as exc:
        if exc.reason != "unavailable" or not single_request:
            raise
        # 本机没有 ffprobe：限额内的原生音频照常送出，时长按未知记。
        logger.info("ffprobe 不可用：按未知时长直接送出限额内的原生音频")
        yield path, detect_format(path), 0.0
        return
    # FFmpeg's mp3 demuxer also recognizes MPEG Layer I and II streams.
    native = source.format == "wav" or (source.format == "mp3" and source.codec == "mp3")
    if native and source.duration is not None:
        yield path, source.format, source.duration
        return

    with tempfile.TemporaryDirectory(prefix="meeting_audio_") as directory:
        prepared = Path(directory) / "audio.mp3"
        try:
            conversion = run_local_media(
                ["ffmpeg", "-v", "error", "-nostdin"], path,
                ["-map", "0:a:0", "-map_metadata", "-1", "-c:a", "libmp3lame", str(prepared)],
                format_name=source.format,
            )
        except OSError as exc:
            raise AudioProcessError("Cannot start ffmpeg", "prepare_media") from exc
        if conversion.returncode or not prepared.is_file() or not prepared.stat().st_size:
            raise AudioProcessError(
                f"ffmpeg cannot extract audio (exit={conversion.returncode})",
                "prepare_media",
                conversion.returncode,
            )
        duration = source.duration
        if duration is None:
            duration = get_audio_duration(prepared, timeout=timeout)
        yield str(prepared), "mp3", duration


def estimate_base64_size_mb(path) -> float:
    """Estimate bytes after Base64 encoding, in MiB."""
    size = os.path.getsize(path)
    return size * 4 / 3 / (1024 * 1024)


def _fits_single_request(path, *, max_base64_mb: float = MAX_BASE64_MB) -> bool:
    """原生格式且体积在单次请求限额内：不必切分，也不必知道时长。"""
    return detect_format(path) is not None and estimate_base64_size_mb(path) <= max_base64_mb


def _probe_audio(path, *, timeout: float, stage: str) -> AudioProbe:
    try:
        result = run_local_media(
            ["ffprobe", "-v", "error"], path,
            ["-select_streams", "a:0", "-show_entries", "format=format_name,duration:stream=index,codec_name",
             "-of", "json"], timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioProcessError("ffprobe timed out", stage, process="ffprobe") from exc
    except OSError as exc:
        raise AudioProcessError(
            "Cannot start ffprobe", stage, process="ffprobe", reason="unavailable"
        ) from exc
    if result.returncode != 0:
        raise AudioProcessError(
            f"ffprobe cannot inspect audio (exit={result.returncode})",
            stage, result.returncode, process="ffprobe",
        )
    try:
        info = json.loads(result.stdout)
        format_name = info["format"]["format_name"]
        streams = info.get("streams")
        if not isinstance(streams, list) or not streams or not isinstance(streams[0], dict):
            raise ValueError("An identified audio stream is required")
        if not isinstance(format_name, str) or not format_name:
            raise ValueError("An identified container is required")
        duration_value = info["format"].get("duration")
        duration = None if duration_value in (None, "N/A") else float(duration_value)
        if duration is not None and (not math.isfinite(duration) or duration < 0):
            raise ValueError("Invalid audio duration")
    except (KeyError, TypeError, ValueError) as exc:
        raise AudioProcessError(
            "ffprobe did not identify usable audio", stage, result.returncode, process="ffprobe",
        ) from exc
    return AudioProbe(format_name, duration, streams[0].get("codec_name"))


def get_audio_duration(path, *, timeout: float = DEFAULT_FFPROBE_TIMEOUT) -> float:
    """Read the duration of a single local recording using a bounded process."""
    result = _probe_audio(path, timeout=timeout, stage="duration_probe")
    if result.duration is None:
        raise AudioProcessError("ffprobe did not report a duration", "duration_probe", process="ffprobe")
    return result.duration


def _parse_silence_starts(stderr_output: str) -> List[float]:
    """解析 ffmpeg silencedetect 输出，返回静音起点时间戳列表。"""
    starts = []
    for m in re.finditer(r"silence_start:\s*([\d.]+)", stderr_output):
        starts.append(float(m.group(1)))
    return starts


def _choose_split_points(
    silence_starts: List[float],
    total_duration: float,
    max_chunk_duration: float,
) -> List[Tuple[float, float]]:
    """根据静音点和最大片段时长选择切分点，每个片段不超过 max_chunk_duration。"""
    if total_duration <= max_chunk_duration:
        return [(0.0, total_duration)]

    chunks: List[Tuple[float, float]] = []
    chunk_start = 0.0
    while total_duration - chunk_start > max_chunk_duration:
        target = chunk_start + max_chunk_duration
        best = None
        for ts in silence_starts:
            if ts <= chunk_start:
                continue
            if ts > target:
                break
            best = ts
        if best is not None:
            chunks.append((chunk_start, best))
            chunk_start = best
        else:
            chunks.append((chunk_start, target))
            chunk_start = target
    chunks.append((chunk_start, total_duration))
    return chunks


def _estimate_max_chunk_duration(
    path, total_duration: float, max_size_mb: float = MAX_BASE64_MB
) -> float:
    """根据文件大小与时长估算不超过 max_size_mb 的最大片段时长。"""
    file_size = os.path.getsize(path)
    bytes_per_sec = file_size / total_duration if total_duration > 0 else 0
    if bytes_per_sec == 0:
        return total_duration
    max_bytes = max_size_mb * 1024 * 1024 * 3 / 4
    return max(max_bytes / bytes_per_sec, 1.0)


def split_by_silence(
    path,
    max_size_mb: float = MAX_BASE64_MB,
    *,
    total_duration: Optional[float] = None,
    output_format: Optional[str] = None,
) -> List[Tuple[Path, float, float]]:
    """按静音点切分音频，返回 [(临时文件路径, start, end), ...]。"""
    if total_duration is None:
        total_duration = get_audio_duration(path)
    max_chunk_duration = _estimate_max_chunk_duration(path, total_duration, max_size_mb)

    if total_duration <= max_chunk_duration:
        return [(Path(path), 0.0, total_duration)]

    detect = run_local_media(
        ["ffmpeg", "-nostdin"], path, ["-af", "silencedetect=noise=-30dB:d=0.5", "-f", "null", "-"],
        format_name=output_format,
    )
    silence_starts: List[float] = []
    if detect.returncode:
        # 静音检测失败不是准入条件：退回均匀切分，整轮照常完成。
        logger.info("静音检测失败 (exit=%s)：回退均匀切分", detect.returncode)
    else:
        silence_starts = _parse_silence_starts(detect.stderr.decode("utf-8", errors="replace"))

    if not silence_starts:
        silence_starts = [
            max_chunk_duration * (i + 1)
            for i in range(int(total_duration / max_chunk_duration))
            if max_chunk_duration * (i + 1) < total_duration
        ]

    chunks = _choose_split_points(silence_starts, total_duration, max_chunk_duration)
    result: List[Tuple[Path, float, float]] = []
    src_ext = f".{output_format}" if output_format else Path(path).suffix
    complete = False
    try:
        for i, (start, end) in enumerate(chunks):
            tmp_fd, tmp_path = tempfile.mkstemp(suffix=src_ext, prefix=f"mimo_chunk_{i}_")
            tmp = Path(tmp_path)
            result.append((tmp, start, end))
            os.close(tmp_fd)
            cut = run_local_media(
                ["ffmpeg", "-nostdin", "-y", "-ss", str(start), "-to", str(end)], path,
                ["-c", "copy", str(tmp)], format_name=output_format,
            )
            if cut.returncode:
                raise AudioProcessError(f"ffmpeg 切片失败 (exit={cut.returncode})", "segment", cut.returncode)
            if not tmp.stat().st_size:
                # -c copy 切出空块：退回重编码再取一次同一个区间。
                cut = run_local_media(
                    ["ffmpeg", "-nostdin", "-y", "-ss", str(start), "-to", str(end)], path,
                    ["-acodec", "libmp3lame", str(tmp)], format_name=output_format,
                )
                if cut.returncode:
                    raise AudioProcessError(
                        f"ffmpeg 切片失败 (exit={cut.returncode})", "segment", cut.returncode
                    )
                if not tmp.stat().st_size:
                    raise EngineError("ffmpeg 切片为空")
        complete = True
        return result
    finally:
        if not complete:
            cleanup_chunks(result)


def cleanup_chunks(chunks: List[Tuple[Path, float, float]], *, source=None) -> None:
    """清理切片产生的临时文件（跳过原始文件）。"""
    for chunk_path, _start, _end in chunks:
        try:
            if chunk_path != source and chunk_path.name.startswith("mimo_chunk_"):
                chunk_path.unlink(missing_ok=True)
        except OSError:
            pass
