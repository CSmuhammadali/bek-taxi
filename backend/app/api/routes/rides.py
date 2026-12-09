import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentUser, RideServiceDep, rate_limit
from app.schemas.rides import ActiveRideOut, RideCancel, RideCreate, RideOut

router = APIRouter(prefix="/rides", tags=["rides"])


@router.post(
    "",
    response_model=RideOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[rate_limit("ride_create", "rate_limit_ride_create_per_minute")],
)
async def create_ride(body: RideCreate, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.create_ride(user, body.pickup, body.destination)


@router.get("/active", response_model=ActiveRideOut)
async def active_ride(user: CurrentUser, rides: RideServiceDep) -> ActiveRideOut:
    return ActiveRideOut(ride=await rides.get_active_view(user))


@router.get("/{ride_id}", response_model=RideOut)
async def get_ride(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.get_view(user, ride_id)


@router.post("/{ride_id}/accept", response_model=RideOut)
async def accept(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.accept_offer(user, ride_id=ride_id)


@router.post("/{ride_id}/reject", status_code=status.HTTP_204_NO_CONTENT)
async def reject(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> None:
    await rides.reject_offer(user, ride_id=ride_id)


@router.post("/{ride_id}/arrived", response_model=RideOut)
async def arrived(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.mark_arrived(user, ride_id)


@router.post("/{ride_id}/start", response_model=RideOut)
async def start(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.start_ride(user, ride_id)


@router.post("/{ride_id}/complete", response_model=RideOut)
async def complete(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep) -> RideOut:
    return await rides.complete_ride(user, ride_id)


@router.post("/{ride_id}/cancel", response_model=RideOut)
async def cancel(ride_id: uuid.UUID, user: CurrentUser, rides: RideServiceDep, body: RideCancel | None = None) -> RideOut:
    return await rides.cancel_ride(user, ride_id, body.reason if body else None)
