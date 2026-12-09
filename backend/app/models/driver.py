from datetime import datetime

from geoalchemy2 import Geography, Geometry
from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Identity, Index, String, cast, func
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.core import clock
from app.db.base import Base, TimestampMixin
from app.models.enums import DriverAvailability, VerificationStatus, pg_enum


class DriverProfile(TimestampMixin, Base):
    __tablename__ = "driver_profiles"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    vehicle_registration_number: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    vehicle_color: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_photo_path: Mapped[str | None] = mapped_column(String(255))
    verification_status: Mapped[VerificationStatus] = mapped_column(
        pg_enum(VerificationStatus, "verification_status"), nullable=False, default=VerificationStatus.PENDING
    )

    @property
    def is_complete(self) -> bool:
        return bool(self.vehicle_registration_number and self.vehicle_color and self.vehicle_photo_path)


class DriverLocation(Base):
    """Latest known state of a driver. No GPS history is kept."""

    __tablename__ = "driver_locations"
    __table_args__ = (
        Index("ix_driver_locations_location", "location", postgresql_using="gist"),
        Index("ix_driver_locations_availability", "availability"),
    )

    driver_id: Mapped[int] = mapped_column(ForeignKey("driver_profiles.id", ondelete="CASCADE"), primary_key=True)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), deferred=True)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    last_location_update: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    availability: Mapped[DriverAvailability] = mapped_column(
        pg_enum(DriverAvailability, "driver_availability"), nullable=False, default=DriverAvailability.OFFLINE
    )
    went_online_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=clock.now_utc, nullable=False
    )

    lat: Mapped[float | None] = column_property(func.ST_Y(cast(location, Geometry)), expire_on_flush=False)
    lon: Mapped[float | None] = column_property(func.ST_X(cast(location, Geometry)), expire_on_flush=False)
