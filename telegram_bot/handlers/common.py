"""Commands available to every user."""

from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name=__name__)


@router.message(Command("id"))
async def handle_id(message: Message) -> None:
    """Return the current user's numeric Telegram ID."""
    if message.from_user is None:
        return
    await message.answer(f"Ваш Telegram ID: <code>{escape(str(message.from_user.id))}</code>")
