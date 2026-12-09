import json
import time
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlencode

from httpx import AsyncClient
from sqlalchemy import text

from app.core import clock
from app.core.telegram_auth import compute_init_data_hash

BOT_TOKEN = "123456:TEST-BOT-TOKEN"
BASE_LAT, BASE_LON = 41.3111, 69.2797
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def offset(lat: float, lon: float, north_m: float = 0, east_m: float = 0) -> tuple[float, float]:
    return lat + north_m / 111_320, lon + east_m / (111_320 * 0.7513)  # cos(41.3°)


def make_init_data(telegram_id: int, first_name: str = "Ali", auth_date: int | None = None,
                   bot_token: str = BOT_TOKEN, **user_extra) -> str:
    fields = {
        "auth_date": str(auth_date or int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps({"id": telegram_id, "first_name": first_name, "last_name": "Valiyev",
                            "language_code": "uz", "allows_write_to_pm": True, **user_extra},
                           separators=(",", ":")),
    }
    fields["hash"] = compute_init_data_hash(fields, bot_token)
    return urlencode(fields)


@dataclass
class FakeTelegram:
    sent: list[dict] = field(default_factory=list)
    edits: list[dict] = field(default_factory=list)
    _next_id: int = 1000

    async def send_message(self, chat_id, text, reply_markup=None):
        self._next_id += 1
        self.sent.append({"chat_id": chat_id, "text": text, "markup": reply_markup, "message_id": self._next_id})
        return self._next_id

    async def edit_message(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text})

    def texts_for(self, chat_id: int) -> list[str]:
        return [m["text"] for m in self.sent if m["chat_id"] == chat_id]


async def login(client: AsyncClient, telegram_id: int, first_name: str = "Ali") -> dict:
    response = await client.post("/api/auth/telegram", json={"init_data": make_init_data(telegram_id, first_name)})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def register_passenger(client: AsyncClient, telegram_id: int, phone: str = "+998901112233") -> dict:
    headers = await login(client, telegram_id, "Yo'lovchi")
    response = await client.post(
        "/api/users/profile",
        json={"role": "PASSENGER", "first_name": "Aziza", "last_name": "Karimova", "phone_number": phone},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["registration_complete"] is True
    return headers


async def register_driver(client: AsyncClient, telegram_id: int, plate: str, *, lat: float | None = None,
                          lon: float | None = None) -> dict:
    headers = await login(client, telegram_id, "Haydovchi")
    response = await client.post(
        "/api/users/profile",
        json={"role": "DRIVER", "first_name": "Bobur", "last_name": "Toshmatov",
              "phone_number": f"+99893{telegram_id % 10_000_000:07d}"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        "/api/drivers/profile", json={"vehicle_registration_number": plate, "vehicle_color": "Oq"}, headers=headers
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        "/api/drivers/profile/photo", files={"photo": ("car.png", PNG_BYTES, "image/png")}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["registration_complete"] is True
    if lat is not None:
        response = await client.post("/api/drivers/online", json={"lat": lat, "lon": lon, "accuracy": 10},
                                     headers=headers)
        assert response.status_code == 200, response.text
    return headers


async def age_driver(container, telegram_id: int, *, heartbeat_s: float | None = None,
                     location_s: float | None = None) -> None:
    """Pretend the driver's last heartbeat / GPS fix happened N seconds ago."""
    now = clock.now_utc()
    sets, params = [], {"tid": telegram_id}
    if heartbeat_s is not None:
        sets.append("last_heartbeat = :hb")
        params["hb"] = now - timedelta(seconds=heartbeat_s)
    if location_s is not None:
        sets.append("last_location_update = :loc")
        params["loc"] = now - timedelta(seconds=location_s)
    async with container.sessionmaker() as session:
        await session.execute(
            text(
                f"UPDATE driver_locations SET {', '.join(sets)} WHERE driver_id = "
                "(SELECT dp.id FROM driver_profiles dp JOIN users u ON u.id = dp.user_id WHERE u.telegram_id = :tid)"
            ),
            params,
        )
        await session.commit()


async def expire_offers_now(container) -> None:
    async with container.sessionmaker() as session:
        await session.execute(text("UPDATE ride_offers SET expires_at = now() - interval '1 second' "
                                   "WHERE status = 'PENDING'"))
        await session.commit()


async def driver_status(client: AsyncClient, headers: dict) -> dict:
    response = await client.get("/api/drivers/me", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()
