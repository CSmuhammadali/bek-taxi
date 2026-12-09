from fastapi import APIRouter

from app.api.deps import ContainerDep, UserServiceDep, rate_limit
from app.core.errors import NotFoundError
from app.core.telegram_auth import TelegramUser
from app.core.tokens import create_access_token
from app.schemas.users import AuthResponse, DevAuthRequest, TelegramAuthRequest

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/telegram", response_model=AuthResponse, dependencies=[rate_limit("auth", "rate_limit_auth_per_minute")])
async def auth_telegram(body: TelegramAuthRequest, users: UserServiceDep, container: ContainerDep) -> AuthResponse:
    user = await users.authenticate(body.init_data)
    return AuthResponse(
        access_token=create_access_token(user.id, container.settings),
        expires_in=container.settings.access_token_ttl_seconds,
        user=await users.to_out(user),
    )


@router.post("/dev", response_model=AuthResponse, include_in_schema=False)
async def auth_dev(body: DevAuthRequest, users: UserServiceDep, container: ContainerDep) -> AuthResponse:
    """Local browser testing without Telegram. Disabled unless DEV_AUTH_ENABLED=true outside production."""
    if not container.settings.dev_auth_allowed:
        raise NotFoundError()
    user = await users.upsert_telegram_user(
        TelegramUser(
            id=body.telegram_id, first_name=body.first_name, last_name=None, username=None,
            language_code="uz", allows_write_to_pm=False,
        )
    )
    return AuthResponse(
        access_token=create_access_token(user.id, container.settings),
        expires_in=container.settings.access_token_ttl_seconds,
        user=await users.to_out(user),
    )
