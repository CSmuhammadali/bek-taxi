from app.workers.sweeper import sweep_once
from tests.helpers import (
    BASE_LAT,
    BASE_LON,
    PNG_BYTES,
    age_driver,
    driver_status,
    login,
    offset,
    register_driver,
    register_passenger,
)


async def test_driver_registration_flow(client):
    headers = await login(client, 200)
    await client.post(
        "/api/users/profile",
        json={"role": "DRIVER", "first_name": "Bobur", "last_name": "T", "phone_number": "+998931234567"},
        headers=headers,
    )
    response = await client.post(
        "/api/drivers/profile", json={"vehicle_registration_number": "01 a 123 bc", "vehicle_color": "Oq"},
        headers=headers,
    )
    body = response.json()
    assert body["driver_profile"]["vehicle_registration_number"] == "01A123BC"
    assert body["registration_complete"] is False
    assert body["missing"] == ["vehicle_photo"]

    status = await driver_status(client, headers)
    assert status["can_go_online"] is False

    response = await client.post("/api/drivers/profile/photo", files={"photo": ("c.png", PNG_BYTES, "image/png")},
                                 headers=headers)
    assert response.json()["registration_complete"] is True
    assert response.json()["driver_profile"]["has_photo"] is True


async def test_photo_must_be_an_image(client):
    headers = await login(client, 201)
    await client.post("/api/users/profile", json={"role": "DRIVER", "first_name": "A", "last_name": "B",
                                                  "phone_number": "+998931234568"}, headers=headers)
    await client.post("/api/drivers/profile", json={"vehicle_registration_number": "01B222CC", "vehicle_color": "Qora"},
                      headers=headers)
    response = await client.post("/api/drivers/profile/photo",
                                 files={"photo": ("x.png", b"<script>alert(1)</script>", "image/png")}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "photo_bad_type"


async def test_plate_must_be_unique(client):
    await register_driver(client, 202, "01A111AA")
    headers = await login(client, 203)
    await client.post("/api/users/profile", json={"role": "DRIVER", "first_name": "A", "last_name": "B",
                                                  "phone_number": "+998931234569"}, headers=headers)
    response = await client.post("/api/drivers/profile",
                                 json={"vehicle_registration_number": "01a111aa", "vehicle_color": "Oq"}, headers=headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "plate_taken"


async def test_incomplete_driver_cannot_go_online(client):
    headers = await login(client, 204)
    await client.post("/api/users/profile", json={"role": "DRIVER", "first_name": "A", "last_name": "B",
                                                  "phone_number": "+998931234560"}, headers=headers)
    response = await client.post("/api/drivers/online", json={"lat": BASE_LAT, "lon": BASE_LON}, headers=headers)
    assert response.status_code == 403  # no driver profile yet
    await client.post("/api/drivers/profile", json={"vehicle_registration_number": "01C333DD", "vehicle_color": "Oq"},
                      headers=headers)
    response = await client.post("/api/drivers/online", json={"lat": BASE_LAT, "lon": BASE_LON}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["missing"] == ["vehicle_photo"]


async def test_online_offline_transitions(client):
    headers = await register_driver(client, 205, "01D444EE", lat=BASE_LAT, lon=BASE_LON)
    assert (await driver_status(client, headers))["availability"] == "ONLINE"

    response = await client.post("/api/drivers/offline", headers=headers)
    assert response.json()["availability"] == "OFFLINE"

    hb = await client.post("/api/drivers/heartbeat", headers=headers)
    assert hb.status_code == 409 and hb.json()["error"]["code"] == "driver_offline"
    loc = await client.post("/api/drivers/location", json={"lat": BASE_LAT, "lon": BASE_LON}, headers=headers)
    assert loc.status_code == 409


async def test_heartbeat_keeps_driver_online(client, container):
    headers = await register_driver(client, 206, "01E555FF", lat=BASE_LAT, lon=BASE_LON)
    await age_driver(container, 206, heartbeat_s=80, location_s=10)
    assert (await client.post("/api/drivers/heartbeat", headers=headers)).json()["availability"] == "ONLINE"
    await sweep_once(container)
    assert (await driver_status(client, headers))["availability"] == "ONLINE"


async def test_driver_goes_offline_after_90_seconds_without_heartbeat(client, container, telegram):
    driver = await register_driver(client, 207, "01F666GG", lat=BASE_LAT, lon=BASE_LON)
    passenger = await register_passenger(client, 208)

    await age_driver(container, 207, heartbeat_s=89, location_s=10)
    await sweep_once(container)
    assert (await driver_status(client, driver))["availability"] == "ONLINE"

    await age_driver(container, 207, heartbeat_s=91, location_s=10)
    nearby = await client.get("/api/drivers/nearby", params={"lat": BASE_LAT, "lon": BASE_LON}, headers=passenger)
    assert nearby.json()["drivers"] == []  # hidden even before the sweeper runs

    await sweep_once(container)
    assert (await driver_status(client, driver))["availability"] == "OFFLINE"
    assert any("liniyadan chiqarildingiz" in text for text in telegram.texts_for(207))

    # Coming back requires a fresh GPS fix through "go online", heartbeats alone are refused.
    assert (await client.post("/api/drivers/heartbeat", headers=driver)).status_code == 409
    back = await client.post("/api/drivers/online", json={"lat": BASE_LAT, "lon": BASE_LON}, headers=driver)
    assert back.json()["availability"] == "ONLINE"


async def test_stale_location_marks_driver_location_stale(client, container):
    driver = await register_driver(client, 209, "01G777HH", lat=BASE_LAT, lon=BASE_LON)
    passenger = await register_passenger(client, 210)
    await age_driver(container, 209, heartbeat_s=5, location_s=60)
    await sweep_once(container)
    assert (await driver_status(client, driver))["availability"] == "LOCATION_STALE"
    nearby = await client.get("/api/drivers/nearby", params={"lat": BASE_LAT, "lon": BASE_LON}, headers=passenger)
    assert nearby.json()["drivers"] == []

    lat, lon = offset(BASE_LAT, BASE_LON, north_m=50)
    response = await client.post("/api/drivers/location", json={"lat": lat, "lon": lon}, headers=driver)
    assert response.json()["availability"] == "ONLINE"


async def test_gps_updates_move_the_driver(client):
    driver = await register_driver(client, 211, "01H888II", lat=BASE_LAT, lon=BASE_LON)
    passenger = await register_passenger(client, 212)
    lat, lon = offset(BASE_LAT, BASE_LON, north_m=1200)
    await client.post("/api/drivers/location", json={"lat": lat, "lon": lon, "accuracy": 8}, headers=driver)
    drivers = (await client.get("/api/drivers/nearby", params={"lat": BASE_LAT, "lon": BASE_LON},
                                headers=passenger)).json()["drivers"]
    assert len(drivers) == 1
    assert abs(drivers[0]["lat"] - lat) < 1e-4 and abs(drivers[0]["lon"] - lon) < 1e-4


async def test_nearby_search_respects_5km_radius_and_orders_by_distance(client):
    passenger = await register_passenger(client, 213)
    far = offset(BASE_LAT, BASE_LON, north_m=5200)
    edge = offset(BASE_LAT, BASE_LON, east_m=4900)
    near = offset(BASE_LAT, BASE_LON, north_m=300)
    await register_driver(client, 214, "01J001AA", lat=far[0], lon=far[1])
    await register_driver(client, 215, "01J002AA", lat=edge[0], lon=edge[1])
    await register_driver(client, 216, "01J003AA", lat=near[0], lon=near[1])
    offline = await register_driver(client, 217, "01J004AA", lat=near[0], lon=near[1])
    await client.post("/api/drivers/offline", headers=offline)

    body = (await client.get("/api/drivers/nearby", params={"lat": BASE_LAT, "lon": BASE_LON},
                             headers=passenger)).json()
    assert body["radius_m"] == 5000
    coords = [(round(d["lat"], 4), round(d["lon"], 4)) for d in body["drivers"]]
    assert coords == [(round(near[0], 4), round(near[1], 4)), (round(edge[0], 4), round(edge[1], 4))]
    assert all(len(d["id"]) == 16 for d in body["drivers"])  # opaque ids, no internal ids or names


async def test_only_passengers_can_see_nearby_drivers(client):
    driver = await register_driver(client, 218, "01K001AA", lat=BASE_LAT, lon=BASE_LON)
    response = await client.get("/api/drivers/nearby", params={"lat": BASE_LAT, "lon": BASE_LON}, headers=driver)
    assert response.status_code == 403
