import asyncio
import unittest
from types import SimpleNamespace

from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.handlers.group_quiz import (
    _DIRECTION_CODES,
    _build_group_question,
    handle_group_quiz,
    handle_group_quiz_answer,
)
from telegram_bot.quiz import normalize_term


class FakeGroupMessage:
    def __init__(self, user_id: int, chat_type: str = "group") -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.chat = SimpleNamespace(
            id=-100123,
            type=chat_type,
            title="English Study",
        )
        self.responses: list[tuple[str, object | None]] = []
        self.reply_markup: object | None = None
        self.edits: list[tuple[str, object | None]] = []

    async def answer(self, text: str, reply_markup: object | None = None) -> None:
        self.responses.append((text, reply_markup))
        self.reply_markup = reply_markup

    async def edit_text(self, text: str, reply_markup: object | None = None) -> None:
        self.edits.append((text, reply_markup))
        self.reply_markup = reply_markup


class FakeGroupCallback:
    def __init__(self, data: str, user_id: int, message: FakeGroupMessage) -> None:
        self.data = data
        self.from_user = SimpleNamespace(id=user_id, full_name=f"User {user_id}")
        self.message = message
        self.responses: list[tuple[str, bool]] = []

    async def answer(self, text: str = "", show_alert: bool = False) -> None:
        self.responses.append((text, show_alert))


