"""compare_engines.py - 对比 MiMo 和 Whisper 引擎的转写质量。"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Optional

from ..core.config import load_config
from ..engines.factory import create_engine
from ..feedback.local_diagnostics import (
    bootstrap_runtime,
    diagnosed_command,
    record_failure,
    report_bootstrap_failure,
)


def _warn(message: str) -> None:
    """Error notices belong on stderr: stdout carries the comparison report only."""
    if sys.stderr is None:
        return
    print(message, file=sys.stderr)


def compare_engines(audio_path: str, language: Optional[str] = None) -> int:
    """对比 MiMo 和 Whisper 引擎的转写结果。"""
    cfg = load_config()

    print(f"\n{'='*60}")
    print(f"对比测试: {Path(audio_path).name}")
    print(f"{'='*60}\n")

    # 测试 MiMo
    print("[1/2] 测试 MiMo-V2.5-ASR...")
    try:
        mimo_engine = create_engine("mimo", cfg)
        t0 = time.time()
        mimo_result = mimo_engine.transcribe(audio_path, language=language)
        mimo_time = time.time() - t0
        mimo_text = " ".join(seg.text for seg in mimo_result.segments)
        print(f"  耗时: {mimo_time:.1f}秒")
        print(f"  段落数: {len(mimo_result.segments)}")
        print(f"  语言: {mimo_result.language}")
        print(f"  文本长度: {len(mimo_text)} 字符")
    except Exception as e:
        record_failure("compare_mimo", e)
        _warn(f"  错误: {type(e).__name__}")
        mimo_text = None
        mimo_time = 0

    # 测试 Whisper
    print("\n[2/2] 测试 Whisper (small)...")
    try:
        whisper_engine = create_engine("whisper", cfg)
        t0 = time.time()
        whisper_result = whisper_engine.transcribe(audio_path, language=language)
        whisper_time = time.time() - t0
        whisper_text = " ".join(seg.text for seg in whisper_result.segments)
        print(f"  耗时: {whisper_time:.1f}秒")
        print(f"  段落数: {len(whisper_result.segments)}")
        print(f"  语言: {whisper_result.language}")
        print(f"  文本长度: {len(whisper_text)} 字符")
    except Exception as e:
        record_failure("compare_whisper", e)
        _warn(f"  错误: {type(e).__name__}")
        whisper_text = None
        whisper_time = 0

    # 输出对比
    print(f"\n{'='*60}")
    print("对比结果")
    print(f"{'='*60}")

    if mimo_text and whisper_text:
        print(f"\nMiMo 段落数: {len(mimo_result.segments)}")
        print(f"Whisper 段落数: {len(whisper_result.segments)}")
        print(f"\nMiMo 耗时: {mimo_time:.1f}秒")
        print(f"Whisper 耗时: {whisper_time:.1f}秒")

        # 输出前500字符对比
        print(f"\n{'─'*60}")
        print("MiMo 转写（前500字符）:")
        print(f"{'─'*60}")
        print(mimo_text[:500] + "..." if len(mimo_text) > 500 else mimo_text)

        print(f"\n{'─'*60}")
        print("Whisper 转写（前500字符）:")
        print(f"{'─'*60}")
        print(whisper_text[:500] + "..." if len(whisper_text) > 500 else whisper_text)

        # 保存完整结果
        output_dir = Path("comparison")
        output_dir.mkdir(exist_ok=True)
        stem = Path(audio_path).stem

        with open(output_dir / f"{stem}_mimo.txt", "w", encoding="utf-8") as f:
            f.write(mimo_text)
        with open(output_dir / f"{stem}_whisper.txt", "w", encoding="utf-8") as f:
            f.write(whisper_text)

        print("\n完整结果已保存到 comparison/ 目录")

    elif mimo_text:
        print("\n仅 MiMo 转写成功")
    elif whisper_text:
        print("\n仅 Whisper 转写成功")
    else:
        _warn("\n两个引擎都失败了")
        return 1
    return 0


@diagnosed_command("compare-engines")
def main():
    try:
        bootstrap_runtime()
    except Exception as error:
        record_failure("initialize", error)
        return report_bootstrap_failure(error)
    if len(sys.argv) < 2:
        _warn("用法: python compare_engines.py <音频文件> [语言]")
        sys.exit(1)

    if sys.argv[1:] in (["-h"], ["--help"]):
        print("用法: meeting-converter-compare <音频文件> [语言]")
        return 0

    audio_file = sys.argv[1]
    lang = sys.argv[2] if len(sys.argv) > 2 else None
    return compare_engines(audio_file, lang)


if __name__ == "__main__":
    raise SystemExit(main())
