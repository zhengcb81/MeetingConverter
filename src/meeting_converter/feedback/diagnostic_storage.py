"""Append and rotate one owned JSONL stream under a process-wide file lock."""

from __future__ import annotations

import errno
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from ..feedback.feedback_runtime import feedback_io_path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

#: 锁等待上限：轮转竞态（R04）要求至少 2 秒。
LOCK_TIMEOUT_SECONDS = 2.0
#: 保留的世代数：当前文件 + .1 … .(generations - 1)。
GENERATIONS = 3


@contextmanager
def _lock(path: Path, timeout: float):
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as lock:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if sys.platform == "win32":
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
            else:
                break
        # The handle is scoped to this append. Closing it also unlocks after a failure.
        yield


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def is_transient_rollover_error(error: OSError) -> bool:
    """Return True only for lock/sharing contention that a later write can retry."""
    if sys.platform == "win32":
        winerror = getattr(error, "winerror", None)
        if winerror is not None:
            return winerror in (5, 32, 33)
        return error.errno in (errno.EACCES, errno.EAGAIN, errno.EBUSY)
    return error.errno in (errno.EACCES, errno.EAGAIN, errno.EBUSY)


def _rotate(path: Path, incoming: int, maximum: int, generations: int) -> None:
    """Move the active file aside, keeping every retained generation.

    A Windows reader can hold any generation open. The active bytes and any
    staged generation survive; a later append finishes the rotation.
    """
    pending = path.with_name(path.name + ".rotate")
    try:
        size = _size(path)
        if not pending.exists() and size and size + incoming > maximum:
            path.replace(pending)
        if pending.exists():
            for index in range(generations - 2, 0, -1):
                source = path.with_name(f"{path.name}.{index}")
                target = path.with_name(f"{path.name}.{index + 1}")
                if source.exists():
                    source.replace(target)
            pending.replace(path.with_name(f"{path.name}.1"))
    except OSError as error:
        if not is_transient_rollover_error(error):
            raise
        # A reader still holds one of the generations: the active bytes and the
        # staged generation survive, and the next append completes the rotation.
        return


def append_jsonl(
    path: Path,
    line: bytes,
    *,
    rotate_bytes: int | None = None,
    generations: int = GENERATIONS,
    lock_timeout: float = LOCK_TIMEOUT_SECONDS,
) -> None:
    """Serialize with callers in other processes. Isolate a torn historical last line.

    Every accepted line is flushed and fsynced before the call returns, so a
    reader that cold-reads the file sees whole lines only. The lock wait stays
    at the two-second floor by default; heavy writers (the R04 race) raise it.
    """
    path = feedback_io_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock(path, max(LOCK_TIMEOUT_SECONDS, lock_timeout)):
        if rotate_bytes is not None:
            _rotate(path, len(line), rotate_bytes, max(2, generations))
        with path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    line = b"\n" + line
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
