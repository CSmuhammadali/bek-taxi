import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.helpers import BASE_LAT, BASE_LON, offset, register_driver, register_passenger


def _token(headers: dict) -> str:
    return headers["Authorization"].removeprefix("Bearer ")


async def test_ws_rejects_missing_or_bad_token(app):
    sync_client = TestClient(app)
    with sync_client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": "garbage"})
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401
    with sync_client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["data"]["code"] == "ws_auth_required"


async def test_ws_driver_heartbeat_and_location(app, client):
    driver = await register_driver(client, 400, "01W400AA", lat=BASE_LAT, lon=BASE_LON)
    with TestClient(app).websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": _token(driver)})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "heartbeat"})
        ack = ws.receive_json()
        assert ack["type"] == "heartbeat.ack" and ack["data"]["availability"] == "ONLINE"
        lat, lon = offset(BASE_LAT, BASE_LON, north_m=100)
        ws.send_json({"type": "location", "lat": lat, "lon": lon, "accuracy": 5})
        assert ws.receive_json()["type"] == "location.ack"
        ws.send_json({"type": "location", "lat": 999, "lon": lon})
        assert ws.receive_json()["data"]["code"] == "validation_failed"


async def test_ws_passenger_nearby_and_live_ride_updates(app, client):
    passenger = await register_passenger(client, 401)
    driver = await register_driver(client, 402, "01W402AA", lat=BASE_LAT, lon=BASE_LON)
    with TestClient(app).websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": _token(passenger)})
        ws.receive_json()
        ws.send_json({"type": "nearby", "lat": BASE_LAT, "lon": BASE_LON})
        nearby = ws.receive_json()
        assert nearby["type"] == "nearby.drivers" and len(nearby["data"]["drivers"]) == 1

        ride = (await client.post("/api/rides", json={"pickup": {"lat": BASE_LAT, "lon": BASE_LON}},
                                  headers=passenger)).json()
        assert ws.receive_json()["data"]["status"] == "OFFERED"
        await client.post(f"/api/rides/{ride['id']}/accept", headers=driver)
        assert ws.receive_json()["data"]["status"] == "ACCEPTED"

        lat, lon = offset(BASE_LAT, BASE_LON, north_m=800)
        await client.post("/api/drivers/location", json={"lat": lat, "lon": lon}, headers=driver)
        position = ws.receive_json()
        assert position["type"] == "ride.driver_position"
        assert position["data"]["distance_to_pickup_m"] == pytest.approx(800, abs=5)


async def test_ws_driver_cannot_query_nearby(app, client):
    driver = await register_driver(client, 403, "01W403AA", lat=BASE_LAT, lon=BASE_LON)
    with TestClient(app).websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": _token(driver)})
        ws.receive_json()
        ws.send_json({"type": "nearby", "lat": BASE_LAT, "lon": BASE_LON})
        assert ws.receive_json()["data"]["code"] == "not_a_passenger"