class GroupQuizTests(unittest.IsolatedAsyncioTestCase):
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

    async def asyncTearDown(self) -> None:
        await self.database.close()

    async def test_command_is_limited_to_admin_and_group_chat(self) -> None:
        private_admin = FakeGroupMessage(42, chat_type="private")
        await handle_group_quiz(private_admin, self.settings, self.database)
        self.assertIn("лише в групі", private_admin.responses[0][0])

        regular_user = FakeGroupMessage(100)
        await handle_group_quiz(regular_user, self.settings, self.database)
        self.assertIn("Доступ заборонено", regular_user.responses[0][0])

        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quizzes"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 0)

    async def test_shared_question_has_private_results_and_duplicate_protection(self) -> None:
        group_message = FakeGroupMessage(42)
        await handle_group_quiz(group_message, self.settings, self.database)

        text, markup = group_message.responses[0]
        self.assertIn("Груповий квіз", text)
        buttons = [button for row in markup.inline_keyboard for button in row]
        self.assertEqual(len(buttons), 4)
        self.assertEqual(len({button.callback_data for button in buttons}), 4)
        self.assertEqual(len(group_message.responses), 1)

        _, _, quiz_id_raw, word_id_raw, direction, _ = buttons[0].callback_data.split(":")
        quiz_id = int(quiz_id_raw)
        word_id = int(word_id_raw)
        word = await self.database.get_word(word_id)
        words = await self.database.get_quiz_words()
        question = _build_group_question(
            word,
            _DIRECTION_CODES[direction],
            quiz_id,
            words,
        )
        correct_index = next(
            index
            for index, option in enumerate(question.options or [])
            if normalize_term(option) == normalize_term(question.correct_answer)
        )
        wrong_index = next(index for index in range(4) if index != correct_index)
        correct_data = buttons[correct_index].callback_data
        wrong_data = buttons[wrong_index].callback_data

        await self.database.connection.execute(
            "UPDATE users SET total_xp = 90 WHERE telegram_id = 100"
        )
        await self.database.connection.execute(
            "UPDATE users SET total_xp = 10 WHERE telegram_id = 101"
        )
        await self.database.connection.commit()

        first_user = FakeGroupCallback(correct_data, 100, group_message)
        await handle_group_quiz_answer(first_user, self.database)
        self.assertEqual(first_user.responses[0], (
            "✅ Правильно! +10 XP\n"
            "🌱 Рівень 2 · 100/250 XP\n"
            "🌱 Новачок",
            True,
        ))
        self.assertIn("👥 Відповіли: 1", group_message.edits[-1][0])
        self.assertIsNotNone(group_message.edits[-1][1])
        self.assertEqual(len(group_message.responses), 2)
        self.assertIn("досягнув 2 рівня", group_message.responses[1][0])

        duplicate = FakeGroupCallback(correct_data, 100, group_message)
        await handle_group_quiz_answer(duplicate, self.database)
        self.assertEqual(duplicate.responses, [("Ти вже відповів на цей квіз.", True)])
        self.assertEqual(len(group_message.responses), 2)

        second_user = FakeGroupCallback(wrong_data, 101, group_message)
        await handle_group_quiz_answer(second_user, self.database)
        self.assertTrue(second_user.responses[0][1])
        self.assertIn("−3 XP", second_user.responses[0][0])
        self.assertIn("🌱 Рівень 1 · 7/100 XP", second_user.responses[0][0])
        self.assertIn("👥 Відповіли: 2", group_message.edits[-1][0])
        self.assertEqual(len(group_message.responses), 2)

        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quiz_answers"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 2)
        self.assertEqual((await self.database.get_user(100))["total_xp"], 100)
        self.assertEqual((await self.database.get_user(101))["total_xp"], 7)
        async with self.database.connection.execute(
            """
            SELECT user_id, correct_count, wrong_count
            FROM user_word_stats
            ORDER BY user_id
            """
        ) as cursor:
            self.assertEqual(
                [tuple(row) for row in await cursor.fetchall()],
                [(100, 1, 0), (101, 0, 1)],
            )
        async with self.database.connection.execute(
            """
            SELECT group_id, user_id, level, COUNT(*)
            FROM level_announcements
            GROUP BY group_id, user_id, level
            """
        ) as cursor:
            self.assertEqual([tuple(row) for row in await cursor.fetchall()], [(1, 100, 2, 1)])

    async def test_callback_after_expiration_cannot_change_progress(self) -> None:
        group_message = FakeGroupMessage(42)
        await handle_group_quiz(group_message, self.settings, self.database)
        buttons = [
            button
            for row in group_message.responses[0][1].inline_keyboard
            for button in row
        ]
        quiz_id = int(buttons[0].callback_data.split(":")[2])
        await self.database.connection.execute(
            """
            UPDATE group_quizzes
            SET status = 'completed', completed_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (quiz_id,),
        )
        await self.database.connection.commit()

        callback = FakeGroupCallback(buttons[0].callback_data, 100, group_message)
        await handle_group_quiz_answer(callback, self.database)
        self.assertEqual(callback.responses, [("⏰ Цей квіз уже завершено.", True)])
        self.assertEqual(group_message.edits[-1][1], None)
        self.assertEqual((await self.database.get_user(100))["total_xp"], 0)
        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quiz_answers"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 0)

    async def test_concurrent_duplicate_callbacks_count_once_and_award_xp_once(self) -> None:
        group_message = FakeGroupMessage(42)
        await handle_group_quiz(group_message, self.settings, self.database)
        buttons = [
            button
            for row in group_message.responses[0][1].inline_keyboard
            for button in row
        ]
        callback_data = buttons[0].callback_data

        callbacks = [
            FakeGroupCallback(callback_data, 100, group_message),
            FakeGroupCallback(callback_data, 100, group_message),
        ]
        await asyncio.gather(
            *(handle_group_quiz_answer(callback, self.database) for callback in callbacks)
        )

        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quiz_answers"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 1)
        self.assertEqual((await self.database.get_user(100))["total_xp"], 10)
        self.assertEqual(len(group_message.edits), 1)
        self.assertIn("👥 Відповіли: 1", group_message.edits[0][0])
        self.assertIsNotNone(group_message.edits[0][1])
        self.assertEqual(
            sum("Ти вже відповів на цей квіз." in response[0] for callback in callbacks for response in callback.responses),
            1,
        )

    async def test_private_popup_uses_shared_max_level_progress(self) -> None:
        group_message = FakeGroupMessage(42)
        await handle_group_quiz(group_message, self.settings, self.database)
        buttons = [
            button
            for row in group_message.responses[0][1].inline_keyboard
            for button in row
        ]
        await self.database.connection.execute(
            "UPDATE users SET total_xp = 104995 WHERE telegram_id = 100"
        )
        await self.database.connection.commit()

        popup = FakeGroupCallback(buttons[0].callback_data, 100, group_message)
        await handle_group_quiz_answer(popup, self.database)
        popup_text = popup.responses[0][0]
        self.assertIn("🏆 Рівень 50 · 105005 XP", popup_text)
        self.assertIn("🏆 Максимальний рівень!", popup_text)
        self.assertIn("🏆 Легенда", popup_text)