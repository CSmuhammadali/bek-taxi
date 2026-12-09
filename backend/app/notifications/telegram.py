import logging
from typing import Protocol

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup

logger = logging.getLogger(__name__)


class TelegramSender(Protocol):
    async def send_message(
        self, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> int | None: ...

    async def edit_message(
        self, chat_id: int, message_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> None: ...


class BotTelegramSender:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def send_message(
        self, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> int | None:
        try:
            message = await self.bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML")
            return message.message_id
        except TelegramForbiddenError:
            logger.info("telegram user has not started the bot or blocked it", extra={"chat_id": chat_id})
        except TelegramAPIError:
            logger.exception("telegram send failed", extra={"chat_id": chat_id})
        return None

    async def edit_message(
        self, chat_id: int, message_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> None:
        try:
            await self.bot.edit_message_text(
                text=text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup, parse_mode="HTML"
            )
        except TelegramAPIError:
            logger.info("telegram edit failed", extra={"chat_id": chat_id, "message_id": message_id})


class LoggingTelegramSender:
    """Used when no bot token is configured (local development)."""

    async def send_message(
        self, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> int | None:
        logger.info("telegram message (not sent: bot disabled)", extra={"chat_id": chat_id, "text": text})
        return None

    async def edit_message(
        self, chat_id: int, message_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> None:
        return None
