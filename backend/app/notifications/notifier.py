from typing import Any

from aiogram.types import InlineKeyboardMarkup

from app.core.config import Settings
from app.notifications.telegram import TelegramSender
from app.realtime.hub import ConnectionHub


class Notifier:
    """Single exit point for user-facing events: WebSocket pushes and Telegram messages.

    Always call after the database transaction committed, never inside it.
    """

    def __init__(self, hub: ConnectionHub, telegram: TelegramSender, settings: Settings) -> None:
        self.hub = hub
        self.telegram = telegram
        self.settings = settings

    async def push(self, user_id: int, event_type: str, data: Any = None) -> None:
        await self.hub.send(user_id, event_type, data)

    async def message(self, telegram_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> int | None:
        return await self.telegram.send_message(telegram_id, text, reply_markup)

    async def edit(
        self, telegram_id: int, message_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> None:
        await self.telegram.edit_message(telegram_id, message_id, text, reply_markup)
