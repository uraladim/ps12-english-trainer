"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import os


DEFAULT_DATABASE_PATH = "data/quiz_bot.db"
RAILWAY_DATABASE_PATH = "/data/quiz_bot.db"
RAILWAY_ENVIRONMENT_VARIABLES = (
    "RAILWAY_ENVIRONMENT",
    "RAILWAY_PROJECT_ID",
    "RAILWAY_SERVICE_ID",
)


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

        database_path = os.getenv("DB_PATH")
        is_railway = any(os.getenv(name) for name in RAILWAY_ENVIRONMENT_VARIABLES)
        if is_railway:
            if database_path is None:
                raise RuntimeError(
                    "DB_PATH must be set to /data/quiz_bot.db on Railway. "
                    "The production database path is never inferred."
                )
            if database_path != RAILWAY_DATABASE_PATH:
                raise RuntimeError(
                    "DB_PATH must be /data/quiz_bot.db on Railway so the "
                    "persistent volume is used."
                )

        return cls(
            bot_token=bot_token,
            admin_id=admin_id,
            database_path=database_path or DEFAULT_DATABASE_PATH,
        )
