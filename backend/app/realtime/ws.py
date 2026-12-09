"""WebSocket protocol.

Client -> server (JSON):
  {"type": "auth", "token": "<access token>"}            must be the first message, within 10 s
  {"type": "ping"}
  {"type": "heartbeat"}                                     driver
  {"type": "location", "lat": .., "lon": .., "accuracy": ..} driver
  {"type": "nearby", "lat": .., "lon": ..}                 passenger
Server -> client: {"type": ..., "data": ...}
  ready, pong, heartbeat.ack, location.ack, nearby.drivers, error,
  offer.new, offer.closed, ride.updated, ride.driver_position, driver.status
The token travels in the first message rather than the URL so it never lands in access logs.
"""

import asyncio
import logging
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.container import Container
from app.core.errors import AppError, AuthError, ForbiddenError
from app.core.tokens import decode_access_token
from app.models import User, UserRole
from app.schemas.common import GeoPoint, LocationUpdate

logger = logging.getLogger(__name__)
router = APIRouter()

AUTH_TIMEOUT_SECONDS = 10
CLOSE_UNAUTHORIZED = 4401
CLOSE_POLICY = 4408


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    container: Container = websocket.app.state.container
    await websocket.accept()
    user = await _authenticate(websocket, container)
    if user is None:
        return

    container.hub.add(user.id, websocket)
    await websocket.send_json({"type": "ready", "data": {"user_id": user.id, "role": user.role}})
    connection = _Connection(container, user)
    try:
        while True:
            message = await websocket.receive_json()
            reply = await connection.handle(message)
            if reply is not None:
                await websocket.send_json(reply)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("websocket loop failed", extra={"user_id": user.id})
    finally:
        container.hub.remove(user.id, websocket)


async def _authenticate(websocket: WebSocket, container: Container) -> User | None:
    try:
        message = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
        if not isinstance(message, dict) or message.get("type") != "auth":
            raise AuthError(code="ws_auth_required")
        user_id = decode_access_token(str(message.get("token", "")), container.settings)
        async with container.sessionmaker() as session:
            return await container.users(session).get(user_id)
    except (AuthError, asyncio.TimeoutError, ValueError, WebSocketDisconnect) as exc:
        code = exc.code if isinstance(exc, AuthError) else "ws_auth_failed"
        try:
            await websocket.send_json({"type": "error", "data": {"code": code, "message": AuthError.message}})
            await websocket.close(code=CLOSE_UNAUTHORIZED)
        except Exception:
            pass
        return None


class _Connection:
    def __init__(self, container: Container, user: User) -> None:
        self.container = container
        self.user = user
        self._last_location_at = 0.0

    async def handle(self, message: Any) -> dict | None:
        if not isinstance(message, dict):
            return _error("bad_message", "Noto'g'ri xabar.")
        kind = message.get("type")
        try:
            if kind == "ping":
                return {"type": "pong", "data": {"ts": time.time()}}
            if kind == "heartbeat":
                return await self._heartbeat()
            if kind == "location":
                return await self._location(LocationUpdate.model_validate(message))
            if kind == "nearby":
                return await self._nearby(GeoPoint.model_validate(message))
            return _error("unknown_type", "Noma'lum xabar turi.")
        except ValidationError:
            return _error("validation_failed", "Ma'lumotlar noto'g'ri.", ref=kind)
        except AppError as exc:
            return {"type": "error", "data": {**exc.to_dict(), "ref": kind}}

    async def _heartbeat(self) -> dict:
        async with self.container.sessionmaker() as session:
            user = await self.container.users(session).get(self.user.id)
            availability = await self.container.drivers(session).heartbeat(user)
        return {"type": "heartbeat.ack", "data": {"availability": availability, "server_time": time.time()}}

    async def _location(self, position: LocationUpdate) -> dict | None:
        now = time.monotonic()
        if now - self._last_location_at < self.container.settings.min_location_interval_seconds:
            return None
        self._last_location_at = now
        async with self.container.sessionmaker() as session:
            user = await self.container.users(session).get(self.user.id)
            availability = await self.container.drivers(session).update_location(user, position)
        return {"type": "location.ack", "data": {"availability": availability}}

    async def _nearby(self, center: GeoPoint) -> dict:
        settings = self.container.settings
        self.container.rate_limiter.hit(f"ws-nearby:{self.user.id}", settings.rate_limit_nearby_per_minute)
        async with self.container.sessionmaker() as session:
            user = await self.container.users(session).get(self.user.id)
            if user.role != UserRole.PASSENGER:
                raise ForbiddenError(code="not_a_passenger")
            result = await self.container.drivers(session).nearby(center.lat, center.lon, exclude_user_id=user.id)
        return {"type": "nearby.drivers", "data": result.model_dump(mode="json")}


def _error(code: str, message: str, ref: str | None = None) -> dict:
    return {"type": "error", "data": {"code": code, "message": message, "ref": ref}}
