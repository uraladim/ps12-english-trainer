"""Handler for the /start command."""

from html import escape

from aiogram import Bot, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from telegram_bot.keyboards import main_menu_keyboard
from telegram_bot.ui import present_ui

router = Router(name=__name__)


@router.message(CommandStart())
async def handle_start(
    message: Message,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    """Welcome a user to the English-Ukrainian quiz bot."""
    if state is not None:
        await state.clear()
    user_name = escape(message.from_user.full_name) if message.from_user else "there"
    await present_ui(
        message,
        f"Hello, {user_name}!\n"
        "Вітаю у вікторині з англійської та української мов.\n\n"
        "Оберіть дію в меню нижче.",
        reply_markup=main_menu_keyboard(),
        bot=bot,
    )
