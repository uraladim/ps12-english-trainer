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

    async def edit_message_text(self, **kwargs):
        self.edits.append(kwargs)


class GroupSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database(":memory:")
        await self.database.connect()
        await self.database.upsert_user(42, "admin", "Admin", None)
        await self.database.upsert_user(100, "first", "First", None)
        await self.database.upsert_user(101, "second", "Second", None)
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

        before_expiry = datetime(2026, 9, 6, 3, 29, tzinfo=timezone.utc)
        self.assertEqual(await scheduler.tick(before_expiry), 0)
        self.assertEqual(
            (await self.database.get_group_quiz(quiz_id))["status"],
            "active",
        )
        self.assertEqual(bot.edits, [])

        now = datetime(2026, 9, 6, 6, 0, tzinfo=timezone.utc)
        self.assertEqual(await scheduler.tick(now), 0)
        self.assertEqual(
            (await self.database.get_group_quiz(quiz_id))["status"],
            "completed",
        )
        self.assertEqual(
            bot.edits,
            [
                {
                    "chat_id": -100123,
                    "message_id": 77,
                    "text": "🏁 <b>Квіз завершено</b>\n\n"
                    "Питання недоступне\n"
                    "👥 Відповіли: 0\n"
                    "✅ Правильно: 0\n"
                    "❌ Неправильно: 0\n"
                    "🎯 Точність: —\n"
                    "💡 Правильна відповідь: —",
                    "reply_markup": None,
                }
            ],
        )

    async def test_final_summary_has_counts_accuracy_and_is_idempotent_after_restart(self) -> None:
        bot = FakeSchedulerBot()
        quiz_id = await self.database.create_group_quiz(
            self.group_id,
            word_set_id=1,
            created_by=42,
            status="active",
        )
        await self.database.set_group_quiz_content(
            quiz_id,
            word_id=int((await self.database.get_quiz_words())[0]["id"]),
            mode="english_to_ukrainian",
            question_prompt="pigeon",
            correct_answer="голуб",
        )
        await self.database.set_group_quiz_message(quiz_id, 88)
        word_id = int((await self.database.get_quiz_words())[0]["id"])
        await self.database.record_group_quiz_answer(
            quiz_id, 100, word_id, "голуб", True
        )
        await self.database.record_group_quiz_answer(
            quiz_id, 101, word_id, "чайка", False
        )
        await self.database.connection.execute(
            """
            UPDATE group_quizzes
            SET started_at = ?
            WHERE id = ?
            """,
            ("2026-09-06 03:00:00", quiz_id),
        )
        await self.database.connection.commit()
        xp_before = [
            (await self.database.get_user(user_id))["total_xp"]
            for user_id in (100, 101)
        ]

        first_scheduler = GroupQuizScheduler(self.database, bot)
        self.assertEqual(
            await first_scheduler.tick(datetime(2026, 9, 6, 3, 30, tzinfo=timezone.utc)),
            0,
        )
        self.assertEqual(
            (await self.database.get_group_quiz(quiz_id))["status"],
            "completed",
        )
        self.assertEqual(
            [(await self.database.get_user(user_id))["total_xp"] for user_id in (100, 101)],
            xp_before,
        )
        final_text = bot.edits[0]["text"]
        self.assertIn("🏁 <b>Квіз завершено</b>", final_text)
        self.assertIn("pigeon", final_text)
        self.assertIn("👥 Відповіли: 2", final_text)
        self.assertIn("✅ Правильно: 1", final_text)
        self.assertIn("❌ Неправильно: 1", final_text)
        self.assertIn("🎯 Точність: 50%", final_text)
        self.assertIn("💡 Правильна відповідь: голуб", final_text)
        self.assertIsNone(bot.edits[0]["reply_markup"])

        second_scheduler = GroupQuizScheduler(self.database, bot)
        self.assertEqual(
            await second_scheduler.tick(datetime(2026, 9, 6, 4, 0, tzinfo=timezone.utc)),
            0,
        )
        self.assertEqual(len(bot.edits), 1)

    async def test_automatic_quiz_uses_same_active_lifecycle(self) -> None:
        await self.database.set_group_auto_quiz_enabled(self.group_id, True)
        bot = FakeSchedulerBot()
        scheduler = GroupQuizScheduler(self.database, bot)
        await self.database.connection.execute(
            """
            UPDATE groups
            SET min_quizzes_per_day = 1, max_quizzes_per_day = 1
            WHERE id = ?
            """,
            (self.group_id,),
        )
        await self.database.connection.commit()
        await self.database.connection.execute(
            """
            INSERT INTO group_quiz_schedules
                (group_id, schedule_date, planned_times, target_count)
            VALUES (?, ?, ?, ?)
            """,
            (self.group_id, "2026-09-06", json.dumps(["09:00"]), 1),
        )
        await self.database.connection.commit()

        self.assertEqual(
            await scheduler.tick(datetime(2026, 9, 6, 6, 30, tzinfo=timezone.utc)),
            1,
        )
        self.assertEqual(len(bot.sent), 1)
        self.assertIn("👥 Відповіли: 0", bot.sent[0]["text"])
        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quizzes WHERE status = 'active'"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 1)

    def test_daily_times_stay_inside_window(self) -> None:
        times = generate_daily_times(3, 5, 9, 21)
        self.assertGreaterEqual(len(times), 3)
        self.assertLessEqual(len(times), 5)
        self.assertEqual(times, sorted(times))
        self.assertTrue(all("09:00" <= time < "21:00" for time in times))