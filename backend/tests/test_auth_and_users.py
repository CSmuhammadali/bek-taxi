import time
from datetime import datetime, timezone

import pytest

from app.core.errors import AuthError
from app.core.telegram_auth import validate_init_data
from tests.helpers import BOT_TOKEN, login, make_init_data, register_passenger

NOW = datetime.now(timezone.utc)


def test_valid_init_data_is_accepted():
    data = validate_init_data(make_init_data(42, "Ali"), BOT_TOKEN, 3600, NOW)
    assert data.user.id == 42
    assert data.user.first_name == "Ali"


def test_tampered_init_data_is_rejected():
    init_data = make_init_data(42).replace("%22id%22%3A42", "%22id%22%3A43")
    with pytest.raises(AuthError) as exc:
        validate_init_data(init_data, BOT_TOKEN, 3600, NOW)
    assert exc.value.code == "init_data_invalid"


def test_init_data_signed_with_another_bot_is_rejected():
    with pytest.raises(AuthError):
        validate_init_data(make_init_data(42, bot_token="999:OTHER"), BOT_TOKEN, 3600, NOW)


def test_expired_init_data_is_rejected():
    old = int(time.time()) - 7200
    with pytest.raises(AuthError) as exc:
        validate_init_data(make_init_data(42, auth_date=old), BOT_TOKEN, 3600, NOW)
    assert exc.value.code == "init_data_expired"


@pytest.mark.parametrize("bad", ["", "user=%7B%7D", "a=1&a=2&hash=x", "%%%"])
def test_malformed_init_data_is_rejected(bad):
    with pytest.raises(AuthError):
        validate_init_data(bad, BOT_TOKEN, 3600, NOW)


async def test_auth_endpoint_issues_token_and_creates_user(client):
    response = await client.post("/api/auth/telegram", json={"init_data": make_init_data(777, "Sardor")})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["telegram_id"] == 777
    assert body["user"]["first_name"] == "Sardor"
    assert body["user"]["registration_complete"] is False
    assert "role" in body["user"]["missing"]
    me = await client.get("/api/users/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["telegram_id"] == 777


async def test_client_supplied_telegram_id_is_not_trusted(client):
    forged = make_init_data(1, bot_token="000:FAKE")
    response = await client.post("/api/auth/telegram", json={"init_data": forged})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "init_data_invalid"


async def test_api_requires_valid_token(client):
    assert (await client.get("/api/users/me")).status_code == 401
    bad = await client.get("/api/users/me", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_token"


async def test_dev_auth_is_disabled_by_default(client):
    response = await client.post("/api/auth/dev", json={"telegram_id": 5})
    assert response.status_code == 404


async def test_passenger_registration(client):
    headers = await register_passenger(client, 100, phone="+998 90 111-22-33")
    me = (await client.get("/api/users/me", headers=headers)).json()
    assert me["role"] == "PASSENGER"
    assert me["phone_number"] == "+998901112233"
    assert me["phone_verified"] is False
    assert me["missing"] == []


async def test_passenger_registration_requires_phone(client):
    headers = await login(client, 101)
    response = await client.post(
        "/api/users/profile", json={"role": "PASSENGER", "first_name": "A", "last_name": "B"}, headers=headers
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "phone_required"


@pytest.mark.parametrize("phone", ["12", "+99890abc", "+1234567890123456789"])
async def test_invalid_phone_is_rejected(client, phone):
    headers = await login(client, 102)
    response = await client.post(
        "/api/users/profile",
        json={"role": "PASSENGER", "first_name": "A", "last_name": "B", "phone_number": phone},
        headers=headers,
    )
    assert response.status_code == 422
    assert "Telefon" in response.json()["error"]["message"]


async def test_phone_shared_through_bot_is_verified(client, container):
    headers = await login(client, 103)
    async with container.sessionmaker() as session:
        await container.users(session).save_verified_phone(103, "998901234567")
    me = (await client.get("/api/users/me", headers=headers)).json()
    assert me["phone_number"] == "+998901234567"
    assert me["phone_verified"] is True
