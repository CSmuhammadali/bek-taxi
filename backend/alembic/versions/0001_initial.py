"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-08
"""

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

USER_ROLE = postgresql.ENUM("PASSENGER", "DRIVER", name="user_role", create_type=False)
DRIVER_AVAILABILITY = postgresql.ENUM(
    "OFFLINE", "ONLINE", "BUSY", "LOCATION_STALE", name="driver_availability", create_type=False
)
VERIFICATION_STATUS = postgresql.ENUM("PENDING", "APPROVED", "REJECTED", name="verification_status", create_type=False)
RIDE_STATUS = postgresql.ENUM(
    "SEARCHING", "OFFERED", "ACCEPTED", "ARRIVED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "NO_DRIVERS", "EXPIRED",
    name="ride_status", create_type=False,
)
OFFER_STATUS = postgresql.ENUM("PENDING", "ACCEPTED", "REJECTED", "EXPIRED", "CANCELLED", name="offer_status", create_type=False)
ENUMS = (USER_ROLE, DRIVER_AVAILABILITY, VERIFICATION_STATUS, RIDE_STATUS, OFFER_STATUS)


def _point() -> geoalchemy2.Geography:
    return geoalchemy2.Geography(geometry_type="POINT", srid=4326, spatial_index=False)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    bind = op.get_bind()
    for enum in ENUMS:
        enum.create(bind, checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("telegram_username", sa.String(64)),
        sa.Column("language_code", sa.String(16)),
        sa.Column("first_name", sa.String(64)),
        sa.Column("last_name", sa.String(64)),
        sa.Column("phone_number", sa.String(20)),
        sa.Column("phone_verified", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("role", USER_ROLE),
        sa.Column("can_receive_messages", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("telegram_id", name="uq_users_telegram_id"),
    )

    op.create_table(
        "driver_profiles",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("vehicle_registration_number", sa.String(16), nullable=False),
        sa.Column("vehicle_color", sa.String(32), nullable=False),
        sa.Column("vehicle_photo_path", sa.String(255)),
        sa.Column("verification_status", VERIFICATION_STATUS, nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name="pk_driver_profiles"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE", name="fk_driver_profiles_user_id_users"),
        sa.UniqueConstraint("user_id", name="uq_driver_profiles_user_id"),
        sa.UniqueConstraint("vehicle_registration_number", name="uq_driver_profiles_vehicle_registration_number"),
    )

    op.create_table(
        "driver_locations",
        sa.Column("driver_id", sa.BigInteger(), nullable=False),
        sa.Column("location", _point()),
        sa.Column("accuracy_m", sa.Float()),
        sa.Column("last_location_update", sa.DateTime(timezone=True)),
        sa.Column("last_heartbeat", sa.DateTime(timezone=True)),
        sa.Column("availability", DRIVER_AVAILABILITY, nullable=False),
        sa.Column("went_online_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("driver_id", name="pk_driver_locations"),
        sa.ForeignKeyConstraint(
            ["driver_id"], ["driver_profiles.id"], ondelete="CASCADE", name="fk_driver_locations_driver_id_driver_profiles"
        ),
    )
    op.create_index("ix_driver_locations_location", "driver_locations", ["location"], postgresql_using="gist")
    op.create_index("ix_driver_locations_availability", "driver_locations", ["availability"])

    op.create_table(
        "rides",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("passenger_id", sa.BigInteger(), nullable=False),
        sa.Column("driver_id", sa.BigInteger()),
        sa.Column("pickup_location", _point(), nullable=False),
        sa.Column("destination_location", _point()),
        sa.Column("status", RIDE_STATUS, nullable=False),
        sa.Column("cancel_reason", sa.String(255)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("arrived_at", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name="pk_rides"),
        sa.ForeignKeyConstraint(["passenger_id"], ["users.id"], ondelete="RESTRICT", name="fk_rides_passenger_id_users"),
        sa.ForeignKeyConstraint(
            ["driver_id"], ["driver_profiles.id"], ondelete="RESTRICT", name="fk_rides_driver_id_driver_profiles"
        ),
    )
    op.create_index("ix_rides_passenger_id", "rides", ["passenger_id"])
    op.create_index("ix_rides_driver_id", "rides", ["driver_id"])
    op.create_index("ix_rides_status", "rides", ["status"])
    op.create_index(
        "uq_rides_one_active_per_passenger", "rides", ["passenger_id"], unique=True,
        postgresql_where=sa.text("status IN ('SEARCHING','OFFERED','ACCEPTED','ARRIVED','IN_PROGRESS')"),
    )
    op.create_index(
        "uq_rides_one_active_per_driver", "rides", ["driver_id"], unique=True,
        postgresql_where=sa.text("status IN ('ACCEPTED','ARRIVED','IN_PROGRESS')"),
    )

    op.create_table(
        "ride_offers",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ride_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("driver_id", sa.BigInteger(), nullable=False),
        sa.Column("status", OFFER_STATUS, nullable=False),
        sa.Column("distance_m", sa.Float()),
        sa.Column("telegram_message_id", sa.BigInteger()),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_ride_offers"),
        sa.ForeignKeyConstraint(["ride_id"], ["rides.id"], ondelete="CASCADE", name="fk_ride_offers_ride_id_rides"),
        sa.ForeignKeyConstraint(
            ["driver_id"], ["driver_profiles.id"], ondelete="CASCADE", name="fk_ride_offers_driver_id_driver_profiles"
        ),
        sa.UniqueConstraint("ride_id", "driver_id", name="uq_ride_offers_ride_driver"),
    )
    op.create_index(
        "uq_ride_offers_one_pending_per_ride", "ride_offers", ["ride_id"], unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "uq_ride_offers_one_pending_per_driver", "ride_offers", ["driver_id"], unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "ix_ride_offers_pending_expires", "ride_offers", ["expires_at"], postgresql_where=sa.text("status = 'PENDING'")
    )

    op.create_table(
        "ride_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("ride_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.BigInteger()),
        sa.Column("from_status", sa.String(16)),
        sa.Column("to_status", sa.String(16)),
        sa.Column("metadata", postgresql.JSONB(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_ride_events"),
        sa.ForeignKeyConstraint(["ride_id"], ["rides.id"], ondelete="CASCADE", name="fk_ride_events_ride_id_rides"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL", name="fk_ride_events_actor_id_users"),
    )
    op.create_index("ix_ride_events_ride_id", "ride_events", ["ride_id"])


def downgrade() -> None:
    for table in ("ride_events", "ride_offers", "rides", "driver_locations", "driver_profiles", "users"):
        op.drop_table(table)
    bind = op.get_bind()
    for enum in reversed(ENUMS):
        enum.drop(bind, checkfirst=True)
