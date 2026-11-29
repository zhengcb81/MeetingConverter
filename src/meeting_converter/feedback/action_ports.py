"""Receipt access and a transactional write capability for the F4 owner."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any, Mapping, Protocol


class ActionReceipts(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, receipt: Mapping[str, Any]) -> None: ...


class ActionStore(Protocol):
    def read(self, key: str) -> dict[str, Any] | None: ...

    def transaction(self) -> AbstractContextManager[ActionReceipts]: ...
