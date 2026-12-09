"""Read-only usage statistics for the bot owner (admin commands)."""

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.models.driver import DriverLocation, DriverProfile
from app.models.enums import DRIVER_ACTIVE_RIDE_STATUSES, DriverAvailability, RideStatus, UserRole
from app.models.ride import Ride
from app.models.user import User

ONLINE_STATES = (DriverAvailability.ONLINE, DriverAvailability.BUSY, DriverAvailability.LOCATION_STALE)
SEARCHING_STATES = (RideStatus.SEARCHING, RideStatus.OFFERED)


@dataclass(frozen=True)
class UsageStats:
    users_total: int
    users_today: int
    users_7d: int
    users_with_phone: int
    passengers: int
    drivers_registered: int
    drivers_online: int
    drivers_busy: int
    rides_today: int
    rides_completed_today: int
    rides_cancelled_today: int
    rides_no_driver_today: int
    rides_searching_now: int
    rides_active_now: int
    rides_completed_total: int


@dataclass(frozen=True)
class UserRow:
    telegram_id: int
    username: str | None
    full_name: str
    phone: str | None
    role: str
    is_driver: bool
    created_at: datetime


class AdminStatsService:
    def __init__(self, session: AsyncSession, timezone: str) -> None:
        self.session = session
        self.tz = ZoneInfo(timezone)

    def local(self, moment: datetime) -> datetime:
        return moment.astimezone(self.tz)

    def _today_start(self) -> datetime:
        now = clock.now_utc().astimezone(self.tz)
        return now.replace(hour=0, minute=0, second=0, microsecond=0)

    async def _count(self, stmt) -> int:
        return int((await self.session.execute(stmt)).scalar_one())

    async def stats(self) -> UsageStats:
        today = self._today_start()
        week = clock.now_utc() - timedelta(days=7)
        users = select(func.count()).select_from(User)
        rides = select(func.count()).select_from(Ride)
        drivers = select(func.count()).select_from(DriverLocation)

        def rides_today(*statuses: RideStatus):
            stmt = rides.where(Ride.created_at >= today)
            return stmt.where(Ride.status.in_(statuses)) if statuses else stmt

        return UsageStats(
            users_total=await self._count(users),
            users_today=await self._count(users.where(User.created_at >= today)),
            users_7d=await self._count(users.where(User.created_at >= week)),
            users_with_phone=await self._count(users.where(User.phone_number.is_not(None))),
            passengers=await self._count(users.where(User.role == UserRole.PASSENGER)),
            drivers_registered=await self._count(select(func.count()).select_from(DriverProfile)),
            drivers_online=await self._count(drivers.where(DriverLocation.availability.in_(ONLINE_STATES))),
            drivers_busy=await self._count(drivers.where(DriverLocation.availability == DriverAvailability.BUSY)),
            rides_today=await self._count(rides_today()),
            rides_completed_today=await self._count(rides_today(RideStatus.COMPLETED)),
            rides_cancelled_today=await self._count(rides_today(RideStatus.CANCELLED)),
            rides_no_driver_today=await self._count(rides_today(RideStatus.NO_DRIVERS, RideStatus.EXPIRED)),
            rides_searching_now=await self._count(rides.where(Ride.status.in_(SEARCHING_STATES))),
            rides_active_now=await self._count(rides.where(Ride.status.in_(DRIVER_ACTIVE_RIDE_STATUSES))),
            rides_completed_total=await self._count(rides.where(Ride.status == RideStatus.COMPLETED)),
        )

    async def users(self, limit: int | None = None) -> list[UserRow]:
        stmt = (
            select(User, DriverProfile.id)
            .outerjoin(DriverProfile, DriverProfile.user_id == User.id)
            .order_by(User.created_at.desc(), User.id.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await self.session.execute(stmt)).all()
        return [
            UserRow(
                telegram_id=user.telegram_id,
                username=user.telegram_username,
                full_name=user.full_name or "—",
                phone=user.phone_number,
                role=user.role.value if user.role else "—",
                is_driver=driver_id is not None,
                created_at=self.local(user.created_at),
            )
            for user, driver_id in rows
        ]

    async def users_csv(self) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["telegram_id", "username", "ism", "telefon", "rol", "haydovchi_profili", "royxatdan_otgan"])
        for row in await self.users():
            writer.writerow([
                row.telegram_id, row.username or "", row.full_name, row.phone or "", row.role,
                "ha" if row.is_driver else "yo'q", row.created_at.strftime("%Y-%m-%d %H:%M"),
            ])
        # UTF-8 BOM so Excel opens Uzbek text correctly.
        return ("﻿" + buffer.getvalue()).encode("utf-8")
