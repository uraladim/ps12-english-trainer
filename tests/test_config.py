import os
import unittest
from unittest.mock import patch

from telegram_bot.config import DEFAULT_DATABASE_PATH, Settings


class ConfigTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {"BOT_TOKEN": "test-token", "ADMIN_ID": "42"},
        clear=True,
    )
    def test_database_path_defaults_to_existing_location(self) -> None:
        settings = Settings.from_env()

        self.assertEqual(settings.database_path, DEFAULT_DATABASE_PATH)

    @patch.dict(
        os.environ,
        {
            "BOT_TOKEN": "test-token",
            "ADMIN_ID": "42",
            "DB_PATH": "/data/quiz_bot.db",
        },
        clear=True,
    )
    def test_db_path_overrides_default(self) -> None:
        settings = Settings.from_env()

        self.assertEqual(settings.database_path, "/data/quiz_bot.db")