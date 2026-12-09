"""Small admin commands.

    python -m app.cli approve-driver <telegram_id>
    python -m app.cli reject-driver <telegram_id>
"""

import asyncio
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import create_engine, create_sessionmaker
from app.models import DriverProfile, User, VerificationStatus

_COMMANDS = {"approve-driver": VerificationStatus.APPROVED, "reject-driver": VerificationStatus.REJECTED}


async def _set_verification(telegram_id: int, status: VerificationStatus) -> str:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            profile = await session.scalar(
                select(DriverProfile).join(User, User.id == DriverProfile.user_id).where(User.telegram_id == telegram_id)
            )
            if profile is None:
                return "Driver profile not found."
            profile.verification_status = status
            await session.commit()
            return f"Driver {telegram_id}: {status.value}"
    finally:
        await engine.dispose()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in _COMMANDS or not argv[1].isdigit():
        print(__doc__)
        return 2
    print(asyncio.run(_set_verification(int(argv[1]), _COMMANDS[argv[0]])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
