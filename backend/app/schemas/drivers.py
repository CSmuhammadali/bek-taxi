import re
from datetime import datetime

from pydantic import Field, field_validator

from app.models import DriverAvailability
from app.schemas.common import Schema
from app.schemas.rides import OfferOut

_PLATE_RE = re.compile(r"^[A-Z0-9]{5,10}$")


def normalize_plate(raw: str) -> str:
    plate = re.sub(r"[\s\-]", "", raw).upper()
    if not _PLATE_RE.fullmatch(plate):
        raise ValueError("Davlat raqami noto'g'ri. Masalan: 01A123BC")
    return plate


class DriverProfileUpdate(Schema):
    vehicle_registration_number: str = Field(max_length=20)
    vehicle_color: str = Field(min_length=2, max_length=32)

    _plate = field_validator("vehicle_registration_number")(normalize_plate)

    @field_validator("vehicle_color")
    @classmethod
    def _color(cls, value: str) -> str:
        value = " ".join(value.split())
        if not re.fullmatch(r"[^<>{}\[\]\\/@#$%^&*=+|~`\d]{2,32}", value):
            raise ValueError("Mashina rangi noto'g'ri kiritilgan.")
        return value


class DriverStatusOut(Schema):
    availability: DriverAvailability
    last_heartbeat: datetime | None
    last_location_update: datetime | None
    can_go_online: bool
    missing: list[str]
    pending_offer: OfferOut | None = None
    active_ride_id: str | None = None


class NearbyDriverOut(Schema):
    id: str
    lat: float
    lon: float
    updated_at: datetime


class NearbyDriversOut(Schema):
    radius_m: int
    drivers: list[NearbyDriverOut]
