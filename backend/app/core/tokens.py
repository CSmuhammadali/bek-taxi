from datetime import timedelta

import jwt

from app.core import clock
from app.core.config import Settings
from app.core.errors import AuthError

_ALGORITHM = "HS256"
_AUDIENCE = "taxi-miniapp"


def create_access_token(user_id: int, settings: Settings) -> str:
    now = clock.now_utc()
    payload = {
        "sub": str(user_id),
        "aud": _AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=settings.access_token_ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> int:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            audience=_AUDIENCE,
            options={"require": ["exp", "sub", "aud"]},
        )
        return int(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthError("Sessiya muddati tugagan. Ilovani qayta oching.", code="invalid_token") from exc
