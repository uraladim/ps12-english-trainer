from datetime import datetime, timezone
import json
from types import SimpleNamespace
import unittest

from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.group_scheduler import GroupQuizScheduler, generate_daily_times
from telegram_bot.handlers.group_quiz import (
    handle_group_auto_off,
    handle_group_auto_on,
    handle_group_status,
)


class FakeSchedulerMessage:
    def __init__(self, user_id: int, chat_id: int = -100123) -> None:
        self.from_user = SimpleNamespace(id=user_id, full_name=f"User {user_id}")
        self.chat = SimpleNamespace(
            id=chat_id,
            type="supergroup",
            title="English Study",
        )
        self.responses: list[tuple[str, object | None]] = []

    async def answer(self, text: str, reply_markup: object | None = None):
        self.responses.append((text, reply_markup))
        return SimpleNamespace(message_id=len(self.responses))


class FakeSchedulerBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []
        self.edits: list[dict[str, object]] = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=len(self.sent) + 100)

    async def edit_message_reply_markup(self, **kwargs):
        self.edits.append(kwargs)


class GroupSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database(":memory:")
        await self.database.connect()
        await self.database.upsert_user(42, "admin", "Admin", None)
        await self.database.create_word_set(
            "Group words",
            "",
            42,
            [
                ("one", "один", "one", "один"),
                ("two", "два", "two", "два"),
                ("three", "три", "three", "три"),
                ("four", "чотири", "four", "чотири"),
            ],
        )
        self.settings = Settings("test-token", 42, ":memory:")
        self.group_id = await self.database.create_group(-100123, "English Study", 42)

    async def asyncTearDown(self) -> None:
        await self.database.close()

    async def test_auto_commands_persist_settings_and_require_admin(self) -> None:
        admin = FakeSchedulerMessage(42)
        await handle_group_auto_on(admin, self.settings, self.database)
        group = await self.database.get_group_by_chat_id(-100123)
        self.assertEqual(group["auto_quiz_enabled"], 1)
        self.assertIn("увімкнено", admin.responses[0][0])

        status = FakeSchedulerMessage(42)
        await handle_group_status(status, self.settings, self.database)
        self.assertIn("3–5", status.responses[0][0])
        self.assertIn("09:00–21:00", status.responses[0][0])
        self.assertIn("Europe/Kyiv", status.responses[0][0])

        regular_user = FakeSchedulerMessage(100)
        await handle_group_auto_off(regular_user, self.settings, self.database)
        self.assertIn("Доступ заборонено", regular_user.responses[0][0])
        self.assertEqual(
            (await self.database.get_group_by_chat_id(-100123))["auto_quiz_enabled"],
            1,
        )

        await handle_group_auto_off(admin, self.settings, self.database)
        self.assertEqual(
            (await self.database.get_group_by_chat_id(-100123))["auto_quiz_enabled"],
            0,
        )

    async def test_schedule_is_persisted_and_one_due_slot_is_claimed_once(self) -> None:
        await self.database.set_group_auto_quiz_enabled(self.group_id, True)
        bot = FakeSchedulerBot()
        scheduler = GroupQuizScheduler(self.database, bot)
        before_start = datetime(2026, 9, 6, 5, 0, tzinfo=timezone.utc)

        await scheduler.tick(before_start)
        await scheduler.tick(before_start)
        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quiz_schedules"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 1)
        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quizzes"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 0)

        await self.database.connection.execute(
            """
            UPDATE group_quiz_schedules
            SET planned_times = ?, target_count = ?, published_count = 0
            """,
            (json.dumps(["09:00"]), 1),
        )
        await self.database.connection.commit()
        due = datetime(2026, 9, 6, 6, 30, tzinfo=timezone.utc)
        self.assertEqual(await scheduler.tick(due), 1)
        self.assertEqual(await scheduler.tick(due), 0)
        self.assertEqual(len(bot.sent), 1)
        async with self.database.connection.execute(
            "SELECT published_count FROM group_quiz_schedules"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 1)

    async def test_expired_quiz_is_closed_and_buttons_are_removed(self) -> None:
        bot = FakeSchedulerBot()
        scheduler = GroupQuizScheduler(self.database, bot)
        quiz_id = await self.database.create_group_quiz(
            self.group_id,
            created_by=42,
            status="active",
        )
        await self.database.connection.execute(
            """
            UPDATE group_quizzes
            SET started_at = ?, message_id = ?
            WHERE id = ?
            """,
            ("2026-09-06 03:00:00", 77, quiz_id),
        )
        await self.database.connection.commit()

        now = datetime(2026, 9, 6, 6, 0, tzinfo=timezone.utc)
        self.assertEqual(await scheduler.tick(now), 0)
        self.assertEqual(
            (await self.database.get_group_quiz(quiz_id))["status"],
            "completed",
        )
        self.assertEqual(
            bot.edits,
            [{"chat_id": -100123, "message_id": 77, "reply_markup": None}],
        )

    def test_daily_times_stay_inside_window(self) -> None:
        times = generate_daily_times(3, 5, 9, 21)
        self.assertGreaterEqual(len(times), 3)
        self.assertLessEqual(len(times), 5)
        self.assertEqual(times, sorted(times))
        self.assertTrue(all("09:00" <= time < "21:00" for time in times))