from enum import StrEnum

from sqlalchemy.dialects.postgresql import ENUM


class UserRole(StrEnum):
    PASSENGER = "PASSENGER"
    DRIVER = "DRIVER"


class DriverAvailability(StrEnum):
    OFFLINE = "OFFLINE"
    ONLINE = "ONLINE"
    BUSY = "BUSY"
    LOCATION_STALE = "LOCATION_STALE"


class VerificationStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RideStatus(StrEnum):
    SEARCHING = "SEARCHING"
    OFFERED = "OFFERED"
    ACCEPTED = "ACCEPTED"
    ARRIVED = "ARRIVED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    NO_DRIVERS = "NO_DRIVERS"
    EXPIRED = "EXPIRED"


class OfferStatus(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


PASSENGER_ACTIVE_RIDE_STATUSES = (
    RideStatus.SEARCHING,
    RideStatus.OFFERED,
    RideStatus.ACCEPTED,
    RideStatus.ARRIVED,
    RideStatus.IN_PROGRESS,
)
DRIVER_ACTIVE_RIDE_STATUSES = (RideStatus.ACCEPTED, RideStatus.ARRIVED, RideStatus.IN_PROGRESS)


def pg_enum(enum_cls: type[StrEnum], name: str) -> ENUM:
    return ENUM(enum_cls, name=name, values_callable=lambda e: [m.value for m in e], create_type=False)
