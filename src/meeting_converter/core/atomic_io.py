"""Atomic publication for one UTF-8 file, with bounded Windows sharing retries."""

from __future__ import annotations

import errno
import os
import stat
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple, Optional

from .paths import windows_long_path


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


def _destination_kind(path: Path) -> str:
    """Classify the destination without following a link.

    ``os.lstat`` reports the link itself, so a symlink is never mistaken for
    the directory or the file it points at. A platform without ``lstat``
    cannot classify anything: the destination is then treated as an ordinary
    file and the caller keeps its ordinary behaviour.
    """
    lstat = getattr(os, "lstat", None)
    if lstat is None:
        return "file"
    try:
        info = lstat(path)
    except OSError:
        return "missing"
    if stat.S_ISLNK(info.st_mode):
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    return "file"


def _replace_file(source: Path, destination: Path) -> None:
    """Retry transient Windows sharing/lock errors after the new file is synced.

    A directory is not a replaceable target: the platform's own access-denied
    error is raised at once instead of being retried as if it were a lock.
    """
    attempts = _REPLACE_MAX_ATTEMPTS if os.name == "nt" else 1
    for index in range(attempts):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if index == attempts - 1 or not _is_transient_windows_replace_error(exc):
                raise
            if _destination_kind(destination) == "directory":
                raise
            delay = min(_REPLACE_BASE_DELAY_SEC * (2**index), _REPLACE_MAX_DELAY_SEC)
            time.sleep(delay)


def atomic_write_text(path: Path, content: str, *, receipt: bool = False) -> Optional[WrittenOutput]:
    """把 content 原子写入 path：同目录临时文件 flush/fsync/close 成功后 os.replace。

    临时文件与目标同目录（同文件系统，replace 原子）。写入或替换失败时
    尽力删除临时文件并原样保留目标旧字节；替换成功后临时文件即目标文件。
    目标是符号链接时直接拒绝：替换会毁掉链接本身，而不是链接指向的文件。
    超长路径先归一化成以 \\\\?\\ 开头的 Windows 长路径形式：临时文件名
    比目标名更长，不归一化时恰好只有它越过历史长度上限。
    """
    witness = None
    if receipt:
        # The writer below uses UTF-8 and newline="", so these bytes are
        # exactly the file committed by this invocation's atomic replace.
        encoded = content.encode("utf-8")
        witness = WrittenOutput(sha256(encoded).hexdigest(), len(encoded))
        del encoded
    path = windows_long_path(path)
    if _destination_kind(path) == "link":
        raise PermissionError(errno.EACCES, "destination is a symbolic link", str(path))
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
