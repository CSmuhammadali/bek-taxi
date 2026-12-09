import asyncio
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core import clock
from app.models import OfferStatus, RideEvent, RideOffer
from app.services.ride_state import ALLOWED_TRANSITIONS, can_transition
from app.models import RideStatus
from app.workers.sweeper import sweep_once
from tests.helpers import (
    BASE_LAT,
    BASE_LON,
    age_driver,
    driver_status,
    expire_offers_now,
    offset,
    register_driver,
    register_passenger,
)

PICKUP = {"lat": BASE_LAT, "lon": BASE_LON}


async def _three_drivers(client):
    """Driver A 450 m, B 900 m, C 1.8 km from the pickup (the example from the spec)."""
    a = offset(BASE_LAT, BASE_LON, north_m=450)
    b = offset(BASE_LAT, BASE_LON, east_m=900)
    c = offset(BASE_LAT, BASE_LON, north_m=-1800)
    return (
        await register_driver(client, 301, "01A301AA", lat=a[0], lon=a[1]),
        await register_driver(client, 302, "01A302AA", lat=b[0], lon=b[1]),
        await register_driver(client, 303, "01A303AA", lat=c[0], lon=c[1]),
    )


async def _request(client, passenger, destination=None):
    response = await client.post("/api/rides", json={"pickup": PICKUP, "destination": destination}, headers=passenger)
    assert response.status_code == 201, response.text
    return response.json()


async def _pending_offer(client, driver_headers):
    return (await driver_status(client, driver_headers))["pending_offer"]


async def test_ride_without_destination_is_valid(client):
    passenger = await register_passenger(client, 300)
    await _three_drivers(client)
    ride = await _request(client, passenger)
    assert ride["destination"] is None
    assert ride["status"] == "OFFERED"


async def test_ride_with_destination(client):
    passenger = await register_passenger(client, 300)
    await _three_drivers(client)
    ride = await _request(client, passenger, destination={"lat": 41.33, "lon": 69.30})
    assert ride["destination"] == {"lat": pytest.approx(41.33), "lon": pytest.approx(69.30)}


async def test_offer_goes_to_nearest_driver_first_and_only_to_one(client, telegram):
    passenger = await register_passenger(client, 300)
    a, b, c = await _three_drivers(client)
    ride = await _request(client, passenger)

    offer = await _pending_offer(client, a)
    assert offer["ride_id"] == ride["id"]
    assert offer["distance_m"] == pytest.approx(450, abs=5)
    assert offer["passenger_first_name"] == "Aziza"
    assert await _pending_offer(client, b) is None
    assert await _pending_offer(client, c) is None
    assert len(telegram.texts_for(301)) == 1 and "Yangi buyurtma" in telegram.texts_for(301)[0]
    assert telegram.texts_for(302) == []


async def test_sequential_offers_after_reject_and_expiry(client, container, telegram):
    passenger = await register_passenger(client, 300)
    a, b, c = await _three_drivers(client)
    ride = await _request(client, passenger)

    assert (await client.post(f"/api/rides/{ride['id']}/reject", headers=a)).status_code == 204
    assert await _pending_offer(client, a) is None
    assert (await _pending_offer(client, b))["ride_id"] == ride["id"]
    assert any("rad etildi" in e["text"] for e in telegram.edits)

    await expire_offers_now(container)
    await sweep_once(container)
    assert await _pending_offer(client, b) is None
    assert (await _pending_offer(client, c))["ride_id"] == ride["id"]

    # The driver who already passed is never offered the same ride again.
    await client.post(f"/api/rides/{ride['id']}/reject", headers=c)
    final = (await client.get(f"/api/rides/{ride['id']}", headers=passenger)).json()
    assert final["status"] == "NO_DRIVERS"
    assert any("topilmadi" in t for t in telegram.texts_for(300))

    async with container.sessionmaker() as session:
        offers = (await session.scalars(select(RideOffer).order_by(RideOffer.sent_at))).all()
        events = (await session.scalars(select(RideEvent.event_type).order_by(RideEvent.id))).all()
    assert [o.status for o in offers] == [OfferStatus.REJECTED, OfferStatus.EXPIRED, OfferStatus.REJECTED]
    assert events.count("OFFER_SENT") == 3 and "NO_DRIVERS" in events


async def test_no_drivers_within_radius(client):
    passenger = await register_passenger(client, 300)
    far = offset(BASE_LAT, BASE_LON, north_m=6000)
    await register_driver(client, 304, "01A304AA", lat=far[0], lon=far[1])
    ride = await _request(client, passenger)
    assert ride["status"] == "NO_DRIVERS"


