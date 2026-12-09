from typing import Annotated

from fastapi import APIRouter, File, Query, UploadFile

from app.api.deps import ContainerDep, CurrentUser, DriverServiceDep, UserServiceDep, rate_limit
from app.core.errors import ForbiddenError, ValidationFailedError
from app.models import UserRole
from app.schemas.common import LocationUpdate
from app.schemas.drivers import DriverProfileUpdate, DriverStatusOut, NearbyDriversOut
from app.schemas.users import UserOut

router = APIRouter(prefix="/drivers", tags=["drivers"])


@router.post("/profile", response_model=UserOut)
async def save_profile(
    body: DriverProfileUpdate, user: CurrentUser, drivers: DriverServiceDep, users: UserServiceDep
) -> UserOut:
    await drivers.save_profile(user, body)
    return await users.to_out(user)


@router.post("/profile/photo", response_model=UserOut)
async def upload_photo(
    user: CurrentUser,
    drivers: DriverServiceDep,
    users: UserServiceDep,
    container: ContainerDep,
    photo: Annotated[UploadFile, File()],
) -> UserOut:
    data = await photo.read(container.settings.max_photo_bytes + 1)
    if len(data) > container.settings.max_photo_bytes:
        raise ValidationFailedError("Rasm hajmi juda katta.", code="photo_too_large")
    await drivers.save_photo(user, data)
    return await users.to_out(user)


@router.get("/me", response_model=DriverStatusOut)
async def my_status(user: CurrentUser, drivers: DriverServiceDep) -> DriverStatusOut:
    return await drivers.status(user)


@router.get(
    "/nearby", response_model=NearbyDriversOut, dependencies=[rate_limit("nearby", "rate_limit_nearby_per_minute")]
)
async def nearby(
    user: CurrentUser,
    drivers: DriverServiceDep,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> NearbyDriversOut:
    if user.role != UserRole.PASSENGER:
        raise ForbiddenError("Yaqin haydovchilar faqat yo'lovchilarga ko'rsatiladi.", code="not_a_passenger")
    return await drivers.nearby(lat, lon, exclude_user_id=user.id)


@router.post("/online", response_model=DriverStatusOut)
async def go_online(body: LocationUpdate, user: CurrentUser, drivers: DriverServiceDep) -> DriverStatusOut:
    return await drivers.go_online(user, body)


@router.post("/offline", response_model=DriverStatusOut)
async def go_offline(user: CurrentUser, drivers: DriverServiceDep) -> DriverStatusOut:
    return await drivers.go_offline(user)


@router.post("/location")
async def update_location(body: LocationUpdate, user: CurrentUser, drivers: DriverServiceDep) -> dict:
    return {"availability": await drivers.update_location(user, body)}


@router.post("/heartbeat")
async def heartbeat(user: CurrentUser, drivers: DriverServiceDep) -> dict:
    return {"availability": await drivers.heartbeat(user)}
