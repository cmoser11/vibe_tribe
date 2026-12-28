"""Live party lobby: push "something changed" pings to every open party page.

Events carry no party data; clients refetch GET /parties/{code}, so there is one
source of truth and no per-member filtering here.

In-process only: fine for one API instance. Running several instances needs a shared
bus (Redis pub/sub) behind `publish`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class PartyHub:
    def __init__(self) -> None:
        self._sockets: dict[str, set[WebSocket]] = defaultdict(set)
        # Live playback state per party, owned by the host's player page. Ephemeral by
        # design: if the API restarts, the player re-reports on its next track change.
        self.now_playing: dict[str, dict[str, Any]] = {}

    async def connect(self, code: str, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets[code].add(ws)

    def disconnect(self, code: str, ws: WebSocket) -> None:
        self._sockets[code].discard(ws)
        if not self._sockets[code]:
            del self._sockets[code]

    def listeners(self, code: str) -> int:
        return len(self._sockets.get(code, ()))

    async def publish(self, code: str, event: dict[str, Any]) -> None:
        sockets = list(self._sockets.get(code, ()))
        results = await asyncio.gather(
            *(ws.send_json(event) for ws in sockets), return_exceptions=True
        )
        for ws, result in zip(sockets, results, strict=True):
            if isinstance(result, Exception):
                with contextlib.suppress(KeyError):
                    self.disconnect(code, ws)


hub = PartyHub()
