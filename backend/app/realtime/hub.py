import logging
from collections import defaultdict
from typing import Any

from fastapi.encoders import jsonable_encoder
from starlette.websockets import WebSocket

logger = logging.getLogger(__name__)


class ConnectionHub:
    """In-process registry of WebSocket connections per user.

    With several API instances this must be backed by a pub/sub channel (e.g. Redis);
    keep every push going through `send` so that swap stays local to this class.
    """

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = defaultdict(set)

    def add(self, user_id: int, websocket: WebSocket) -> None:
        self._connections[user_id].add(websocket)

    def remove(self, user_id: int, websocket: WebSocket) -> None:
        sockets = self._connections.get(user_id)
        if sockets is None:
            return
        sockets.discard(websocket)
        if not sockets:
            self._connections.pop(user_id, None)

    def is_connected(self, user_id: int) -> bool:
        return bool(self._connections.get(user_id))

    async def send(self, user_id: int, event_type: str, data: Any = None) -> None:
        message = {"type": event_type, "data": jsonable_encoder(data)}
        for websocket in list(self._connections.get(user_id, ())):
            try:
                await websocket.send_json(message)
            except Exception:  # connection already gone; the socket loop cleans up too
                logger.debug("ws send failed", extra={"user_id": user_id})
                self.remove(user_id, websocket)
