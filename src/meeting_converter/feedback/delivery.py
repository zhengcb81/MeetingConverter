"""Publish each operation's evidence bundle and persist its recovery queue."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .feedback_runtime import feedback_io_path
from .observation_store import FeedbackRecorder, read_jsonl_rows
from .schema import DELIVERY_SCHEMA, OWNER


class DeliveringRecorder(FeedbackRecorder):
    """默认交付模式：owner 持久状态根下的原子发布文件与 ``.ready`` 标记。

    每次落行都用同目录临时文件整体重写发布 ``feedback-<32 位小写 UUID
    hex>.jsonl`` 与同名 ``*.details.jsonl``；进程终局先补一次完整发布，再原子
    写同 basename 的 ``.ready`` 标记。读方因此不会读到半个文件：数据已落而
    ready 未发 = 上一个进程没有走完终局（未确认区间），行仍然可读、可对账。
    每个进程一个独立文件名，两个并发任务天然隔离。
    """

    def __init__(
        self,
        delivery_dir: Any,
        *,
        run_id: str,
        attempt_id: str,
        delivery_id: Optional[str] = None,
        owner: str = OWNER,
        recovery_dir: Optional[Path] = None,
    ) -> None:
        self.delivery_id = delivery_id or uuid.uuid4().hex
        out_path = Path(delivery_dir) / f"feedback-{self.delivery_id}.jsonl"
        super().__init__(out_path, run_id=run_id, attempt_id=attempt_id, owner=owner)
        self._published: Dict[Path, List[str]] = {}
        self._recovery_dir = recovery_dir if recovery_dir != self.out_path.parent else None
        self._recovering = False
        self._finalized = False
        # 重开同一交付身份（补发/恢复）时，先用盘上既有内容播种：整体重写
        # 发布必须保留历史行，而不是把文件清空后只写新行。
        for target in (self.out_path, self.details_path):
            try:
                raw = feedback_io_path(target).read_text(encoding="utf-8")
            except OSError:
                continue
            self._published[target] = [
                line + "\n" for line in raw.splitlines() if line.strip()
            ]

    def _destination(self, path: Path) -> Path:
        if self._recovering and self._recovery_dir is not None:
            return self._recovery_dir / path.name
        return path

    def _save(self, path: Path, lines: List[str]) -> bool:
        if self._publish(self._destination(path), lines):
            return True
        if self._recovering or self._recovery_dir is None:
            return False
        # Keep the original delivery identity. Both directories remain readable for
        # a consumer that has already observed a start in the primary directory.
        self._recovering = True
        saved = {
            target: self._publish(self._destination(target), content)
            for target, content in self._published.items()
        }
        if path in saved:
            return saved[path]
        return all(saved.values()) and self._publish(self._destination(path), lines)

    def _append_jsonl(self, path: Path, record: Mapping[str, Any], *, sink=None) -> bool:
        if sink is not None:
            return super()._append_jsonl(path, record, sink=sink)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        lines = self._published.setdefault(path, [])
        # 同一行因上一次发布失败而被保留时，重投不重复追加。
        if line not in lines:
            lines.append(line)
        if self._save(path, lines):
            return True
        # 发布失败（如并发读者让替换瞬时失败）：内容保留在内存里，等下一次
        # 发布或终局补投带走；诊断已由 _publish 记下，本行不算送达。
        return False

    def _publish(self, path: Path, lines: List[str]) -> bool:
        """同目录临时文件、关闭写入、原子替换。

        Windows 上并发读者持有的句柄可能让 ``os.replace`` 瞬时失败：少量
        退避重试通常足以穿过；仍失败则返回 False，由调用方保留内容重试。
        """
        tmp: Optional[Path] = None
        try:
            path = feedback_io_path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            staged = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
            tmp = staged
            with staged.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write("".join(lines))
                handle.flush()
                os.fsync(handle.fileno())
            for attempt in range(4):
                try:
                    staged.replace(path)
                    tmp = None
                    return True
                except OSError:
                    if attempt == 3:
                        raise
                    time.sleep(0.01)
            return False
        except OSError as exc:
            self._note_failure(f"feedback_write_failed:{type(exc).__name__}", exc)
            return False
        finally:
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def finalize_delivery(self) -> bool:
        """进程终局：有界补投观察与明细，两者都落盘后才原子写 ``.ready``。

        观察文件是交付的主体，明细按卡面语义先于 ready 就绪；任何一个补投
        预算耗尽就不写 ready。收件目录不可写时，同一投递转入 owner 恢复目录。
        标记绑定两份已经落盘的内容。
        """
        if self._finalized:
            return True
        published = self._drain(self.out_path)
        if self._published.get(self.details_path):
            published = self._drain(self.details_path) and published
        if not published:
            return False
        observations = self._published[self.out_path]
        details = self._published.get(self.details_path, [])
        steps = sorted({json.loads(line)["step_id"] for line in observations})
        marker = {
            "schema_version": DELIVERY_SCHEMA,
            "owner": self.owner,
            "run_id": self.run_id,
            "attempt_id": self.attempt_id,
            "step_ids": steps,
            "observations": len(observations),
            "details": len(details),
            "observations_sha256": hashlib.sha256("".join(observations).encode("utf-8")).hexdigest(),
        }
        if details:
            marker["details_sha256"] = hashlib.sha256("".join(details).encode("utf-8")).hexdigest()
        ready_path = self.out_path.with_name(self.out_path.stem + ".ready")
        line = json.dumps(marker, ensure_ascii=False, separators=(",", ":")) + "\n"
        if marker in read_jsonl_rows(self._destination(ready_path).with_suffix(".ack")):
            self._finalized = True
        else:
            self._finalized = self._save(ready_path, [line])
        return self._finalized

    def _drain(self, path: Path) -> bool:
        """终局补投：有界循环直到发布成功或预算耗尽。

        预算 ≈ 20×(4×10ms 重试 + 50ms 间隔)：并发读者短促持句柄时几乎必然
        穿过；持续压力下耗尽预算则如实返回 False。
        """
        lines = self._published.get(path)
        if not lines:
            # 观察文件没有内容就不是一次交付；明细可以为空。
            return path is not self.out_path
        for _ in range(20):
            if self._save(path, lines):
                return True
            time.sleep(0.05)
        return False
