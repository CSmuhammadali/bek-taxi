import logging
import uuid

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app.container import Container
from app.core.errors import AppError
from app.core import clock
from app.core.telegram_auth import TelegramUser
from app.services.admin import AdminStatsService
from app.notifications.messages import OFFER_CALLBACK_PREFIX, open_app_button

logger = logging.getLogger(__name__)

WELCOME_TEXT = (
    "Assalomu alaykum! 🚕\n\n"
    "Bu bot orqali yaqin atrofdagi taksini chaqirishingiz yoki haydovchi sifatida buyurtma olishingiz mumkin.\n\n"
    "1️⃣ Pastdagi tugma orqali telefon raqamingizni yuboring.\n"
    "2️⃣ «Ilovani ochish» tugmasini bosing."
)
HELP_TEXT = (
    "ℹ️ <b>Yordam</b>\n\n"
    "• Taksi chaqirish: ilovani oching → «Taksi chaqirish».\n"
    "• Haydovchilar: ilovada «Ishni boshlash» ni bosing va Telegram oynasini ochiq qoldiring.\n"
    "• Narx haydovchi bilan kelishiladi.\n\n"
    "Ilovani ochish uchun pastdagi menyu tugmasidan foydalaning."
)


def _contact_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Telefon raqamni yuborish", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def _app_keyboard(container: Container) -> InlineKeyboardMarkup | None:
    button = open_app_button(container.settings.webapp_url)
    return InlineKeyboardMarkup(inline_keyboard=[[button]]) if button else None


def _telegram_user(message: Message) -> TelegramUser:
    sender = message.from_user
    return TelegramUser(
        id=sender.id,
        first_name=sender.first_name,
        last_name=sender.last_name,
        username=sender.username,
        language_code=sender.language_code,
        allows_write_to_pm=True,
    )


async def on_start(message: Message, container: Container) -> None:
    async with container.sessionmaker() as session:
        user = await container.users(session).upsert_telegram_user(_telegram_user(message), started_bot=True)
        has_phone = bool(user.phone_number)
    if not has_phone:
        await message.answer(WELCOME_TEXT, reply_markup=_contact_keyboard())
    keyboard = _app_keyboard(container)
    text = "Ilovani ochish uchun tugmani bosing 👇" if keyboard else "Ilova manzili hali sozlanmagan (WEBAPP_URL)."
    await message.answer(text, reply_markup=keyboard)


async def on_help(message: Message) -> None:
    await message.answer(HELP_TEXT, parse_mode="HTML")


async def on_contact(message: Message, container: Container) -> None:
    contact = message.contact
    if contact.user_id != message.from_user.id:
        await message.answer("Iltimos, faqat o'zingizning telefon raqamingizni yuboring.", reply_markup=_contact_keyboard())
        return
    async with container.sessionmaker() as session:
        users = container.users(session)
        await users.upsert_telegram_user(_telegram_user(message), started_bot=True)
        try:
            user = await users.save_verified_phone(message.from_user.id, contact.phone_number)
        except ValueError:
            await message.answer("Telefon raqamni saqlab bo'lmadi. Ilovada qo'lda kiriting.")
            return
    await message.answer("✅ Telefon raqamingiz saqlandi.", reply_markup=ReplyKeyboardRemove())
    if user is not None:
        await container.notifier.push(user.id, "user.updated", {"phone_number": user.phone_number})
    keyboard = _app_keyboard(container)
    if keyboard:
        await message.answer("Endi ilovani ochishingiz mumkin 👇", reply_markup=keyboard)


async def on_offer_action(callback: CallbackQuery, container: Container) -> None:
    try:
        _, action, raw_offer_id = callback.data.split(":", 2)
        offer_id = uuid.UUID(raw_offer_id)
    except ValueError:
        await callback.answer("Noto'g'ri buyruq.", show_alert=True)
        return

    async with container.sessionmaker() as session:
        user = await container.users(session).get_by_telegram_id(callback.from_user.id)
        if user is None:
            await callback.answer("Avval ilovada ro'yxatdan o'ting.", show_alert=True)
            return
        rides = container.rides(session)
        try:
            if action == "a":
                await rides.accept_offer(user, offer_id=offer_id)
                answer = "✅ Buyurtma qabul qilindi! Ilovani oching."
            elif action == "r":
                await rides.reject_offer(user, offer_id=offer_id)
                answer = "Buyurtma rad etildi."
            else:
                answer = "Noto'g'ri buyruq."
        except AppError as exc:
            await callback.answer(exc.message, show_alert=True)
            try:
                await callback.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            return
    await callback.answer(answer)


