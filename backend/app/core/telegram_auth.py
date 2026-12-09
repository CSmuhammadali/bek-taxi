"""Telegram Mini App initData validation.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl

from app.core.errors import AuthError

_FUTURE_SKEW_SECONDS = 60


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str
    last_name: str | None
    username: str | None
    language_code: str | None
    allows_write_to_pm: bool


@dataclass(frozen=True)
class InitData:
    user: TelegramUser
    auth_date: datetime
    start_param: str | None


def compute_init_data_hash(fields: dict[str, str], bot_token: str) -> str:
    data_check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()


def validate_init_data(init_data: str, bot_token: str, max_age_seconds: int, now: datetime) -> InitData:
    if not init_data or not bot_token:
        raise AuthError(code="init_data_missing")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise AuthError(code="init_data_malformed") from exc

    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise AuthError(code="init_data_malformed")
    received_hash = fields.pop("hash", None)
    if not received_hash:
        raise AuthError(code="init_data_malformed")

    expected_hash = compute_init_data_hash(fields, bot_token)
    if not hmac.compare_digest(expected_hash, received_hash.lower()):
        raise AuthError("Telegram ma'lumotlari tasdiqlanmadi.", code="init_data_invalid")

    try:
        auth_date = datetime.fromtimestamp(int(fields["auth_date"]), timezone.utc)
    except (KeyError, ValueError) as exc:
        raise AuthError(code="init_data_malformed") from exc
    age = (now - auth_date).total_seconds()
    if age > max_age_seconds or age < -_FUTURE_SKEW_SECONDS:
        raise AuthError("Sessiya eskirgan. Ilovani qayta oching.", code="init_data_expired")

    try:
        raw_user = json.loads(fields["user"])
        user = TelegramUser(
            id=int(raw_user["id"]),
            first_name=str(raw_user.get("first_name") or ""),
            last_name=raw_user.get("last_name"),
            username=raw_user.get("username"),
            language_code=raw_user.get("language_code"),
            allows_write_to_pm=bool(raw_user.get("allows_write_to_pm", False)),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise AuthError(code="init_data_malformed") from exc

    return InitData(user=user, auth_date=auth_date, start_param=fields.get("start_param"))
