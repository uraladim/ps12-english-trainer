"""Reply and inline keyboards used by the bot."""

from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎯 Почати квіз"), KeyboardButton(text="📚 Набори слів")],
            [KeyboardButton(text="👤 Мій профіль"), KeyboardButton(text="🏆 Рейтинг")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Оберіть дію",
    )


def admin_menu_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Новий набір", callback_data="admin:add_set")
    builder.button(text="📚 Набори", callback_data="admin:sets:0")
    builder.button(text="📊 Статистика", callback_data="admin:stats")
    builder.button(text="⚙️ Налаштування", callback_data="admin:settings")
    builder.button(text="🏠 Головне меню", callback_data="admin:main")
    builder.adjust(1)
    return builder.as_markup()


def import_preview_keyboard(kind: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Імпортувати", callback_data=f"admin:import:{kind}")
    builder.button(text="❌ Скасувати", callback_data="admin:import:cancel")
    builder.adjust(1)
    return builder.as_markup()
