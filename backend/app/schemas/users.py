import re

from pydantic import Field, field_validator

from app.models import UserRole
from app.schemas.common import Schema

_PHONE_RE = re.compile(r"^\+\d{9,15}$")
_NAME_RE = re.compile(r"^[^\d<>{}\[\]\\/@#$%^&*=+|~`]{1,64}$")


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if not digits.startswith("+"):
        digits = "+" + digits
    if not _PHONE_RE.fullmatch(digits):
        raise ValueError("Telefon raqam noto'g'ri. Masalan: +998901234567")
    return digits


def clean_name(value: str) -> str:
    value = " ".join(value.split())
    if not value or not _NAME_RE.fullmatch(value):
        raise ValueError("Ism yoki familiya noto'g'ri kiritilgan.")
    return value


class TelegramAuthRequest(Schema):
    init_data: str = Field(min_length=1, max_length=4096)


class DevAuthRequest(Schema):
    telegram_id: int = Field(gt=0)
    first_name: str = Field(default="Dev", max_length=64)


class ProfileUpdate(Schema):
    role: UserRole
    first_name: str = Field(max_length=64)
    last_name: str = Field(max_length=64)
    phone_number: str | None = Field(default=None, max_length=32)

    _names = field_validator("first_name", "last_name")(clean_name)

    @field_validator("phone_number")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        return normalize_phone(value) if value else None


class DriverProfileOut(Schema):
    id: int
    vehicle_registration_number: str
    vehicle_color: str
    has_photo: bool
    verification_status: str


class UserOut(Schema):
    id: int
    telegram_id: int
    first_name: str | None
    last_name: str | None
    phone_number: str | None
    phone_verified: bool
    role: UserRole | None
    can_receive_messages: bool
    registration_complete: bool
    driver_profile: DriverProfileOut | None = None
    missing: list[str] = []


class AuthResponse(Schema):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
