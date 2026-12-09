from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.core.errors import AuthError, ConflictError, ValidationFailedError
from app.core.telegram_auth import TelegramUser, validate_init_data
from app.models import (
    PASSENGER_ACTIVE_RIDE_STATUSES,
    DriverAvailability,
    DriverLocation,
    DriverProfile,
    Ride,
    User,
    UserRole,
    VerificationStatus,
)
from app.schemas.users import DriverProfileOut, ProfileUpdate, UserOut, normalize_phone


def driver_missing_fields(user: User, profile: DriverProfile | None, require_approval: bool) -> list[str]:
    missing = basic_missing_fields(user)
    if profile is None:
        return missing + ["vehicle_registration_number", "vehicle_color", "vehicle_photo"]
    if not profile.vehicle_photo_path:
        missing.append("vehicle_photo")
    if require_approval and profile.verification_status != VerificationStatus.APPROVED:
        missing.append("verification")
    return missing


def basic_missing_fields(user: User) -> list[str]:
    return [name for name in ("first_name", "last_name", "phone_number") if not getattr(user, name)]


class UserService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def get(self, user_id: int) -> User:
        user = await self.session.get(User, user_id)
        if user is None:
            raise AuthError(code="user_not_found")
        return user

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        return await self.session.scalar(select(User).where(User.telegram_id == telegram_id))

    async def authenticate(self, init_data: str) -> User:
        data = validate_init_data(
            init_data,
            self.settings.bot_token.get_secret_value(),
            self.settings.init_data_max_age_seconds,
            clock.now_utc(),
        )
        return await self.upsert_telegram_user(data.user)

    async def upsert_telegram_user(self, tg_user: TelegramUser, *, started_bot: bool = False) -> User:
        for _ in range(2):
            user = await self.get_by_telegram_id(tg_user.id)
            if user is None:
                user = User(
                    telegram_id=tg_user.id,
                    first_name=(tg_user.first_name or None) and tg_user.first_name[:64],
                    last_name=tg_user.last_name[:64] if tg_user.last_name else None,
                )
                self.session.add(user)
            user.telegram_username = tg_user.username
            user.language_code = tg_user.language_code
            if tg_user.allows_write_to_pm or started_bot:
                user.can_receive_messages = True
            try:
                await self.session.commit()
                return user
            except IntegrityError:
                await self.session.rollback()
        raise ConflictError(code="user_upsert_conflict")

    async def update_profile(self, user: User, data: ProfileUpdate) -> User:
        if data.role != user.role and user.role is not None:
            await self._ensure_role_switch_allowed(user, data.role)
        phone = data.phone_number
        if phone and phone != user.phone_number:
            user.phone_number = phone
            user.phone_verified = False
        if not user.phone_number:
            raise ValidationFailedError("Telefon raqamingizni kiriting yoki ulashing.", code="phone_required")
        user.first_name = data.first_name
        user.last_name = data.last_name
        user.role = data.role
        await self.session.commit()
        return user

    async def _ensure_role_switch_allowed(self, user: User, new_role: UserRole) -> None:
        has_active_ride = await self.session.scalar(
            select(
                exists().where(Ride.passenger_id == user.id, Ride.status.in_(PASSENGER_ACTIVE_RIDE_STATUSES))
            )
        )
        if has_active_ride:
            raise ConflictError("Faol buyurtmangiz bor. Avval uni yakunlang.", code="active_ride_exists")
        if user.role == UserRole.DRIVER and new_role == UserRole.PASSENGER:
            availability = await self.session.scalar(
                select(DriverLocation.availability)
                .join(DriverProfile, DriverProfile.id == DriverLocation.driver_id)
                .where(DriverProfile.user_id == user.id)
            )
            if availability not in (None, DriverAvailability.OFFLINE):
                raise ConflictError("Avval ishni tugating (liniyadan chiqing).", code="driver_not_offline")

    async def save_verified_phone(self, telegram_id: int, raw_phone: str) -> User | None:
        user = await self.get_by_telegram_id(telegram_id)
        if user is None:
            return None
        user.phone_number = normalize_phone(raw_phone)
        user.phone_verified = True
        user.can_receive_messages = True
        await self.session.commit()
        return user

    async def to_out(self, user: User) -> UserOut:
        profile = await self.session.scalar(select(DriverProfile).where(DriverProfile.user_id == user.id))
        if user.role == UserRole.DRIVER:
            missing = driver_missing_fields(user, profile, self.settings.driver_require_approval)
        else:
            missing = basic_missing_fields(user)
        if user.role is None:
            missing.insert(0, "role")
        return UserOut(
            id=user.id,
            telegram_id=user.telegram_id,
            first_name=user.first_name,
            last_name=user.last_name,
            phone_number=user.phone_number,
            phone_verified=user.phone_verified,
            role=user.role,
            can_receive_messages=user.can_receive_messages,
            registration_complete=not missing,
            missing=missing,
            driver_profile=DriverProfileOut(
                id=profile.id,
                vehicle_registration_number=profile.vehicle_registration_number,
                vehicle_color=profile.vehicle_color,
                has_photo=bool(profile.vehicle_photo_path),
                verification_status=profile.verification_status.value,
            )
            if profile
            else None,
        )
