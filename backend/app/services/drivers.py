import hashlib
import hmac
import logging
from datetime import datetime

from sqlalchemy import func, select, update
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
    Ride,
    User,
    UserRole,
    VerificationStatus,
)
from app.notifications import messages
from app.notifications.notifier import Notifier
from app.schemas.common import LocationUpdate
from app.schemas.drivers import DriverProfileUpdate, DriverStatusOut, NearbyDriverOut, NearbyDriversOut
from app.services.availability import available_driver_conditions, heartbeat_cutoff, location_cutoff
from app.services.geo import point_expr, wkt_point
from app.services.media import MediaStorage
from app.services.rides import RideService
from app.services.users import driver_missing_fields

logger = logging.getLogger(__name__)

_OFFLINE_ERROR = "Siz liniyada emassiz. Davom etish uchun «Ishni boshlash» tugmasini bosing."


class DriverService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        notifier: Notifier,
        rides: RideService,
        media: MediaStorage | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.notifier = notifier
        self.rides = rides
        self.media = media

    async def get_profile(self, user: User) -> DriverProfile | None:
        return await self.session.scalar(select(DriverProfile).where(DriverProfile.user_id == user.id))

    async def require_profile(self, user: User) -> DriverProfile:
        profile = await self.get_profile(user)
        if profile is None or user.role != UserRole.DRIVER:
            raise ForbiddenError("Avval haydovchi sifatida ro'yxatdan o'ting.", code="not_a_driver")
        return profile

    async def _lock_location(self, driver_id: int) -> DriverLocation:
        location = await self.session.scalar(
            select(DriverLocation)
            .where(DriverLocation.driver_id == driver_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if location is None:
            raise NotFoundError(code="driver_location_missing")
        return location

    # ------------------------------------------------------------------ profile

    async def save_profile(self, user: User, data: DriverProfileUpdate) -> DriverProfile:
        if user.role != UserRole.DRIVER:
            raise ForbiddenError("Avval haydovchi rolini tanlang.", code="not_a_driver")
        profile = await self.get_profile(user)
        try:
            if profile is None:
                profile = DriverProfile(
                    user_id=user.id,
                    vehicle_registration_number=data.vehicle_registration_number,
                    vehicle_color=data.vehicle_color,
                    verification_status=VerificationStatus.PENDING
                    if self.settings.driver_require_approval
                    else VerificationStatus.APPROVED,
                )
                self.session.add(profile)
                await self.session.flush()
                self.session.add(DriverLocation(driver_id=profile.id, availability=DriverAvailability.OFFLINE))
            else:
                if profile.vehicle_registration_number != data.vehicle_registration_number:
                    await self._ensure_not_working(profile)
                    if self.settings.driver_require_approval:
                        profile.verification_status = VerificationStatus.PENDING
                profile.vehicle_registration_number = data.vehicle_registration_number
                profile.vehicle_color = data.vehicle_color
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                "Bu davlat raqami boshqa haydovchiga biriktirilgan.", code="plate_taken"
            ) from exc
        return profile

    async def save_photo(self, user: User, data: bytes) -> DriverProfile:
        if self.media is None:
            raise RuntimeError("media storage is not configured")
        profile = await self.get_profile(user)
        if profile is None:
            raise ValidationFailedError("Avval mashina ma'lumotlarini kiriting.", code="driver_profile_missing")
        new_path = self.media.save_vehicle_photo(data)
        old_path = profile.vehicle_photo_path
        profile.vehicle_photo_path = new_path
        await self.session.commit()
        self.media.delete(old_path)
        return profile

    async def _ensure_not_working(self, profile: DriverProfile) -> None:
        availability = await self.session.scalar(
            select(DriverLocation.availability).where(DriverLocation.driver_id == profile.id)
        )
        if availability not in (None, DriverAvailability.OFFLINE):
            raise ConflictError("Ma'lumotlarni o'zgartirish uchun avval ishni tugating.", code="driver_not_offline")

    async def status(self, user: User) -> DriverStatusOut:
        profile = await self.require_profile(user)
        location = await self.session.get(DriverLocation, profile.id, populate_existing=True)
        missing = driver_missing_fields(user, profile, self.settings.driver_require_approval)
        active_ride_id = await self.session.scalar(
            select(Ride.id).where(Ride.driver_id == profile.id, Ride.status.in_(DRIVER_ACTIVE_RIDE_STATUSES))
        )
        return DriverStatusOut(
            availability=location.availability if location else DriverAvailability.OFFLINE,
            last_heartbeat=location.last_heartbeat if location else None,
            last_location_update=location.last_location_update if location else None,
            can_go_online=not missing,
            missing=missing,
            pending_offer=await self.rides.pending_offer_out(profile.id),
            active_ride_id=str(active_ride_id) if active_ride_id else None,
        )

    # ------------------------------------------------------------------ availability

    async def go_online(self, user: User, position: LocationUpdate) -> DriverStatusOut:
        profile = await self.require_profile(user)
        missing = driver_missing_fields(user, profile, self.settings.driver_require_approval)
        if missing:
            raise ValidationFailedError(
                "Ishni boshlashdan oldin profilni to'liq to'ldiring.", code="profile_incomplete",
                details={"missing": missing},
            )
        has_passenger_ride = await self.session.scalar(
            select(func.count()).select_from(Ride).where(
                Ride.passenger_id == user.id, Ride.status.in_(PASSENGER_ACTIVE_RIDE_STATUSES)
            )
        )
        if has_passenger_ride:
            raise ConflictError("Sizda yo'lovchi sifatida faol buyurtma bor.", code="active_ride_exists")

        location = await self._lock_location(profile.id)
        now = clock.now_utc()
        if location.availability == DriverAvailability.BUSY:
            location.last_heartbeat = now
            self._apply_position(location, position, now)
        else:
            location.availability = DriverAvailability.ONLINE
            location.went_online_at = now
            location.last_heartbeat = now
            self._apply_position(location, position, now)
        await self.session.commit()
        logger.info("driver online", extra={"driver_id": profile.id})
        await self.notifier.push(user.id, "driver.status", {"availability": location.availability})
        return await self.status(user)

    async def go_offline(self, user: User) -> DriverStatusOut:
        profile = await self.require_profile(user)
        location = await self._lock_location(profile.id)
        if location.availability == DriverAvailability.BUSY:
            await self.session.rollback()
            raise ConflictError("Faol safaringiz bor. Avval uni yakunlang.", code="driver_busy")
        self._set_offline(location)
        await self.session.commit()
        logger.info("driver offline (manual)", extra={"driver_id": profile.id})
        await self.rides.release_driver_offers(profile.id)
        await self.notifier.push(user.id, "driver.status", {"availability": DriverAvailability.OFFLINE})
        return await self.status(user)

    async def heartbeat(self, user: User) -> DriverAvailability:
        profile = await self.require_profile(user)
        location = await self._lock_location(profile.id)
        if location.availability == DriverAvailability.OFFLINE:
            await self.session.rollback()
            raise ConflictError(_OFFLINE_ERROR, code="driver_offline")
        location.last_heartbeat = clock.now_utc()
        await self.session.commit()
        return location.availability

    async def update_location(self, user: User, position: LocationUpdate) -> DriverAvailability:
        profile = await self.require_profile(user)
        location = await self._lock_location(profile.id)
        if location.availability == DriverAvailability.OFFLINE:
            await self.session.rollback()
            raise ConflictError(_OFFLINE_ERROR, code="driver_offline")
        now = clock.now_utc()
        location.last_heartbeat = now
        self._apply_position(location, position, now)
        if location.availability == DriverAvailability.LOCATION_STALE:
            location.availability = DriverAvailability.ONLINE
        availability = location.availability
        await self.session.commit()
        if availability == DriverAvailability.BUSY:
            await self.rides.publish_driver_position(profile.id, position.lat, position.lon, now)
        return availability

    @staticmethod
    def _apply_position(location: DriverLocation, position: LocationUpdate, now: datetime) -> None:
        location.location = wkt_point(position.lat, position.lon)
        location.accuracy_m = position.accuracy
        location.last_location_update = now

    @staticmethod
    def _set_offline(location: DriverLocation) -> None:
        location.availability = DriverAvailability.OFFLINE
        location.location = None
        location.accuracy_m = None
        location.went_online_at = None

    # ------------------------------------------------------------------ passenger-facing search

    def _public_id(self, driver_id: int) -> str:
        key = self.settings.jwt_secret.get_secret_value().encode()
        return hmac.new(key, f"driver:{driver_id}".encode(), hashlib.sha256).hexdigest()[:16]

    async def nearby(self, lat: float, lon: float, exclude_user_id: int | None = None) -> NearbyDriversOut:
        now = clock.now_utc()
        center = point_expr(lat, lon)
        distance = func.ST_Distance(DriverLocation.location, center)
        stmt = (
            select(DriverLocation.driver_id, DriverLocation.lat, DriverLocation.lon, DriverLocation.last_location_update)
            .join(DriverProfile, DriverProfile.id == DriverLocation.driver_id)
            .where(
                *available_driver_conditions(now, self.settings),
                func.ST_DWithin(DriverLocation.location, center, self.settings.nearby_radius_meters),
            )
            .order_by(distance)
            .limit(self.settings.nearby_max_results)
        )
        if exclude_user_id is not None:
            stmt = stmt.where(DriverProfile.user_id != exclude_user_id)
        rows = (await self.session.execute(stmt)).all()
        return NearbyDriversOut(
            radius_m=self.settings.nearby_radius_meters,
            drivers=[
                NearbyDriverOut(
                    id=self._public_id(row.driver_id),
                    lat=round(row.lat, 5),
                    lon=round(row.lon, 5),
                    updated_at=row.last_location_update,
                )
                for row in rows
            ],
        )

    # ------------------------------------------------------------------ periodic maintenance

    async def sweep_availability(self) -> list[int]:
        """Backend-authoritative availability: stale GPS -> LOCATION_STALE, silent heartbeat -> OFFLINE.

        BUSY drivers are left alone: an active ride is never cancelled by a dropped connection.
        """
        now = clock.now_utc()
        await self.session.execute(
            update(DriverLocation)
            .where(
                DriverLocation.availability == DriverAvailability.ONLINE,
                (DriverLocation.last_location_update.is_(None))
                | (DriverLocation.last_location_update < location_cutoff(now, self.settings)),
            )
            .values(availability=DriverAvailability.LOCATION_STALE, updated_at=now)
        )
        offline_ids = (
            await self.session.scalars(
                update(DriverLocation)
                .where(
                    DriverLocation.availability.in_((DriverAvailability.ONLINE, DriverAvailability.LOCATION_STALE)),
                    (DriverLocation.last_heartbeat.is_(None))
                    | (DriverLocation.last_heartbeat < heartbeat_cutoff(now, self.settings)),
                )
                .values(
                    availability=DriverAvailability.OFFLINE,
                    location=None,
                    accuracy_m=None,
                    went_online_at=None,
                    updated_at=now,
                )
                .returning(DriverLocation.driver_id)
            )
        ).all()
        await self.session.commit()

        for driver_id in offline_ids:
            logger.info("driver auto offline (heartbeat timeout)", extra={"driver_id": driver_id})
            await self.rides.release_driver_offers(driver_id)
            row = (
                await self.session.execute(
                    select(User.id, User.telegram_id)
                    .join(DriverProfile, DriverProfile.user_id == User.id)
                    .where(DriverProfile.id == driver_id)
                )
            ).one_or_none()
            if row:
                await self.notifier.push(row.id, "driver.status", {"availability": DriverAvailability.OFFLINE})
                await self.notifier.message(
                    row.telegram_id, messages.DRIVER_AUTO_OFFLINE_TEXT, messages.open_app_keyboard(self.settings.webapp_url)
                )
        return list(offline_ids)
