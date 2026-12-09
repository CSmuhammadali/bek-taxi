from fastapi import APIRouter

from app.api.deps import CurrentUser, UserServiceDep
from app.schemas.users import ProfileUpdate, UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser, users: UserServiceDep) -> UserOut:
    return await users.to_out(user)


@router.post("/profile", response_model=UserOut)
async def update_profile(body: ProfileUpdate, user: CurrentUser, users: UserServiceDep) -> UserOut:
    await users.update_profile(user, body)
    return await users.to_out(user)
