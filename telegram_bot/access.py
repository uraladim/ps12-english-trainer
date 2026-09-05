"""Access checks shared by admin handlers."""

from telegram_bot.config import Settings


def is_admin(telegram_id: int, settings: Settings) -> bool:
    return telegram_id == settings.admin_id