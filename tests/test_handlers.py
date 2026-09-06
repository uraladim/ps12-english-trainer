import unittest

from datetime import datetime, timezone
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.types import Update, User

from telegram_bot.config import Settings
from telegram_bot.handlers.admin import handle_admin
from telegram_bot.handlers.common import handle_id
from telegram_bot.handlers.menu import handle_profile, ranking_text
from telegram_bot.handlers.sets import handle_user_sets
from telegram_bot.handlers.start import handle_start
from telegram_bot.database import Database
from telegram_bot.main import build_dispatcher


class FakeUser:
    def __init__(self, user_id: int, full_name: str = "Test User") -> None:
        self.id = user_id
        self.full_name = full_name


class FakeMessage:
    def __init__(self, user_id: int, full_name: str = "Test User") -> None:
        self.from_user = FakeUser(user_id, full_name)
        self.responses: list[tuple[str, object | None]] = []

    async def answer(self, text: str, reply_markup: object | None = None) -> None:
        self.responses.append((text, reply_markup))


class FakeState:
    def __init__(self, state: str) -> None:
        self.state = state

    async def get_state(self) -> str:
        return self.state

    async def clear(self) -> None:
        self.state = None


class HandlerSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_keeps_bilingual_welcome_and_main_menu(self) -> None:
        message = FakeMessage(42, "<Student>")

        await handle_start(message)

        text, markup = message.responses[0]
        self.assertIn("Вітаю", text)
        self.assertIsNotNone(markup)
        labels = [
            button.text
            for row in markup.keyboard
            for button in row
        ]
        self.assertEqual(
            labels,
            ["🎯 Почати квіз", "📚 Набори слів", "👤 Мій профіль", "🏆 Рейтинг"],
        )
        self.assertNotIn("<Student>", text)

    async def test_id_returns_numeric_telegram_id(self) -> None:
        message = FakeMessage(987654321)

        await handle_id(message)

        self.assertIn("<code>987654321</code>", message.responses[0][0])

    async def test_admin_is_allowed_and_regular_user_is_denied(self) -> None:
        settings = Settings(
            bot_token="test-token-not-used",
            admin_id=42,
            database_path=":memory:",
        )
        admin_message = FakeMessage(42)
        regular_message = FakeMessage(7)

        await handle_admin(admin_message, settings)
        await handle_admin(regular_message, settings)

        self.assertIn("Панель адміністратора", admin_message.responses[0][0])
        self.assertIn("Доступ заборонено", regular_message.responses[0][0])

    async def test_profile_handler_uses_persisted_learned_word_count(self) -> None:
        database = Database(":memory:")
        await database.connect()
        try:
            await database.upsert_user(42, "student", "Test", None)
            set_id = await database.create_word_set(
                "Basics", "", 42, [("hello", "привіт", "hello", "привіт")]
            )
            word_id = int((await database.get_words(set_id, 1, 0))[0]["id"])
            await database.record_answer(42, word_id, correct=True)

            message = FakeMessage(42)
            await handle_profile(message, database)

            text = message.responses[0][0]
            self.assertIn("⭐ Рівень 1 · 🌱 Новачок", text)
            self.assertIn("✨ 10 XP", text)
            self.assertIn("📚 Вивчено слів: 1", text)
            self.assertIn("🎯 Відповідей: 1", text)
        finally:
            await database.close()

    async def test_setup_navigation_clears_setup_but_not_real_quiz(self) -> None:
        database = Database(":memory:")
        await database.connect()
        try:
            await database.upsert_user(42, "student", "Test", None)
            setup_state = FakeState("QuizStates:choosing_mode")
            profile_message = FakeMessage(42)

            await handle_profile(profile_message, database, setup_state)

            self.assertIsNone(await setup_state.get_state())
            self.assertIsNotNone(profile_message.responses[0][1])

            await database.create_word_set(
                "Basics", "", 42, [("hello", "привіт", "hello", "привіт")]
            )
            setup_state.state = "QuizStates:choosing_set"
            sets_message = FakeMessage(42)

            await handle_user_sets(sets_message, database, setup_state)

            self.assertIsNone(await setup_state.get_state())
            self.assertIn("Набори слів", sets_message.responses[0][0])

            active_state = FakeState("QuizStates:answering_choice")
            await handle_profile(FakeMessage(42), database, active_state)
            self.assertEqual(
                await active_state.get_state(), "QuizStates:answering_choice"
            )
        finally:
            await database.close()

    async def test_ranking_handler_shows_current_position_and_top_ten(self) -> None:
        database = Database(":memory:")
        await database.connect()
        try:
            for user_id in range(1, 13):
                await database.upsert_user(
                    user_id,
                    None,
                    f"User {user_id}",
                    None,
                )
            await database.connection.execute(
                "UPDATE users SET total_xp = ? WHERE telegram_id = ?",
                (0, 12),
            )
            await database.connection.commit()
            for user_id in range(1, 12):
                await database.connection.execute(
                    "UPDATE users SET total_xp = ? WHERE telegram_id = ?",
                    ((12 - user_id) * 10, user_id),
                )
            await database.connection.commit()

            text = ranking_text(await database.get_ranking(), current_user_id=12)

            self.assertIn("🏆 <b>Рейтинг PS-12</b>", text)
            self.assertIn("🥇 User 1 — 110 XP • ⭐ 2 • 🌱 Новачок", text)
            self.assertIn("10. User 10 — 20 XP • ⭐ 1 • 🌱 Новачок", text)
            self.assertNotIn("User 11 —", text)
            self.assertIn("👤 Ви: #12", text)
            self.assertIn("✨ 0 XP · ⭐ Рівень 1", text)
            self.assertNotIn("User 12", text.split("👤 Ви:")[0])
        finally:
            await database.close()

    def test_ranking_text_handles_ties_and_missing_names(self) -> None:
        users = [
            {
                "telegram_id": 2,
                "first_name": "Same",
                "last_name": None,
                "username": None,
                "total_xp": 100,
            },
            {
                "telegram_id": 1,
                "first_name": "Same",
                "last_name": None,
                "username": None,
                "total_xp": 100,
            },
            {
                "telegram_id": 3,
                "first_name": "",
                "last_name": None,
                "username": None,
                "total_xp": 0,
            },
        ]

        text = ranking_text(users, current_user_id=3)

        self.assertLess(text.index("🥇 Same"), text.index("🥈 Same"))
        self.assertIn("🥉 Користувач (Ви) — 0 XP • ⭐ 1 • 🌱 Новачок", text)
        self.assertIn("👤 Ви: #3", text)

    def test_ranking_text_handles_empty_leaderboard(self) -> None:
        self.assertEqual(
            ranking_text([], current_user_id=42),
            "🏆 <b>Рейтинг PS-12</b>\n\nПоки що немає учасників.",
        )

    async def test_all_main_menu_buttons_work_through_production_dispatcher(self) -> None:
        database = Database(":memory:")
        await database.connect()

        class LocalSession(BaseSession):
            def __init__(self) -> None:
                super().__init__()
                self.calls = []

            async def make_request(self, bot, method, timeout=None):
                self.calls.append(method)
                return True

            async def stream_content(
                self,
                url,
                headers=None,
                timeout=30,
                chunk_size=65536,
                raise_for_status=True,
            ):
                if False:
                    yield b""

            async def close(self) -> None:
                return None

        session = LocalSession()
        bot = Bot(
            "123456:TEST",
            session=session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        dispatcher = build_dispatcher(
            database,
            Settings("test-token", 42, ":memory:"),
        )
        user = User(id=987654, is_bot=False, first_name="Live", last_name="Tester")
        texts = (
            "/start",
            "🎯 Почати квіз",
            "📚 Набори слів",
            "👤 Мій профіль",
            "🏆 Рейтинг",
        )
        expected_fragments = (
            "Вітаю",
            "Почати квіз",
            "Набори слів",
            "Рівень",
            "Рейтинг",
        )

        try:
            for update_id, text in enumerate(texts, start=1):
                payload = {
                    "update_id": update_id,
                    "message": {
                        "message_id": update_id,
                        "date": int(datetime.now(tz=timezone.utc).timestamp()),
                        "chat": {"id": user.id, "type": "private"},
                        "from": user.model_dump(by_alias=True),
                        "text": text,
                    },
                }
                before = len(session.calls)
                await dispatcher.feed_update(bot, Update.model_validate(payload))
                send_calls = [
                    call
                    for call in session.calls
                    if call.__api_method__ == "sendMessage"
                ]
                previous_send_calls = [
                    call
                    for call in session.calls[:before]
                    if call.__api_method__ == "sendMessage"
                ]
                self.assertEqual(
                    len(send_calls),
                    len(previous_send_calls) + 1,
                    f"{text!r} did not produce a Telegram response",
                )
                self.assertIn(expected_fragments[update_id - 1], send_calls[-1].text)
        finally:
            await bot.session.close()
            await database.close()