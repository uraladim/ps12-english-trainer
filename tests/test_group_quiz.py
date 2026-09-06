import unittest
from types import SimpleNamespace

from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.handlers.group_quiz import (
    handle_group_quiz,
    handle_group_quiz_answer,
)


class FakeGroupMessage:
    def __init__(self, user_id: int, chat_type: str = "group") -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.chat = SimpleNamespace(
            id=-100123,
            type=chat_type,
            title="English Study",
        )
        self.responses: list[tuple[str, object | None]] = []

    async def answer(self, text: str, reply_markup: object | None = None) -> None:
        self.responses.append((text, reply_markup))


class FakeGroupCallback:
    def __init__(self, data: str, user_id: int, message: FakeGroupMessage) -> None:
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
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

        callback_data = buttons[0].callback_data
        first_user = FakeGroupCallback(callback_data, 100, group_message)
        await handle_group_quiz_answer(first_user, self.database)
        self.assertTrue(first_user.responses[0][1])
        self.assertTrue(
            first_user.responses[0][0].startswith(("✅", "❌"))
        )
        self.assertEqual(len(group_message.responses), 1)

        duplicate = FakeGroupCallback(callback_data, 100, group_message)
        await handle_group_quiz_answer(duplicate, self.database)
        self.assertEqual(duplicate.responses, [("Ти вже відповів на цей квіз.", True)])

        second_user = FakeGroupCallback(callback_data, 101, group_message)
        await handle_group_quiz_answer(second_user, self.database)
        self.assertTrue(second_user.responses[0][1])
        self.assertEqual(len(group_message.responses), 1)

        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM group_quiz_answers"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 2)
        self.assertEqual((await self.database.get_user(100))["total_xp"], 0)
        self.assertEqual((await self.database.get_user(101))["total_xp"], 0)
        async with self.database.connection.execute(
            "SELECT COUNT(*) FROM user_word_stats"
        ) as cursor:
            self.assertEqual((await cursor.fetchone())[0], 0)