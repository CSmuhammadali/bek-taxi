"""Ride lifecycle and sequential nearest-driver matching.

Row locks are always taken in the same order — ride, then offer, then driver location —
so concurrent accept / reject / cancel / expiry calls cannot deadlock each other.
Partial unique indexes back every invariant (one pending offer per ride and per driver,
one active ride per passenger and per driver) in case application checks race.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailedError
from app.models import (
    DRIVER_ACTIVE_RIDE_STATUSES,
    PASSENGER_ACTIVE_RIDE_STATUSES,
    DriverAvailability,
    DriverLocation,
    DriverProfile,
    OfferStatus,
    Ride,
    RideEvent,
    RideOffer,
    RideStatus,
    User,
    UserRole,
)
from app.notifications import messages
from app.notifications.notifier import Notifier
from app.schemas.common import GeoPoint
from app.schemas.rides import OfferOut, PartyDriverOut, PartyPassengerOut, RideOut
from app.services.availability import availability_after_ride, available_driver_conditions, location_cutoff
from app.services.geo import point_expr, wkt_point
from app.services.ride_state import DRIVER_CANCELLABLE, PASSENGER_CANCELLABLE, ensure_transition
from app.services.users import basic_missing_fields

logger = logging.getLogger(__name__)

_DISPATCH_ATTEMPTS = 3
_ORPHAN_GRACE_SECONDS = 3
_OFFER_GONE = {
    OfferStatus.ACCEPTED: "Bu buyurtmani allaqachon qabul qilgansiz.",
    OfferStatus.REJECTED: "Bu buyurtma rad etilgan.",
    OfferStatus.EXPIRED: "Javob berish vaqti tugagan.",
    OfferStatus.CANCELLED: "Bu buyurtma bekor qilingan.",
}


class RideService:
    def __init__(self, session: AsyncSession, settings: Settings, notifier: Notifier) -> None:
        self.session = session
        self.settings = settings
        self.notifier = notifier

    # ------------------------------------------------------------------ queries

    async def _lock_ride(self, ride_id: uuid.UUID) -> Ride | None:
        return await self.session.scalar(
            select(Ride).where(Ride.id == ride_id).with_for_update().execution_options(populate_existing=True)
        )

    async def _lock_offer(self, offer_id: uuid.UUID) -> RideOffer | None:
        return await self.session.scalar(
            select(RideOffer)
            .where(RideOffer.id == offer_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def _lock_location(self, driver_id: int) -> DriverLocation | None:
        return await self.session.scalar(
            select(DriverLocation)
            .where(DriverLocation.driver_id == driver_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def _driver_profile_of(self, user: User) -> DriverProfile | None:
        return await self.session.scalar(select(DriverProfile).where(DriverProfile.user_id == user.id))

    async def _require_driver(self, user: User) -> DriverProfile:
        profile = await self._driver_profile_of(user)
        if profile is None or user.role != UserRole.DRIVER:
            raise ForbiddenError("Bu amal faqat haydovchilar uchun.", code="not_a_driver")
        return profile

    async def _driver_user(self, driver_id: int) -> tuple[DriverProfile, User]:
        row = (
            await self.session.execute(
                select(DriverProfile, User).join(User, User.id == DriverProfile.user_id).where(DriverProfile.id == driver_id)
            )
        ).one()
        return row[0], row[1]

    async def get_ride(self, ride_id: uuid.UUID) -> Ride:
        ride = await self.session.scalar(
            select(Ride).where(Ride.id == ride_id).execution_options(populate_existing=True)
        )
        if ride is None:
            raise NotFoundError("Buyurtma topilmadi.", code="ride_not_found")
        return ride

    def _transition(
        self, ride: Ride, target: RideStatus, actor_id: int | None, event_type: str | None = None, **metadata: Any
    ) -> None:
        if ride.status != target:
            ensure_transition(ride.status, target)
        self.session.add(
            RideEvent(
                ride_id=ride.id,
                event_type=event_type or target.value,
                actor_id=actor_id,
                from_status=ride.status.value,
                to_status=target.value,
                event_metadata=metadata,
            )
        )
        ride.status = target

    # ------------------------------------------------------------------ views

    async def build_view(self, ride: Ride, viewer: User) -> RideOut:
        driver_profile = await self._driver_profile_of(viewer)
        if ride.passenger_id == viewer.id:
            viewer_role = "passenger"
        elif driver_profile is not None and ride.driver_id == driver_profile.id:
            viewer_role = "driver"
        else:
            raise NotFoundError("Buyurtma topilmadi.", code="ride_not_found")

        view = RideOut(
            id=ride.id,
            status=ride.status,
            viewer_role=viewer_role,
            pickup=GeoPoint(lat=ride.pickup_lat, lon=ride.pickup_lon),
            destination=GeoPoint(lat=ride.destination_lat, lon=ride.destination_lon)
            if ride.destination_lat is not None
            else None,
            created_at=ride.created_at,
            accepted_at=ride.accepted_at,
            arrived_at=ride.arrived_at,
            started_at=ride.started_at,
            finished_at=ride.finished_at,
            cancel_reason=ride.cancel_reason,
        )
        if ride.driver_id is None:
            return view

        profile, driver_user = await self._driver_user(ride.driver_id)
        active = ride.status in DRIVER_ACTIVE_RIDE_STATUSES
        location = await self.session.get(DriverLocation, ride.driver_id, populate_existing=True) if active else None
        has_location = location is not None and location.lat is not None
        if has_location and ride.status in (RideStatus.ACCEPTED, RideStatus.ARRIVED):
            view.distance_to_pickup_m = await self._distance(location.lat, location.lon, ride.pickup_lat, ride.pickup_lon)
        now = clock.now_utc()
        view.driver = PartyDriverOut(
            first_name=driver_user.first_name,
            last_name=driver_user.last_name,
            phone_number=driver_user.phone_number if active else None,
            vehicle_registration_number=profile.vehicle_registration_number,
            vehicle_color=profile.vehicle_color,
            photo_url=f"/api/media/vehicles/{profile.id}" if profile.vehicle_photo_path else None,
            location=GeoPoint(lat=location.lat, lon=location.lon) if has_location else None,
            location_updated_at=location.last_location_update if has_location else None,
            location_fresh=bool(
                has_location
                and location.last_location_update
                and location.last_location_update >= location_cutoff(now, self.settings)
            ),
        )
        if viewer_role == "driver":
            passenger = await self.session.get(User, ride.passenger_id)
            view.passenger = PartyPassengerOut(
                first_name=passenger.first_name,
                last_name=passenger.last_name,
                phone_number=passenger.phone_number if active else None,
            )
        return view

    async def _distance(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return float(await self.session.scalar(select(func.ST_Distance(point_expr(lat1, lon1), point_expr(lat2, lon2)))))

    async def get_view(self, viewer: User, ride_id: uuid.UUID) -> RideOut:
        return await self.build_view(await self.get_ride(ride_id), viewer)

    async def get_active_view(self, viewer: User) -> RideOut | None:
        ride = await self.session.scalar(
            select(Ride).where(Ride.passenger_id == viewer.id, Ride.status.in_(PASSENGER_ACTIVE_RIDE_STATUSES))
        )
        if ride is None:
            profile = await self._driver_profile_of(viewer)
            if profile is not None:
                ride = await self.session.scalar(
                    select(Ride).where(Ride.driver_id == profile.id, Ride.status.in_(DRIVER_ACTIVE_RIDE_STATUSES))
                )
        return await self.build_view(ride, viewer) if ride else None

    async def pending_offer_out(self, driver_id: int) -> OfferOut | None:
        offer = await self.session.scalar(
            select(RideOffer).where(RideOffer.driver_id == driver_id, RideOffer.status == OfferStatus.PENDING)
        )
        if offer is None or offer.expires_at <= clock.now_utc():
            return None
        return await self._offer_out(offer)

    async def _offer_out(self, offer: RideOffer) -> OfferOut:
        ride = await self.get_ride(offer.ride_id)
        passenger = await self.session.get(User, ride.passenger_id)
        return OfferOut(
            id=offer.id,
            ride_id=ride.id,
            pickup=GeoPoint(lat=ride.pickup_lat, lon=ride.pickup_lon),
            destination=GeoPoint(lat=ride.destination_lat, lon=ride.destination_lon)
            if ride.destination_lat is not None
            else None,
            distance_m=offer.distance_m,
            expires_at=offer.expires_at,
            passenger_first_name=passenger.first_name if passenger else None,
        )

    # ------------------------------------------------------------------ creation & matching

    async def create_ride(self, passenger: User, pickup: GeoPoint, destination: GeoPoint | None) -> RideOut:
        if passenger.role != UserRole.PASSENGER:
            raise ForbiddenError("Taksi chaqirish uchun yo'lovchi rejimiga o'ting.", code="not_a_passenger")
        if basic_missing_fields(passenger):
            raise ValidationFailedError("Avval ro'yxatdan o'tishni yakunlang.", code="profile_incomplete")

        ride = Ride(
            id=uuid.uuid4(),
            passenger_id=passenger.id,
            pickup_location=wkt_point(pickup.lat, pickup.lon),
            destination_location=wkt_point(destination.lat, destination.lon) if destination else None,
            status=RideStatus.SEARCHING,
        )
        self.session.add(ride)
        self.session.add(
            RideEvent(
                ride_id=ride.id,
                event_type="CREATED",
                actor_id=passenger.id,
                to_status=RideStatus.SEARCHING.value,
                event_metadata={"has_destination": destination is not None},
            )
        )
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Sizda allaqachon faol buyurtma bor.", code="active_ride_exists") from exc

        logger.info("ride created", extra={"ride_id": str(ride.id), "passenger_id": passenger.id})
        await self.dispatch_next(ride.id)
        return await self.get_view(passenger, ride.id)

    async def dispatch_next(self, ride_id: uuid.UUID) -> None:
        """Offer the ride to the nearest eligible driver who has not seen it yet (one at a time)."""
        for _ in range(_DISPATCH_ATTEMPTS):
            try:
                outcome = await self._dispatch_once(ride_id)
            except IntegrityError:
                await self.session.rollback()
                logger.info("dispatch raced with another transaction, retrying", extra={"ride_id": str(ride_id)})
                continue
            if outcome is not None:
                await self._announce_dispatch(*outcome)
            return
        logger.warning("dispatch gave up after retries", extra={"ride_id": str(ride_id)})

    async def _dispatch_once(self, ride_id: uuid.UUID) -> tuple[str, Ride, RideOffer | None] | None:
        ride = await self._lock_ride(ride_id)
        if ride is None or ride.status not in (RideStatus.SEARCHING, RideStatus.OFFERED):
            await self.session.rollback()
            return None
        has_pending = await self.session.scalar(
            select(exists().where(RideOffer.ride_id == ride.id, RideOffer.status == OfferStatus.PENDING))
        )
        if has_pending:
            await self.session.rollback()
            return None

        now = clock.now_utc()
        if ride.created_at + timedelta(seconds=self.settings.ride_search_timeout_seconds) <= now:
            ride.finished_at = now
            self._transition(ride, RideStatus.EXPIRED, None)
            await self.session.commit()
            return "expired", ride, None

        candidate = await self._find_candidate(ride, now)
        if candidate is None:
            ride.finished_at = now
            self._transition(ride, RideStatus.NO_DRIVERS, None)
            await self.session.commit()
            logger.info("no drivers for ride", extra={"ride_id": str(ride.id)})
            return "no_drivers", ride, None

        driver_id, distance = candidate
        offer = RideOffer(
            id=uuid.uuid4(),
            ride_id=ride.id,
            driver_id=driver_id,
            status=OfferStatus.PENDING,
            distance_m=distance,
            sent_at=now,
            expires_at=now + timedelta(seconds=self.settings.offer_timeout_seconds),
        )
        self.session.add(offer)
        self._transition(
            ride, RideStatus.OFFERED, None, "OFFER_SENT", driver_id=driver_id, distance_m=round(distance, 1),
            offer_id=str(offer.id),
        )
        await self.session.commit()
        logger.info("offer sent", extra={"ride_id": str(ride.id), "driver_id": driver_id, "distance_m": distance})
        return "offered", ride, offer

    async def _find_candidate(self, ride: Ride, now: datetime) -> tuple[int, float] | None:
        pickup = point_expr(ride.pickup_lat, ride.pickup_lon)
        distance = func.ST_Distance(DriverLocation.location, pickup)
        already_offered = select(RideOffer.driver_id).where(RideOffer.ride_id == ride.id)
        busy_with_offer = exists().where(
            RideOffer.driver_id == DriverLocation.driver_id, RideOffer.status == OfferStatus.PENDING
        )
        stmt = (
            select(DriverLocation.driver_id, distance.label("distance"))
            .join(DriverProfile, DriverProfile.id == DriverLocation.driver_id)
            .where(
                *available_driver_conditions(now, self.settings),
                func.ST_DWithin(DriverLocation.location, pickup, self.settings.nearby_radius_meters),
                DriverLocation.driver_id.not_in(already_offered),
                ~busy_with_offer,
                DriverProfile.user_id != ride.passenger_id,
            )
            .order_by(distance, DriverLocation.driver_id)
            .limit(1)
            .with_for_update(of=DriverLocation, skip_locked=True)
        )
        row = (await self.session.execute(stmt)).first()
        return (row.driver_id, float(row.distance)) if row else None

    async def _announce_dispatch(self, kind: str, ride: Ride, offer: RideOffer | None) -> None:
        passenger = await self.session.get(User, ride.passenger_id)
        await self.notifier.push(passenger.id, "ride.updated", await self.build_view(ride, passenger))
        if kind == "no_drivers":
            await self.notifier.message(passenger.telegram_id, messages.NO_DRIVERS_TEXT)
        elif kind == "expired":
            await self.notifier.message(passenger.telegram_id, messages.SEARCH_EXPIRED_TEXT)
        elif kind == "offered" and offer is not None:
            _, driver_user = await self._driver_user(offer.driver_id)
            offer_out = await self._offer_out(offer)
            await self.notifier.push(driver_user.id, "offer.new", offer_out)
            message_id = await self.notifier.message(
                driver_user.telegram_id,
                messages.offer_text(
                    offer.distance_m, ride.destination_lat is not None, passenger.first_name,
                    self.settings.offer_timeout_seconds,
                ),
                messages.offer_keyboard(str(offer.id), self.settings.webapp_url),
            )
            if message_id is not None:
                await self.session.execute(
                    update(RideOffer).where(RideOffer.id == offer.id).values(telegram_message_id=message_id)
                )
                await self.session.commit()
                offer.telegram_message_id = message_id

    # ------------------------------------------------------------------ driver responses

    async def _find_pending_offer_id(
        self, driver: DriverProfile, offer_id: uuid.UUID | None, ride_id: uuid.UUID | None
    ) -> RideOffer:
        conditions = [RideOffer.driver_id == driver.id]
        conditions.append(RideOffer.id == offer_id if offer_id else RideOffer.ride_id == ride_id)
        offer = await self.session.scalar(
            select(RideOffer).where(*conditions).order_by(RideOffer.sent_at.desc()).limit(1)
        )
        if offer is None:
            raise NotFoundError("Buyurtma topilmadi.", code="offer_not_found")
        if offer.status != OfferStatus.PENDING:
            raise ConflictError(_OFFER_GONE[offer.status], code=f"offer_{offer.status.value.lower()}")
        return offer

    async def accept_offer(
        self, driver_user: User, *, offer_id: uuid.UUID | None = None, ride_id: uuid.UUID | None = None
    ) -> RideOut:
        driver = await self._require_driver(driver_user)
        found = await self._find_pending_offer_id(driver, offer_id, ride_id)

        ride = await self._lock_ride(found.ride_id)
        offer = await self._lock_offer(found.id)
        now = clock.now_utc()
        offer_id, offer_status = offer.id, offer.status  # rollback expires ORM state
        if offer_status != OfferStatus.PENDING:
            await self.session.rollback()
            raise ConflictError(_OFFER_GONE[offer_status], code=f"offer_{offer_status.value.lower()}")
        if offer.expires_at <= now:
            await self.session.rollback()
            await self._close_offer(offer_id, OfferStatus.EXPIRED, "OFFER_EXPIRED", only_if_due=True)
            raise ConflictError(_OFFER_GONE[OfferStatus.EXPIRED], code="offer_expired")
        if ride.status != RideStatus.OFFERED or ride.driver_id is not None:
            await self.session.rollback()
            raise ConflictError("Bu buyurtma endi mavjud emas.", code="offer_not_available")

        location = await self._lock_location(driver.id)
        if (
            location is None
            or location.availability not in (DriverAvailability.ONLINE, DriverAvailability.LOCATION_STALE)
            or location.last_heartbeat is None
            or location.last_heartbeat < now - timedelta(seconds=self.settings.driver_offline_timeout_seconds)
        ):
            await self.session.rollback()
            raise ConflictError("Buyurtma olish uchun liniyada bo'lishingiz kerak.", code="driver_not_online")

        offer.status = OfferStatus.ACCEPTED
        offer.responded_at = now
        ride.driver_id = driver.id
        ride.accepted_at = now
        self._transition(ride, RideStatus.ACCEPTED, driver_user.id, offer_id=str(offer.id))
        location.availability = DriverAvailability.BUSY
        await self.session.execute(
            update(RideOffer)
            .where(RideOffer.ride_id == ride.id, RideOffer.status == OfferStatus.PENDING, RideOffer.id != offer.id)
            .values(status=OfferStatus.CANCELLED, responded_at=now)
        )
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Buyurtmani qabul qilib bo'lmadi.", code="accept_conflict") from exc

        logger.info("offer accepted", extra={"ride_id": str(ride.id), "driver_id": driver.id})
        await self._announce_offer_closed(offer, driver_user)
        passenger = await self.session.get(User, ride.passenger_id)
        passenger_view = await self.build_view(ride, passenger)
        await self.notifier.push(passenger.id, "ride.updated", passenger_view)
        await self.notifier.message(
            passenger.telegram_id,
            messages.ride_accepted_text(
                driver_user.full_name, passenger_view.driver.vehicle_color,
                passenger_view.driver.vehicle_registration_number, passenger_view.distance_to_pickup_m,
            ),
            messages.open_app_keyboard(self.settings.webapp_url),
        )
        driver_view = await self.build_view(ride, driver_user)
        await self.notifier.push(driver_user.id, "ride.updated", driver_view)
        await self.notifier.push(driver_user.id, "driver.status", {"availability": DriverAvailability.BUSY})
        return driver_view

    async def reject_offer(
        self, driver_user: User, *, offer_id: uuid.UUID | None = None, ride_id: uuid.UUID | None = None
    ) -> None:
        driver = await self._require_driver(driver_user)
        found = await self._find_pending_offer_id(driver, offer_id, ride_id)
        closed = await self._close_offer(found.id, OfferStatus.REJECTED, "OFFER_REJECTED", actor_id=driver_user.id)
        if closed is None:
            raise ConflictError("Bu buyurtma endi mavjud emas.", code="offer_not_available")

    async def _close_offer(
        self,
        offer_id: uuid.UUID,
        new_status: OfferStatus,
        event_type: str,
        *,
        actor_id: int | None = None,
        only_if_due: bool = False,
    ) -> RideOffer | None:
        ride_id = await self.session.scalar(select(RideOffer.ride_id).where(RideOffer.id == offer_id))
        if ride_id is None:
            return None
        ride = await self._lock_ride(ride_id)
        offer = await self._lock_offer(offer_id)
        now = clock.now_utc()
        if offer.status != OfferStatus.PENDING or (only_if_due and offer.expires_at > now):
            await self.session.rollback()
            return None
        offer.status = new_status
        offer.responded_at = now
        if ride.status == RideStatus.OFFERED:
            self._transition(ride, RideStatus.SEARCHING, actor_id, event_type, driver_id=offer.driver_id)
        await self.session.commit()
        logger.info("offer closed", extra={"offer_id": str(offer.id), "status": new_status.value})

        _, driver_user = await self._driver_user(offer.driver_id)
        await self._announce_offer_closed(offer, driver_user)
        await self.dispatch_next(ride.id)
        return offer

    async def _announce_offer_closed(self, offer: RideOffer, driver_user: User) -> None:
        await self.notifier.push(
            driver_user.id, "offer.closed", {"offer_id": offer.id, "ride_id": offer.ride_id, "status": offer.status}
        )
        if offer.telegram_message_id:
            await self.notifier.edit(
                driver_user.telegram_id, offer.telegram_message_id, messages.OFFER_CLOSED_TEXT[offer.status.value]
            )

    async def release_driver_offers(self, driver_id: int) -> None:
        """Hand pending offers of a driver who went offline to the next driver."""
        offer_ids = (
            await self.session.scalars(
                select(RideOffer.id).where(RideOffer.driver_id == driver_id, RideOffer.status == OfferStatus.PENDING)
            )
        ).all()
        for offer_id in offer_ids:
            await self._close_offer(offer_id, OfferStatus.EXPIRED, "OFFER_RELEASED")

    # ------------------------------------------------------------------ active ride

    async def mark_arrived(self, driver_user: User, ride_id: uuid.UUID) -> RideOut:
        return await self._driver_transition(driver_user, ride_id, RideStatus.ARRIVED)

    async def start_ride(self, driver_user: User, ride_id: uuid.UUID) -> RideOut:
        return await self._driver_transition(driver_user, ride_id, RideStatus.IN_PROGRESS)

    async def complete_ride(self, driver_user: User, ride_id: uuid.UUID) -> RideOut:
        return await self._driver_transition(driver_user, ride_id, RideStatus.COMPLETED)

    async def _driver_transition(self, driver_user: User, ride_id: uuid.UUID, target: RideStatus) -> RideOut:
        driver = await self._require_driver(driver_user)
        ride = await self._lock_ride(ride_id)
        if ride is None or ride.driver_id != driver.id:
            await self.session.rollback()
            raise NotFoundError("Buyurtma topilmadi.", code="ride_not_found")
        try:
            ensure_transition(ride.status, target)
        except ConflictError:
            await self.session.rollback()
            raise

        now = clock.now_utc()
        if target == RideStatus.ARRIVED:
            ride.arrived_at = now
        elif target == RideStatus.IN_PROGRESS:
            ride.started_at = now
        elif target == RideStatus.COMPLETED:
            ride.finished_at = now
            await self._free_driver(driver.id, now)
        self._transition(ride, target, driver_user.id)
        await self.session.commit()
        logger.info("ride status changed", extra={"ride_id": str(ride.id), "status": target.value})

        passenger = await self.session.get(User, ride.passenger_id)
        await self.notifier.push(passenger.id, "ride.updated", await self.build_view(ride, passenger))
        text = {
            RideStatus.ARRIVED: messages.DRIVER_ARRIVED_TEXT,
            RideStatus.IN_PROGRESS: messages.RIDE_STARTED_TEXT,
            RideStatus.COMPLETED: messages.RIDE_COMPLETED_TEXT,
        }[target]
        await self.notifier.message(passenger.telegram_id, text)
        driver_view = await self.build_view(ride, driver_user)
        await self.notifier.push(driver_user.id, "ride.updated", driver_view)
        return driver_view

    async def _free_driver(self, driver_id: int, now: datetime) -> DriverAvailability | None:
        location = await self._lock_location(driver_id)
        if location is None or location.availability != DriverAvailability.BUSY:
            return None
        location.availability = availability_after_ride(location, now, self.settings)
        if location.availability == DriverAvailability.OFFLINE:
            location.location = None
        return location.availability

    async def cancel_ride(self, user: User, ride_id: uuid.UUID, reason: str | None) -> RideOut:
        ride = await self._lock_ride(ride_id)
        if ride is None:
            raise NotFoundError("Buyurtma topilmadi.", code="ride_not_found")
        profile = await self._driver_profile_of(user)
        if ride.passenger_id == user.id:
            cancelled_by, allowed = "passenger", PASSENGER_CANCELLABLE
        elif profile is not None and ride.driver_id == profile.id:
            cancelled_by, allowed = "driver", DRIVER_CANCELLABLE
        else:
            await self.session.rollback()
            raise NotFoundError("Buyurtma topilmadi.", code="ride_not_found")
        if ride.status not in allowed:
            await self.session.rollback()
            raise ConflictError("Bu bosqichda buyurtmani bekor qilib bo'lmaydi.", code="cannot_cancel")

        now = clock.now_utc()
        pending_offers = (
            await self.session.scalars(
                select(RideOffer)
                .where(RideOffer.ride_id == ride.id, RideOffer.status == OfferStatus.PENDING)
                .with_for_update()
            )
        ).all()
        for offer in pending_offers:
            offer.status = OfferStatus.CANCELLED
            offer.responded_at = now
        driver_freed_availability = None
        if ride.driver_id is not None:
            driver_freed_availability = await self._free_driver(ride.driver_id, now)
        ride.cancel_reason = reason
        ride.finished_at = now
        self._transition(ride, RideStatus.CANCELLED, user.id, cancelled_by=cancelled_by)
        await self.session.commit()
        logger.info("ride cancelled", extra={"ride_id": str(ride.id), "by": cancelled_by})

        for offer in pending_offers:
            _, offered_driver = await self._driver_user(offer.driver_id)
            await self._announce_offer_closed(offer, offered_driver)

        passenger = await self.session.get(User, ride.passenger_id)
        await self.notifier.push(passenger.id, "ride.updated", await self.build_view(ride, passenger))
        if ride.driver_id is not None:
            _, driver_user = await self._driver_user(ride.driver_id)
            await self.notifier.push(driver_user.id, "ride.updated", await self.build_view(ride, driver_user))
            if driver_freed_availability:
                await self.notifier.push(driver_user.id, "driver.status", {"availability": driver_freed_availability})
            if cancelled_by == "passenger":
                await self.notifier.message(driver_user.telegram_id, messages.PASSENGER_CANCELLED_TEXT)
            else:
                await self.notifier.message(
                    passenger.telegram_id, messages.DRIVER_CANCELLED_TEXT,
                    messages.open_app_keyboard(self.settings.webapp_url),
                )
        return await self.build_view(ride, user)

    async def publish_driver_position(self, driver_id: int, lat: float, lon: float, updated_at: datetime) -> None:
        ride = await self.session.scalar(
            select(Ride).where(Ride.driver_id == driver_id, Ride.status.in_(DRIVER_ACTIVE_RIDE_STATUSES))
        )
        if ride is None:
            return
        distance = None
        if ride.status in (RideStatus.ACCEPTED, RideStatus.ARRIVED):
            distance = await self._distance(lat, lon, ride.pickup_lat, ride.pickup_lon)
        payload = {
            "ride_id": ride.id,
            "status": ride.status,
            "distance_to_pickup_m": distance,
            "driver_location": {"lat": lat, "lon": lon},
            "updated_at": updated_at,
        }
        _, driver_user = await self._driver_user(driver_id)
        await self.notifier.push(ride.passenger_id, "ride.driver_position", payload)
        await self.notifier.push(driver_user.id, "ride.driver_position", payload)

    # ------------------------------------------------------------------ periodic maintenance

    async def expire_due_offers(self, limit: int = 100) -> int:
        now = clock.now_utc()
        offer_ids = (
            await self.session.scalars(
                select(RideOffer.id)
                .where(RideOffer.status == OfferStatus.PENDING, RideOffer.expires_at <= now)
                .order_by(RideOffer.expires_at)
                .limit(limit)
            )
        ).all()
        await self.session.rollback()
        expired = 0
        for offer_id in offer_ids:
            if await self._close_offer(offer_id, OfferStatus.EXPIRED, "OFFER_EXPIRED", only_if_due=True):
                expired += 1
        return expired

    async def expire_stale_searches(self, limit: int = 100) -> int:
        cutoff = clock.now_utc() - timedelta(seconds=self.settings.ride_search_timeout_seconds)
        ride_ids = (
            await self.session.scalars(
                select(Ride.id)
                .where(Ride.status.in_((RideStatus.SEARCHING, RideStatus.OFFERED)), Ride.created_at <= cutoff)
                .limit(limit)
            )
        ).all()
        await self.session.rollback()
        expired = 0
        for ride_id in ride_ids:
            ride = await self._lock_ride(ride_id)
            if ride is None or ride.status not in (RideStatus.SEARCHING, RideStatus.OFFERED):
                await self.session.rollback()
                continue
            now = clock.now_utc()
            pending = (
                await self.session.scalars(
                    select(RideOffer)
                    .where(RideOffer.ride_id == ride.id, RideOffer.status == OfferStatus.PENDING)
                    .with_for_update()
                )
            ).all()
            for offer in pending:
                offer.status = OfferStatus.CANCELLED
                offer.responded_at = now
            ride.finished_at = now
            self._transition(ride, RideStatus.EXPIRED, None)
            await self.session.commit()
            expired += 1
            for offer in pending:
                _, driver_user = await self._driver_user(offer.driver_id)
                await self._announce_offer_closed(offer, driver_user)
            await self._announce_dispatch("expired", ride, None)
        return expired

    async def redispatch_orphans(self, limit: int = 100) -> int:
        """Rides left in SEARCHING without a pending offer (e.g. process died mid-dispatch)."""
        cutoff = clock.now_utc() - timedelta(seconds=_ORPHAN_GRACE_SECONDS)
        has_pending = exists().where(RideOffer.ride_id == Ride.id, RideOffer.status == OfferStatus.PENDING)
        ride_ids = (
            await self.session.scalars(
                select(Ride.id)
                .where(Ride.status == RideStatus.SEARCHING, Ride.updated_at <= cutoff, ~has_pending)
                .limit(limit)
            )
        ).all()
        await self.session.rollback()
        for ride_id in ride_ids:
            await self.dispatch_next(ride_id)
        return len(ride_ids)
