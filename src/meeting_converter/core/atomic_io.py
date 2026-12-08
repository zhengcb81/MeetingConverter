"""Atomic publication for one UTF-8 file, with bounded Windows sharing retries."""

from __future__ import annotations

import os
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple, Optional


class WrittenOutput(NamedTuple):
    sha256: str
    size: int


_WINDOWS_TRANSIENT_WINERRORS = (5, 32, 33)
_REPLACE_MAX_ATTEMPTS = 4
_REPLACE_BASE_DELAY_SEC = 0.01
_REPLACE_MAX_DELAY_SEC = 0.1


def _is_transient_windows_replace_error(exc: OSError) -> bool:
    """Return True only for Windows transient sharing/lock replace errors."""
    return os.name == "nt" and getattr(exc, "winerror", None) in _WINDOWS_TRANSIENT_WINERRORS


def _replace_file(source: Path, destination: Path) -> None:
    """Retry transient Windows sharing/lock errors after the new file is synced."""
    attempts = _REPLACE_MAX_ATTEMPTS if os.name == "nt" else 1
    for index in range(attempts):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if index == attempts - 1 or not _is_transient_windows_replace_error(exc):
                raise
            delay = min(_REPLACE_BASE_DELAY_SEC * (2**index), _REPLACE_MAX_DELAY_SEC)
            time.sleep(delay)


def atomic_write_text(path: Path, content: str, *, receipt: bool = False) -> Optional[WrittenOutput]:
    """把 content 原子写入 path：同目录临时文件 flush/fsync/close 成功后 os.replace。

    临时文件与目标同目录（同文件系统，replace 原子）。写入或替换失败时
    尽力删除临时文件并原样保留目标旧字节；替换成功后临时文件即目标文件。
    """
    witness = None
    if receipt:
        # The writer below uses UTF-8 and newline="", so these bytes are
        # exactly the file committed by this invocation's atomic replace.
        encoded = content.encode("utf-8")
        witness = WrittenOutput(sha256(encoded).hexdigest(), len(encoded))
        del encoded
    path = Path(path)
    tmp: Path | None = None
    handle = None
    try:
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        )
        tmp = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        handle = None
        _replace_file(tmp, path)
        tmp = None
        return witness
    except BaseException:
        if handle is not None and not handle.closed:
            try:
                handle.close()
            except OSError:
                # close 自身失败时句柄仍打开，Windows 不允许删除被打开的
                # 文件；强关底层 fd 让临时文件可以被清理（数据本来就要丢）
                try:
                    os.close(handle.fileno())
                except (OSError, ValueError):
                    pass
        if tmp is not None and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
