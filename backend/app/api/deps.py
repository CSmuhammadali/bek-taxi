from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.container import Container
from app.core.errors import AuthError
from app.core.tokens import decode_access_token
from app.models import User
from app.services.drivers import DriverService
from app.services.rides import RideService
from app.services.users import UserService

_bearer = HTTPBearer(auto_error=False)


def get_container(request: Request) -> Container:
    return request.app.state.container


ContainerDep = Annotated[Container, Depends(get_container)]


async def get_session(container: ContainerDep) -> AsyncIterator[AsyncSession]:
    async with container.sessionmaker() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_user_service(container: ContainerDep, session: SessionDep) -> UserService:
    return container.users(session)


def get_ride_service(container: ContainerDep, session: SessionDep) -> RideService:
    return container.rides(session)


def get_driver_service(container: ContainerDep, session: SessionDep) -> DriverService:
    return container.drivers(session)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
RideServiceDep = Annotated[RideService, Depends(get_ride_service)]
DriverServiceDep = Annotated[DriverService, Depends(get_driver_service)]


async def get_current_user(
    container: ContainerDep,
    users: UserServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthError(code="token_missing")
    user_id = decode_access_token(credentials.credentials, container.settings)
    return await users.get(user_id)


CurrentUser = Annotated[User, Depends(get_current_user)]


def rate_limit(bucket: str, setting_name: str) -> Callable:
    """Per-user (or per-IP when anonymous) request limit, configured by a Settings attribute."""

    async def _dependency(request: Request, container: ContainerDep) -> None:
        auth = request.headers.get("authorization", "")
        client = request.client.host if request.client else "unknown"
        key = f"{bucket}:{auth[-24:] or client}"
        container.rate_limiter.hit(key, getattr(container.settings, setting_name))

    return Depends(_dependency)