async def test_stale_and_busy_drivers_are_not_offered(client, container):
    passenger = await register_passenger(client, 300)
    a, b, _ = await _three_drivers(client)
    await age_driver(container, 301, heartbeat_s=5, location_s=120)  # A: GPS stale
    ride = await _request(client, passenger)
    assert await _pending_offer(client, a) is None
    assert (await _pending_offer(client, b))["ride_id"] == ride["id"]


async def test_accept_assigns_driver_and_marks_busy(client, telegram):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)

    response = await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    assert response.status_code == 200, response.text
    driver_view = response.json()
    assert driver_view["status"] == "ACCEPTED"
    assert driver_view["passenger"]["phone_number"] == "+998901112233"
    assert (await driver_status(client, a))["availability"] == "BUSY"

    passenger_view = (await client.get("/api/rides/active", headers=passenger)).json()["ride"]
    assert passenger_view["driver"]["vehicle_registration_number"] == "01A301AA"
    assert passenger_view["driver"]["location_fresh"] is True
    assert passenger_view["distance_to_pickup_m"] == pytest.approx(450, abs=5)
    assert any("Haydovchi topildi" in t for t in telegram.texts_for(300))


async def test_atomic_acceptance_under_concurrency(client):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)
    results = await asyncio.gather(
        *[client.post(f"/api/rides/{ride['id']}/accept", headers=a) for _ in range(5)]
    )
    codes = sorted(r.status_code for r in results)
    assert codes.count(200) == 1
    assert all(code == 409 for code in codes if code != 200)


async def test_other_driver_cannot_accept_or_modify(client):
    passenger = await register_passenger(client, 300)
    a, b, _ = await _three_drivers(client)
    ride = await _request(client, passenger)
    assert (await client.post(f"/api/rides/{ride['id']}/accept", headers=b)).status_code == 404
    await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    for action in ("arrived", "start", "complete", "cancel"):
        assert (await client.post(f"/api/rides/{ride['id']}/{action}", headers=b)).status_code == 404
    assert (await client.get(f"/api/rides/{ride['id']}", headers=b)).status_code == 404


async def test_passenger_cannot_act_as_driver_and_strangers_cannot_read(client):
    passenger = await register_passenger(client, 300)
    stranger = await register_passenger(client, 399, phone="+998909998877")
    await _three_drivers(client)
    ride = await _request(client, passenger)
    assert (await client.post(f"/api/rides/{ride['id']}/accept", headers=passenger)).status_code == 403
    assert (await client.get(f"/api/rides/{ride['id']}", headers=stranger)).status_code == 404
    assert (await client.post(f"/api/rides/{ride['id']}/cancel", headers=stranger)).status_code == 404


async def test_expired_offer_cannot_be_accepted(client, container):
    passenger = await register_passenger(client, 300)
    a, b, _ = await _three_drivers(client)
    ride = await _request(client, passenger)
    await expire_offers_now(container)
    response = await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "offer_expired"
    assert (await _pending_offer(client, b))["ride_id"] == ride["id"]


async def test_full_ride_lifecycle_and_state_enforcement(client, telegram):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride_id = (await _request(client, passenger))["id"]
    await client.post(f"/api/rides/{ride_id}/accept", headers=a)

    early = await client.post(f"/api/rides/{ride_id}/start", headers=a)
    assert early.status_code == 409 and early.json()["error"]["code"] == "invalid_ride_transition"
    assert (await client.post(f"/api/rides/{ride_id}/complete", headers=a)).status_code == 409

    assert (await client.post(f"/api/rides/{ride_id}/arrived", headers=a)).json()["status"] == "ARRIVED"
    assert (await client.post(f"/api/rides/{ride_id}/start", headers=a)).json()["status"] == "IN_PROGRESS"
    assert (await client.post(f"/api/rides/{ride_id}/cancel", headers=passenger)).status_code == 409
    assert (await client.post(f"/api/rides/{ride_id}/complete", headers=a)).json()["status"] == "COMPLETED"

    assert (await driver_status(client, a))["availability"] == "ONLINE"
    assert (await client.get("/api/rides/active", headers=passenger)).json()["ride"] is None
    texts = telegram.texts_for(300)
    assert any("yetib keldi" in t for t in texts) and any("yakunlandi" in t for t in texts)


