import asyncio
import logging

from aiogram import Dispatcher
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo

from app.bot.handlers import build_router
from app.container import Container

logger = logging.getLogger(__name__)

WEBHOOK_PATH = "/telegram/webhook"


def build_dispatcher(container: Container) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher["container"] = container
    dispatcher.include_router(build_router())
    return dispatcher


async def configure_bot(container: Container) -> None:
    bot = container.bot
    if bot is None:
        return
    await bot.set_my_commands(
        [BotCommand(command="start", description="Boshlash"), BotCommand(command="help", description="Yordam")]
    )
    if container.settings.webapp_url.startswith("https://"):
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="🚕 Taksi", web_app=WebAppInfo(url=container.settings.webapp_url))
        )


class BotRuntime:
    def __init__(self, container: Container) -> None:
        self.container = container
        self.dispatcher = build_dispatcher(container)
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        bot = self.container.bot
        settings = self.container.settings
        if bot is None or settings.bot_mode == "disabled":
            logger.info("telegram bot disabled")
            return
        try:
            await configure_bot(self.container)
        except Exception:
            logger.exception("bot configuration failed")
        if settings.bot_mode == "webhook":
            await bot.set_webhook(
                url=settings.webhook_base_url.rstrip("/") + WEBHOOK_PATH,
                secret_token=settings.webhook_secret.get_secret_value(),
                allowed_updates=self.dispatcher.resolve_used_update_types(),
                drop_pending_updates=False,
            )
            logger.info("telegram webhook set")
        else:
            await bot.delete_webhook(drop_pending_updates=False)
            self._task = asyncio.create_task(
                self.dispatcher.start_polling(bot, handle_signals=False, close_bot_session=False)
            )
            logger.info("telegram polling started")

    async def stop(self) -> None:
        if self._task is not None:
            try:
                await self.dispatcher.stop_polling()
            except RuntimeError:
                pass
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        if self.container.bot is not None:
            await self.container.bot.session.close()
