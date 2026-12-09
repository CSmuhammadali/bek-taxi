from datetime import datetime, timedelta

from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings
from app.models import DriverAvailability, DriverLocation, DriverProfile, VerificationStatus


def heartbeat_cutoff(now: datetime, settings: Settings) -> datetime:
    return now - timedelta(seconds=settings.driver_offline_timeout_seconds)


def location_cutoff(now: datetime, settings: Settings) -> datetime:
    return now - timedelta(seconds=settings.location_stale_after_seconds)


def available_driver_conditions(now: datetime, settings: Settings) -> list[ColumnElement[bool]]:
    """Filters every passenger-facing query uses, so a driver whose heartbeat or GPS went silent is
    never shown or offered a ride, even before the sweeper flips their status."""
    conditions = [
        DriverLocation.availability == DriverAvailability.ONLINE,
        DriverLocation.location.is_not(None),
        DriverLocation.last_heartbeat >= heartbeat_cutoff(now, settings),
        DriverLocation.last_location_update >= location_cutoff(now, settings),
    ]
    if settings.driver_require_approval:
        conditions.append(DriverProfile.verification_status == VerificationStatus.APPROVED)
    return conditions


def availability_after_ride(location: DriverLocation, now: datetime, settings: Settings) -> DriverAvailability:
    if location.last_heartbeat is None or location.last_heartbeat < heartbeat_cutoff(now, settings):
        return DriverAvailability.OFFLINE
    if location.last_location_update is None or location.last_location_update < location_cutoff(now, settings):
        return DriverAvailability.LOCATION_STALE
    return DriverAvailability.ONLINE