# ------------------------------------------------------------------ admin

def _is_admin(message: Message, container: Container) -> bool:
    return message.from_user is not None and message.from_user.id in container.settings.admin_ids


def _admin_service(session, container: Container) -> AdminStatsService:
    return AdminStatsService(session, container.settings.display_timezone)


async def on_myid(message: Message) -> None:
    await message.answer(f"Sizning Telegram ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


async def on_stats(message: Message, container: Container) -> None:
    if not _is_admin(message, container):
        return
    async with container.sessionmaker() as session:
        service = _admin_service(session, container)
        st = await service.stats()
        now = service.local(clock.now_utc()).strftime("%d.%m.%Y %H:%M")
    text = (
        f"📊 <b>Bek Taxi statistikasi</b>\n<i>{now}</i>\n\n"
        f"👥 <b>Foydalanuvchilar:</b> {st.users_total}\n"
        f"   • bugun yangi: {st.users_today}\n"
        f"   • oxirgi 7 kun: {st.users_7d}\n"
        f"   • telefon raqami bor: {st.users_with_phone}\n"
        f"   • yo'lovchi rolida: {st.passengers}\n\n"
        f"🚗 <b>Haydovchilar:</b> {st.drivers_registered} ta ro'yxatdan o'tgan\n"
        f"   • hozir liniyada: {st.drivers_online} (shundan safarda: {st.drivers_busy})\n\n"
        f"🚕 <b>Buyurtmalar bugun:</b> {st.rides_today}\n"
        f"   • yakunlangan: {st.rides_completed_today}\n"
        f"   • bekor qilingan: {st.rides_cancelled_today}\n"
        f"   • haydovchi topilmagan: {st.rides_no_driver_today}\n"
        f"   • hozir qidiruvda: {st.rides_searching_now}\n"
        f"   • hozir yo'lda: {st.rides_active_now}\n\n"
        f"🏁 Jami yakunlangan safarlar: {st.rides_completed_total}\n\n"
        "/users — oxirgi ro'yxatdan o'tganlar\n/export — barcha foydalanuvchilar (Excel/CSV)"
    )
    await message.answer(text, parse_mode="HTML")


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def on_users(message: Message, container: Container) -> None:
    if not _is_admin(message, container):
        return
    parts = (message.text or "").split()
    limit = min(int(parts[1]), 50) if len(parts) > 1 and parts[1].isdigit() else 15
    async with container.sessionmaker() as session:
        rows = await _admin_service(session, container).users(limit=max(limit, 1))
    if not rows:
        await message.answer("Hali foydalanuvchilar yo'q.")
        return
    lines = [f"👥 <b>Oxirgi {len(rows)} foydalanuvchi</b>\n"]
    for row in rows:
        badge = "🚗" if row.is_driver else "🙋"
        handle = f" @{_escape(row.username)}" if row.username else ""
        lines.append(
            f"{badge} <b>{_escape(row.full_name)}</b>{handle}\n"
            f"   📞 {_escape(row.phone or '—')} · 🗓 {row.created_at:%d.%m.%Y %H:%M}"
        )
    lines.append("\nKo'proq: <code>/users 50</code> · Hammasi: /export")
    await message.answer("\n".join(lines), parse_mode="HTML")


async def on_export(message: Message, container: Container) -> None:
    if not _is_admin(message, container):
        return
    async with container.sessionmaker() as session:
        service = _admin_service(session, container)
        data = await service.users_csv()
        stamp = service.local(clock.now_utc()).strftime("%Y-%m-%d")
    await message.answer_document(
        BufferedInputFile(data, filename=f"bektaxi-foydalanuvchilar-{stamp}.csv"),
        caption="📎 Barcha foydalanuvchilar. Excel yoki Google Sheets'da oching.",
    )


def build_router() -> Router:
    router = Router(name="taxi")
    router.message.register(on_start, CommandStart())
    router.message.register(on_help, Command("help"))
    router.message.register(on_myid, Command("myid"))
    router.message.register(on_stats, Command("stats"))
    router.message.register(on_users, Command("users"))
    router.message.register(on_export, Command("export"))
    router.message.register(on_contact, F.contact)
    router.callback_query.register(on_offer_action, F.data.startswith(f"{OFFER_CALLBACK_PREFIX}:"))
    return router
