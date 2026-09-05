"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import os


DEFAULT_DATABASE_PATH = "data/quiz_bot.db"


@dataclass(frozen=True)
class Settings:
    """Runtime settings required by the bot."""

    bot_token: str
    admin_id: int
    database_path: str

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings and fail clearly when required configuration is missing."""
        bot_token = os.getenv("BOT_TOKEN")
        if not bot_token:
            raise RuntimeError(
                "BOT_TOKEN is not set. Add the Telegram bot token to the environment "
                "before starting the bot."
            )

        admin_id_value = os.getenv("ADMIN_ID")
        if not admin_id_value:
            raise RuntimeError(
                "ADMIN_ID is not set. Add the Telegram administrator ID to Replit "
                "Secrets before starting the bot."
            )
        try:
            admin_id = int(admin_id_value)
        except ValueError as error:
            raise RuntimeError("ADMIN_ID must be a numeric Telegram user ID.") from error

        return cls(
            bot_token=bot_token,
            admin_id=admin_id,
            database_path=(
                os.getenv("DB_PATH")
                or os.getenv("BOT_DATABASE_PATH")
                or DEFAULT_DATABASE_PATH
            ),
        )
