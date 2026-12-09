from types import SimpleNamespace

import pytest

from app.bot.handlers import on_export, on_myid, on_stats, on_users
from app.services.admin import AdminStatsService
from tests.helpers import BASE_LAT, BASE_LON, register_driver, register_passenger

ADMIN_ID = 900_001


class FakeMessage:
    def __init__(self, user_id: int, text: str = "") -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.text = text
        self.answers: list[str] = []
        self.documents: list = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)

    async def answer_document(self, document, caption=None, **kwargs):
        self.documents.append(document)


@pytest.fixture
def admin(container, monkeypatch):
    monkeypatch.setattr(container.settings, "admin_telegram_ids", f"{ADMIN_ID}, 42")
    return container


async def _seed(client):
    passenger = await register_passenger(client, 501, phone="+998901110001")
    await register_driver(client, 502, "01A502AA", lat=BASE_LAT, lon=BASE_LON)
    await register_driver(client, 503, "01A503AA")
    response = await client.post("/api/rides", json={"pickup": {"lat": BASE_LAT, "lon": BASE_LON}}, headers=passenger)
    assert response.status_code in (200, 201), response.text


def test_admin_ids_parsing(container, monkeypatch):
    monkeypatch.setattr(container.settings, "admin_telegram_ids", " 12, 34,x,, 56 ")
    assert container.settings.admin_ids == frozenset({12, 34, 56})


async def test_stats_counts(client, container):
    await _seed(client)
    async with container.sessionmaker() as session:
        stats = await AdminStatsService(session, "Asia/Tashkent").stats()
    assert stats.users_total == 3
    assert stats.users_today == 3
    assert stats.users_with_phone == 3
    assert stats.passengers == 1
    assert stats.drivers_registered == 2
    assert stats.drivers_online == 1
    assert stats.rides_today == 1
    assert stats.rides_searching_now == 1
    assert stats.rides_completed_total == 0


async def test_non_admin_gets_no_answer(client, admin):
    await _seed(client)
    for handler in (on_stats, on_users, on_export):
        message = FakeMessage(user_id=501, text="/stats")
        await handler(message, admin)
        assert message.answers == [] and message.documents == []


async def test_admin_stats_and_users(client, admin):
    await _seed(client)
    message = FakeMessage(ADMIN_ID, "/stats")
    await on_stats(message, admin)
    assert "Foydalanuvchilar:</b> 3" in message.answers[0]
    assert "hozir liniyada: 1" in message.answers[0]

    message = FakeMessage(ADMIN_ID, "/users 2")
    await on_users(message, admin)
    text = message.answers[0]
    assert "Oxirgi 2 foydalanuvchi" in text
    assert text.count("🗓") == 2


async def test_admin_export_csv(client, admin):
    await _seed(client)
    message = FakeMessage(ADMIN_ID, "/export")
    await on_export(message, admin)
    document = message.documents[0]
    content = document.data.decode("utf-8-sig").splitlines()
    assert content[0].startswith("telegram_id,")
    assert len(content) == 4
    assert any("+998901110001" in line for line in content)


async def test_myid_is_available_to_everyone():
    message = FakeMessage(777)
    await on_myid(message)
    assert "777" in message.answers[0]
