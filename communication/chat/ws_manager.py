"""WebSocket connection manager handling live private and group chat rooms."""

import logging
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ChatConnectionManager:
    """Manages active WebSocket connections grouped by conversation_id."""

    def __init__(self) -> None:
        self._connections: dict[UUID, list[tuple[UUID, WebSocket]]] = defaultdict(list)

    async def connect(
        self,
        conversation_id: UUID,
        user_id: UUID,
        websocket: WebSocket,
        subprotocol: str | None = None,
    ) -> None:
        await websocket.accept(subprotocol=subprotocol)
        self._connections[conversation_id].append((user_id, websocket))
        logger.debug("WebSocket connected: user=%s conversation=%s", user_id, conversation_id)

    def disconnect(self, conversation_id: UUID, websocket: WebSocket) -> None:
        room = self._connections.get(conversation_id)
        if not room:
            return
        self._connections[conversation_id] = [
            (uid, ws) for (uid, ws) in room if ws is not websocket
        ]
        if not self._connections[conversation_id]:
            del self._connections[conversation_id]

    def active_count(self, conversation_id: UUID) -> int:
        return len(self._connections.get(conversation_id, []))

    async def broadcast(self, conversation_id: UUID, payload: dict) -> None:
        """Broadcast JSON payload to all connected members, pruning dead sockets."""
        room = list(self._connections.get(conversation_id, []))
        stale: list[WebSocket] = []
        for _uid, ws in room:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(conversation_id, ws)


chat_connection_manager = ChatConnectionManager()

