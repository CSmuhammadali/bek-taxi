import uuid
from datetime import datetime

from pydantic import Field

from app.models import RideStatus
from app.schemas.common import GeoPoint, Schema


class RideCreate(Schema):
    pickup: GeoPoint
    destination: GeoPoint | None = None


class RideCancel(Schema):
    reason: str | None = Field(default=None, max_length=255)


class PartyDriverOut(Schema):
    first_name: str | None
    last_name: str | None
    phone_number: str | None
    vehicle_registration_number: str
    vehicle_color: str
    photo_url: str | None
    location: GeoPoint | None
    location_updated_at: datetime | None
    location_fresh: bool


class PartyPassengerOut(Schema):
    first_name: str | None
    last_name: str | None = None
    phone_number: str | None = None


class RideOut(Schema):
    id: uuid.UUID
    status: RideStatus
    viewer_role: str
    pickup: GeoPoint
    destination: GeoPoint | None
    created_at: datetime
    accepted_at: datetime | None
    arrived_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    cancel_reason: str | None
    distance_to_pickup_m: float | None = Field(
        default=None, description="Straight-line (geodesic) distance, not road distance."
    )
    driver: PartyDriverOut | None = None
    passenger: PartyPassengerOut | None = None


class ActiveRideOut(Schema):
    ride: RideOut | None


class OfferOut(Schema):
    id: uuid.UUID
    ride_id: uuid.UUID
    pickup: GeoPoint
    destination: GeoPoint | None
    distance_m: float | None
    expires_at: datetime
    passenger_first_name: str | None
