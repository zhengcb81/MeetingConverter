"""Own the SQLite receipt ledger and its idempotent write transactions."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping
from urllib.parse import quote

from .action_ports import ActionReceipts
from .feedback_runtime import feedback_io_path


class _SqliteReceipts:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def get(self, key: str) -> dict[str, Any] | None:
        row = self._connection.execute(
            "SELECT receipt FROM actions WHERE action_id = ?", (key,)
        ).fetchone()
        return json.loads(row[0]) if row is not None else None

    def put(self, key: str, receipt: Mapping[str, Any]) -> None:
        encoded = json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self._connection.execute("INSERT INTO actions VALUES (?, ?)", (key, encoded))


class SqliteActionStore:
    def __init__(self, path: Path) -> None:
        self._path = feedback_io_path(path)

    def read(self, key: str) -> dict[str, Any] | None:
        if not self._path.is_file():
            return None
        uri = "file:" + quote(str(self._path.absolute()), safe="/") + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            return _SqliteReceipts(connection).get(key)

    @contextmanager
    def transaction(self) -> Iterator[ActionReceipts]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path, timeout=20)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS actions (action_id TEXT PRIMARY KEY, receipt TEXT NOT NULL)"
            )
            connection.execute("BEGIN IMMEDIATE")
            yield _SqliteReceipts(connection)
