"""Uzbek Telegram message texts and keyboards."""

from html import escape

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

OFFER_CALLBACK_PREFIX = "of"


def format_distance(meters: float | None) -> str:
    if meters is None:
        return "noma'lum"
    if meters < 1000:
        return f"{max(10, round(meters / 10) * 10):.0f} m"
    return f"{meters / 1000:.1f} km"


def open_app_button(webapp_url: str, text: str = "📱 Ilovani ochish") -> InlineKeyboardButton | None:
    if not webapp_url.startswith("https://"):
        return None
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=webapp_url))


def open_app_keyboard(webapp_url: str) -> InlineKeyboardMarkup | None:
    button = open_app_button(webapp_url)
    return InlineKeyboardMarkup(inline_keyboard=[[button]]) if button else None


def offer_callback(action: str, offer_id: str) -> str:
    return f"{OFFER_CALLBACK_PREFIX}:{action}:{offer_id}"


def offer_text(distance_m: float | None, has_destination: bool, passenger_first_name: str | None, timeout_s: int) -> str:
    lines = [
        "🚕 <b>Yangi buyurtma!</b>",
        "",
        f"📍 Mijozgacha: <b>~{format_distance(distance_m)}</b> (to'g'ri chiziq bo'yicha)",
        f"🏁 Manzil: {'xaritada belgilangan' if has_destination else 'ko‘rsatilmagan'}",
    ]
    if passenger_first_name:
        lines.append(f"👤 Mijoz: {escape(passenger_first_name)}")
    lines += ["", f"⏳ Javob berish uchun {timeout_s} soniya bor."]
    return "\n".join(lines)


def offer_keyboard(offer_id: str, webapp_url: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="✅ Qabul qilish", callback_data=offer_callback("a", offer_id)),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=offer_callback("r", offer_id)),
        ]
    ]
    button = open_app_button(webapp_url, "🗺 Xaritada ko'rish")
    if button:
        rows.append([button])
    return InlineKeyboardMarkup(inline_keyboard=rows)


OFFER_CLOSED_TEXT = {
    "ACCEPTED": "✅ Siz bu buyurtmani qabul qildingiz. Ilovani ochib, mijoz ma'lumotlarini ko'ring.",
    "REJECTED": "❌ Buyurtma rad etildi.",
    "EXPIRED": "⌛ Javob berish vaqti tugadi. Buyurtma boshqa haydovchiga yuborildi.",
    "CANCELLED": "🚫 Buyurtma bekor qilindi.",
}


def ride_accepted_text(driver_name: str, vehicle_color: str, plate: str, distance_m: float | None) -> str:
    return (
        "✅ <b>Haydovchi topildi!</b>\n\n"
        f"👤 {escape(driver_name)}\n"
        f"🚗 {escape(vehicle_color)}, <b>{escape(plate)}</b>\n"
        f"📍 Sizgacha: ~{format_distance(distance_m)} (to'g'ri chiziq bo'yicha)\n\n"
        "Haydovchi qayerdaligini ilovada kuzatib boring."
    )


DRIVER_ARRIVED_TEXT = "🚕 <b>Haydovchi yetib keldi!</b>\nIltimos, mashinaga chiqing."
RIDE_STARTED_TEXT = "🛣 Safar boshlandi. Yo'lingiz bexatar bo'lsin!"
RIDE_COMPLETED_TEXT = "🏁 Safar yakunlandi. Xizmatimizdan foydalanganingiz uchun rahmat!"
NO_DRIVERS_TEXT = (
    "😔 Afsuski, hozir yaqin atrofda bo'sh haydovchi topilmadi.\nBirozdan so'ng qayta urinib ko'ring."
)
SEARCH_EXPIRED_TEXT = "⌛ Haydovchi qidirish vaqti tugadi. Iltimos, qayta buyurtma bering."
PASSENGER_CANCELLED_TEXT = "🚫 Mijoz buyurtmani bekor qildi. Siz yana yangi buyurtmalarni qabul qila olasiz."
DRIVER_CANCELLED_TEXT = "🚫 Haydovchi buyurtmani bekor qildi. Iltimos, qayta taksi chaqiring."
DRIVER_AUTO_OFFLINE_TEXT = (
    "⚠️ Siz liniyadan chiqarildingiz: 90 soniyadan beri ilovadan aloqa bo'lmadi.\n"
    "Ishni davom ettirish uchun ilovani oching va «Ishni boshlash» tugmasini bosing.\n\n"
    "Eslatma: buyurtmalar kelishi uchun Telegram oynasini ochiq va faol saqlang."
)
