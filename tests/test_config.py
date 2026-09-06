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

    @patch.dict(
        os.environ,
        {
            "BOT_TOKEN": "test-token",
            "ADMIN_ID": "42",
            "BOT_DATABASE_PATH": "/unsafe/legacy-path.db",
        },
        clear=True,
    )
    def test_legacy_database_path_variable_is_not_used(self) -> None:
        settings = Settings.from_env()

        self.assertEqual(settings.database_path, DEFAULT_DATABASE_PATH)

    @patch.dict(
        os.environ,
        {
            "BOT_TOKEN": "test-token",
            "ADMIN_ID": "42",
            "RAILWAY_ENVIRONMENT": "production",
        },
        clear=True,
    )
    def test_railway_requires_explicit_persistent_database_path(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "DB_PATH must be set"):
            Settings.from_env()

    @patch.dict(
        os.environ,
        {
            "BOT_TOKEN": "test-token",
            "ADMIN_ID": "42",
            "DB_PATH": "data/quiz_bot.db",
            "RAILWAY_ENVIRONMENT": "production",
        },
        clear=True,
    )
    def test_railway_rejects_non_persistent_database_path(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "DB_PATH must be /data/quiz_bot.db"):
            Settings.from_env()