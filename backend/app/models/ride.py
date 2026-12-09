import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geography, Geometry
from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Identity, Index, String, Text, UniqueConstraint, cast, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.enums import OfferStatus, RideStatus, pg_enum

_POINT = Geography(geometry_type="POINT", srid=4326, spatial_index=False)


class Ride(TimestampMixin, Base):
    __tablename__ = "rides"
    __table_args__ = (
        Index(
            "uq_rides_one_active_per_passenger",
            "passenger_id",
            unique=True,
            postgresql_where=text("status IN ('SEARCHING','OFFERED','ACCEPTED','ARRIVED','IN_PROGRESS')"),
        ),
        Index(
            "uq_rides_one_active_per_driver",
            "driver_id",
            unique=True,
            postgresql_where=text("status IN ('ACCEPTED','ARRIVED','IN_PROGRESS')"),
        ),
        Index("ix_rides_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    passenger_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("driver_profiles.id", ondelete="RESTRICT"), index=True)
    pickup_location = mapped_column(_POINT, nullable=False, deferred=True)
    destination_location = mapped_column(_POINT, nullable=True, deferred=True)
    status: Mapped[RideStatus] = mapped_column(pg_enum(RideStatus, "ride_status"), nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(String(255))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    pickup_lat: Mapped[float] = column_property(func.ST_Y(cast(pickup_location, Geometry)), expire_on_flush=False)
    pickup_lon: Mapped[float] = column_property(func.ST_X(cast(pickup_location, Geometry)), expire_on_flush=False)
    destination_lat: Mapped[float | None] = column_property(func.ST_Y(cast(destination_location, Geometry)), expire_on_flush=False)
    destination_lon: Mapped[float | None] = column_property(func.ST_X(cast(destination_location, Geometry)), expire_on_flush=False)


class RideOffer(Base):
    __tablename__ = "ride_offers"
    __table_args__ = (
        UniqueConstraint("ride_id", "driver_id", name="uq_ride_offers_ride_driver"),
        Index("uq_ride_offers_one_pending_per_ride", "ride_id", unique=True, postgresql_where=text("status = 'PENDING'")),
        Index("uq_ride_offers_one_pending_per_driver", "driver_id", unique=True, postgresql_where=text("status = 'PENDING'")),
        Index("ix_ride_offers_pending_expires", "expires_at", postgresql_where=text("status = 'PENDING'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ride_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rides.id", ondelete="CASCADE"), nullable=False)
    driver_id: Mapped[int] = mapped_column(ForeignKey("driver_profiles.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[OfferStatus] = mapped_column(pg_enum(OfferStatus, "offer_status"), nullable=False)
    distance_m: Mapped[float | None] = mapped_column(Float)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RideEvent(Base):
    __tablename__ = "ride_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ride_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rides.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    event_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