async def test_passenger_cancel_while_searching_closes_offer(client, telegram):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)
    response = await client.post(f"/api/rides/{ride['id']}/cancel", json={"reason": "Rejam o'zgardi"}, headers=passenger)
    assert response.json()["status"] == "CANCELLED"
    assert await _pending_offer(client, a) is None
    assert any("bekor qilindi" in e["text"] for e in telegram.edits)


async def test_driver_cancel_after_accept_frees_driver(client, telegram):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)
    await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    response = await client.post(f"/api/rides/{ride['id']}/cancel", headers=a)
    assert response.json()["status"] == "CANCELLED"
    assert (await driver_status(client, a))["availability"] == "ONLINE"
    assert any("Haydovchi buyurtmani bekor qildi" in t for t in telegram.texts_for(300))


async def test_one_active_ride_per_passenger(client):
    passenger = await register_passenger(client, 300)
    await _three_drivers(client)
    await _request(client, passenger)
    response = await client.post("/api/rides", json={"pickup": PICKUP}, headers=passenger)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "active_ride_exists"


async def test_concurrent_rides_never_share_a_driver(client):
    p1 = await register_passenger(client, 310)
    p2 = await register_passenger(client, 311, phone="+998901110000")
    await register_driver(client, 312, "01A312AA", lat=BASE_LAT, lon=BASE_LON)
    r1, r2 = await asyncio.gather(
        client.post("/api/rides", json={"pickup": PICKUP}, headers=p1),
        client.post("/api/rides", json={"pickup": PICKUP}, headers=p2),
    )
    statuses = sorted([r1.json()["status"], r2.json()["status"]])
    assert statuses == ["NO_DRIVERS", "OFFERED"]


async def test_database_forbids_two_pending_offers_for_one_ride(client, container):
    passenger = await register_passenger(client, 300)
    await _three_drivers(client)
    ride = await _request(client, passenger)
    async with container.sessionmaker() as session:
        driver_ids = (await session.scalars(text("SELECT id FROM driver_profiles ORDER BY id"))).all()
        now = clock.now_utc()
        session.add(RideOffer(id=uuid.uuid4(), ride_id=uuid.UUID(ride["id"]), driver_id=driver_ids[2],
                              status=OfferStatus.PENDING, sent_at=now, expires_at=now))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_driver_going_offline_passes_offer_on(client):
    passenger = await register_passenger(client, 300)
    a, b, _ = await _three_drivers(client)
    ride = await _request(client, passenger)
    await client.post("/api/drivers/offline", headers=a)
    assert (await _pending_offer(client, b))["ride_id"] == ride["id"]


async def test_busy_driver_is_not_auto_offlined_and_ride_survives(client, container):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)
    await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    await age_driver(container, 301, heartbeat_s=200, location_s=200)
    await sweep_once(container)
    view = (await client.get("/api/rides/active", headers=passenger)).json()["ride"]
    assert view["status"] == "ACCEPTED"
    assert view["driver"]["location_fresh"] is False


async def test_search_expires_after_timeout(client, container, telegram):
    passenger = await register_passenger(client, 300)
    await _three_drivers(client)
    ride = await _request(client, passenger)
    async with container.sessionmaker() as session:
        await session.execute(text("UPDATE rides SET created_at = now() - interval '1 hour'"))
        await session.commit()
    await sweep_once(container)
    view = (await client.get(f"/api/rides/{ride['id']}", headers=passenger)).json()
    assert view["status"] == "EXPIRED"


async def test_live_distance_updates_with_driver_gps(client):
    passenger = await register_passenger(client, 300)
    a, *_ = await _three_drivers(client)
    ride = await _request(client, passenger)
    await client.post(f"/api/rides/{ride['id']}/accept", headers=a)
    for meters in (300, 120):
        lat, lon = offset(BASE_LAT, BASE_LON, north_m=meters)
        await client.post("/api/drivers/location", json={"lat": lat, "lon": lon}, headers=a)
        view = (await client.get("/api/rides/active", headers=passenger)).json()["ride"]
        assert view["distance_to_pickup_m"] == pytest.approx(meters, abs=3)


def test_state_machine_has_no_way_out_of_terminal_states():
    for terminal in (RideStatus.COMPLETED, RideStatus.CANCELLED, RideStatus.NO_DRIVERS, RideStatus.EXPIRED):
        assert ALLOWED_TRANSITIONS[terminal] == frozenset()
    assert not can_transition(RideStatus.ACCEPTED, RideStatus.COMPLETED)
    assert not can_transition(RideStatus.IN_PROGRESS, RideStatus.CANCELLED)
    assert can_transition(RideStatus.OFFERED, RideStatus.SEARCHING)
