from fastapi import APIRouter
from fastapi.responses import FileResponse
from sqlalchemy import exists, select

from app.api.deps import ContainerDep, CurrentUser, SessionDep
from app.core.errors import NotFoundError
from app.models import DRIVER_ACTIVE_RIDE_STATUSES, DriverProfile, Ride
from app.services.media import media_type_for

router = APIRouter(tags=["misc"])


@router.get("/config")
async def client_config(container: ContainerDep) -> dict:
    s = container.settings
    return {
        "map": {
            "tile_url": s.map_tile_url,
            "attribution": s.map_tile_attribution,
            "max_zoom": s.map_max_zoom,
            "default_center": {"lat": s.map_default_lat, "lon": s.map_default_lon},
        },
        "driver_gps_interval_seconds": s.driver_gps_interval_seconds,
        "heartbeat_interval_seconds": s.heartbeat_interval_seconds,
        "driver_offline_timeout_seconds": s.driver_offline_timeout_seconds,
        "location_stale_after_seconds": s.location_stale_after_seconds,
        "nearby_radius_meters": s.nearby_radius_meters,
        "nearby_refresh_seconds": s.nearby_refresh_seconds,
        "offer_timeout_seconds": s.offer_timeout_seconds,
        "display_timezone": s.display_timezone,
        "dev_auth_enabled": s.dev_auth_allowed,
    }


@router.get("/media/vehicles/{driver_id}")
async def vehicle_photo(driver_id: int, user: CurrentUser, session: SessionDep, container: ContainerDep) -> FileResponse:
    """Vehicle photos are visible to their owner and to the passenger of that driver's active ride only."""
    profile = await session.get(DriverProfile, driver_id)
    if profile is None or not profile.vehicle_photo_path:
        raise NotFoundError()
    allowed = profile.user_id == user.id or await session.scalar(
        select(
            exists().where(
                Ride.driver_id == driver_id,
                Ride.passenger_id == user.id,
                Ride.status.in_(DRIVER_ACTIVE_RIDE_STATUSES),
            )
        )
    )
    path = container.media.resolve(profile.vehicle_photo_path) if allowed else None
    if path is None:
        raise NotFoundError()
    return FileResponse(path, media_type=media_type_for(str(path)), headers={"Cache-Control": "private, max-age=300"})


@router.get("/healthz", include_in_schema=False)
async def healthz(session: SessionDep) -> dict:
    await session.scalar(select(1))
    return {"status": "ok"}
