from dataclasses import dataclass, field

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.rate_limit import RateLimiter
from app.db.session import create_engine, create_sessionmaker
from app.notifications.notifier import Notifier
from app.notifications.telegram import BotTelegramSender, LoggingTelegramSender, TelegramSender
from app.realtime.hub import ConnectionHub
from app.services.drivers import DriverService
from app.services.media import MediaStorage
from app.services.rides import RideService
from app.services.users import UserService


@dataclass
class Container:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    hub: ConnectionHub
    telegram: TelegramSender
    notifier: Notifier
    media: MediaStorage
    bot: Bot | None = None
    rate_limiter: RateLimiter = field(default_factory=RateLimiter)

    def users(self, session: AsyncSession) -> UserService:
        return UserService(session, self.settings)

    def rides(self, session: AsyncSession) -> RideService:
        return RideService(session, self.settings, self.notifier)

    def drivers(self, session: AsyncSession) -> DriverService:
        return DriverService(session, self.settings, self.notifier, self.rides(session), self.media)


def build_container(settings: Settings, telegram: TelegramSender | None = None) -> Container:
    engine = create_engine(settings)
    bot = None
    token = settings.bot_token.get_secret_value()
    if telegram is None:
        if token and settings.bot_mode != "disabled":
            bot = Bot(token)
            telegram = BotTelegramSender(bot)
        else:
            telegram = LoggingTelegramSender()
    hub = ConnectionHub()
    return Container(
        settings=settings,
        engine=engine,
        sessionmaker=create_sessionmaker(engine),
        hub=hub,
        telegram=telegram,
        notifier=Notifier(hub, telegram, settings),
        media=MediaStorage(settings.media_dir, settings.max_photo_bytes),
        bot=bot,
    )
