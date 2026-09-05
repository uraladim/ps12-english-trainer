import asyncio
import random
import unittest

from telegram_bot.handlers.quiz import (
    QuizStates,
    _finish_quiz,
    cancel_quiz,
    choose_quiz_mode,
    confirm_cancel_quiz,
    handle_choice_answer,
    handle_next_question,
    handle_restart_confirmation,
    handle_text_answer,
    prompt_quiz_restart,
    resume_cancelled_quiz,
)
from telegram_bot.handlers.quiz import _answer_feedback, _show_next_question
from telegram_bot.handlers.menu import profile_text
from telegram_bot.database import Database
from telegram_bot.progress import (
    MAX_LEVEL,
    level_for_xp,
    level_progress_bar,
    level_progress_label,
    level_progress_percent,
    rank_for_level,
    streak_milestone_message,
    threshold_for_level,
    xp_to_next_level,
)
from telegram_bot.quiz import (
    ENGLISH_UKRAINIAN_CHOICE,
    ENGLISH_UKRAINIAN_TEXT,
    MIXED,
    UKRAINIAN_ENGLISH_CHOICE,
    UKRAINIAN_ENGLISH_TEXT,
    answer_variants,
    build_question,
    evaluate_text_answer,
    split_alternatives,
)


def word(
    word_id: int,
    english: str,
    ukrainian: str,
    set_id: int = 1,
) -> dict[str, object]:
    return {
        "id": word_id,
        "set_id": set_id,
        "english": english,
        "ukrainian": ukrainian,
        "accepted_english": english.casefold(),
        "accepted_ukrainian": ukrainian.casefold(),
    }


class QuizEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.words = [
            word(1, "humid", "вологий"),
            word(2, "cold", "холодний"),
            word(3, "dry", "сухий"),
            word(4, "warm", "теплий"),
        ]

    def test_english_to_ukrainian_multiple_choice(self) -> None:
        question = build_question(
            self.words[0],
            ENGLISH_UKRAINIAN_CHOICE,
            self.words,
            rng=random.Random(4),
        )

        self.assertIn("humid", question.prompt)
        self.assertEqual(question.correct_answer, "вологий")
        self.assertEqual(len(question.options), 4)
        self.assertIn("вологий", question.options)

    def test_ukrainian_to_english_multiple_choice(self) -> None:
        question = build_question(
            self.words[0],
            UKRAINIAN_ENGLISH_CHOICE,
            self.words,
            rng=random.Random(4),
        )

        self.assertIn("вологий", question.prompt)
        self.assertEqual(question.correct_answer, "humid")
        self.assertEqual(len(question.options), 4)
        self.assertIn("humid", question.options)

    def test_text_directions_and_mixed_mode(self) -> None:
        english_question = build_question(
            self.words[0], ENGLISH_UKRAINIAN_TEXT, self.words, rng=random.Random(1)
        )
        ukrainian_question = build_question(
            self.words[0], UKRAINIAN_ENGLISH_TEXT, self.words, rng=random.Random(1)
        )
        mixed_question = build_question(
            self.words[0], MIXED, self.words, rng=random.Random(1)
        )

        self.assertIn("Переклади українською", english_question.prompt)
        self.assertTrue(english_question.is_text_answer)
        self.assertIn("Переклади англійською", ukrainian_question.prompt)
        self.assertTrue(ukrainian_question.is_text_answer)
        self.assertIn(mixed_question.mode, {
            ENGLISH_UKRAINIAN_CHOICE,
            UKRAINIAN_ENGLISH_CHOICE,
            ENGLISH_UKRAINIAN_TEXT,
            UKRAINIAN_ENGLISH_TEXT,
        })

    def test_multiple_choice_order_is_shuffled(self) -> None:
        orders = {
            tuple(
                build_question(
                    self.words[0],
                    ENGLISH_UKRAINIAN_CHOICE,
                    self.words,
                    rng=random.Random(seed),
                ).options
            )
            for seed in range(8)
        }
        self.assertGreater(len(orders), 1)

    def test_alternatives_keep_shared_phrase_suffix(self) -> None:
        self.assertEqual(
            split_alternatives("beautiful/lovely/gorgeous weather"),
            ["beautiful weather", "lovely weather", "gorgeous weather"],
        )
        self.assertEqual(
            split_alternatives("гарна/чудова/прекрасна погода"),
            ["гарна погода", "чудова погода", "прекрасна погода"],
        )
        self.assertIn("hot", answer_variants("hot/warm"))
        self.assertIn("warm", answer_variants("hot/warm"))
        self.assertIn("wet", answer_variants("wet/dry"))
        self.assertIn("dry", answer_variants("wet/dry"))
        self.assertEqual(
            split_alternatives("It's cloudy/sunny/windy."),
            ["It's cloudy", "It's sunny", "It's windy."],
        )
        self.assertEqual(
            split_alternatives("It's foggy/rainy/stormy."),
            ["It's foggy", "It's rainy", "It's stormy."],
        )
        self.assertEqual(
            split_alternatives("temperature above/below zero"),
            ["temperature above zero", "temperature below zero"],
        )
        self.assertEqual(
            split_alternatives("frost/ground frost"),
            ["frost", "ground frost"],
        )
        cloudy = answer_variants("It's cloudy/sunny/windy.")
        self.assertIn("it's cloudy", cloudy)
        self.assertIn("it's sunny", cloudy)
        self.assertIn("it's windy", cloudy)
        self.assertNotIn("cloudy", cloudy)
        self.assertNotIn("it's", cloudy)

    def test_exact_near_and_wrong_spelling(self) -> None:
        self.assertEqual(evaluate_text_answer("humid", "humid").result, "correct")
        self.assertEqual(evaluate_text_answer("  HUMID.  ", "humid").result, "correct")
        self.assertEqual(
            evaluate_text_answer("it’s cloudy", "It's cloudy/sunny/windy.").result,
            "correct",
        )
        self.assertEqual(evaluate_text_answer("G", "snow").result, "wrong")
        self.assertEqual(evaluate_text_answer("", "snow").result, "wrong")
        near = evaluate_text_answer("humed", "humid")
        self.assertEqual(near.result, "almost")
        self.assertEqual(near.distance, 1)
        self.assertEqual(evaluate_text_answer("banana", "humid").result, "wrong")

    def test_small_set_uses_available_number_of_choices(self) -> None:
        question = build_question(
            word(1, "only", "лише"),
            ENGLISH_UKRAINIAN_CHOICE,
            [word(1, "only", "лише")],
            rng=random.Random(2),
        )

        self.assertEqual(question.options, ["лише"])


class ProgressTests(unittest.TestCase):
    def test_level_boundaries_use_deterministic_progressive_thresholds(self) -> None:
        self.assertEqual(threshold_for_level(1), 0)
        self.assertEqual(threshold_for_level(2), 100)
        self.assertEqual(threshold_for_level(3), 250)
        self.assertEqual(threshold_for_level(4), 450)
        self.assertEqual(threshold_for_level(5), 700)
        self.assertEqual(threshold_for_level(10), 2700)
        self.assertEqual(threshold_for_level(20), 13200)
        self.assertEqual(threshold_for_level(30), 33700)
        self.assertEqual(threshold_for_level(40), 64200)
        self.assertEqual(threshold_for_level(50), 105000)
        self.assertEqual(level_for_xp(0), 1)
        self.assertEqual(level_for_xp(100), 2)
        self.assertEqual(level_for_xp(249), 2)
        self.assertEqual(level_for_xp(250), 3)
        self.assertEqual(level_for_xp(105000), MAX_LEVEL)
        self.assertEqual(level_for_xp(250000), MAX_LEVEL)

        self.assertEqual(xp_to_next_level(0), 100)
        self.assertEqual(xp_to_next_level(212), 38)
        self.assertEqual(xp_to_next_level(249), 1)
        self.assertEqual(xp_to_next_level(250), 200)
        self.assertEqual(xp_to_next_level(105000), 0)
        self.assertEqual(xp_to_next_level(250000), 0)

    def test_rank_boundaries_follow_the_new_level_ranges(self) -> None:
        expected = {
            1: ("🌱", "Новачок"),
            4: ("🌱", "Новачок"),
            5: ("📖", "Учень"),
            9: ("📖", "Учень"),
            10: ("✏️", "Практик"),
            15: ("🧠", "Знавець"),
            20: ("🎓", "Експерт"),
            30: ("💎", "Майстер"),
            40: ("👑", "Профі"),
            49: ("👑", "Профі"),
            50: ("🏆", "Легенда"),
            51: ("🏆", "Легенда"),
        }
        for level, rank in expected.items():
            self.assertEqual(rank_for_level(level), rank)

    def test_progress_uses_real_interval_and_max_level_label(self) -> None:
        for total_xp, expected_percent in (
            (0, 0),
            (99, 99),
            (100, 0),
            (175, 50),
            (212, 74),
            (249, 99),
            (250, 0),
            (105000, 100),
            (105001, 100),
        ):
            self.assertEqual(level_progress_percent(total_xp), expected_percent)
            bar = level_progress_bar(total_xp)
            self.assertEqual(len(bar), 10)
            self.assertEqual(bar.count("█") + bar.count("░"), 10)
        self.assertEqual(level_progress_label(212), "↗️ До рівня 3: 38 XP")
        self.assertEqual(level_progress_label(105000), "🏆 Максимальний рівень!")
        for total_xp in (258, 298):
            self.assertEqual(level_for_xp(total_xp), 3)
            self.assertEqual(rank_for_level(level_for_xp(total_xp)), ("🌱", "Новачок"))

    def test_profile_shows_persisted_progress_without_fabrication(self) -> None:
        text = profile_text(
            {
                "first_name": "Student",
                "last_name": None,
                "total_xp": 109,
                "correct_answers": 8,
                "wrong_answers": 2,
                "current_streak": 3,
                "best_streak": 5,
            },
            learned_words=4,
        )

        self.assertIn("👤 <b>Student</b>", text)
        self.assertIn("⭐ Рівень 2 · 🌱 Новачок", text)
        self.assertIn("✨ 109 XP", text)
        self.assertIn("До рівня 3: 141 XP", text)
        self.assertIn("🔥 Поточна серія: 3", text)
        self.assertIn("🏆 Рекорд: 5", text)
        self.assertIn("📚 Вивчено слів: 4", text)
        self.assertIn("🎯 Відповідей: 10", text)
        self.assertIn("✅ Правильних: 8", text)
        self.assertIn("📊 Точність: 80.0%", text)

    def test_streak_milestone_feedback_messages(self) -> None:
        self.assertEqual(streak_milestone_message(3), "🔥 Серія: 3!")
        self.assertEqual(
            streak_milestone_message(5),
            "🔥 Серія: 5!\nЧудовий темп 👏",
        )
        self.assertEqual(
            streak_milestone_message(10),
            "🔥 Серія: 10!\nОце вже серйозно 🚀",
        )
        self.assertEqual(
            streak_milestone_message(20),
            "🔥 Серія: 20!\nВражаюча стабільність 💪",
        )
        self.assertIsNone(streak_milestone_message(4))
        self.assertIsNone(streak_milestone_message(15))


class FakeState:
    def __init__(self, data: dict[str, object]) -> None:
        self.data = data
        self.state = None

    async def get_data(self) -> dict[str, object]:
        return dict(self.data)

    async def get_state(self) -> object:
        return self.state

    async def update_data(self, **values: object) -> None:
        self.data.update(values)

    async def set_state(self, state: object) -> None:
        self.state = state

    async def clear(self) -> None:
        self.data.clear()
        self.state = None


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeMessage:
    def __init__(self) -> None:
        self.edits: list[tuple[str, object | None]] = []
        self.responses: list[tuple[str, object | None]] = []
        self.text: str | None = None
        self.from_user: FakeUser | None = None

    async def edit_text(self, text: str, reply_markup: object | None = None) -> None:
        self.edits.append((text, reply_markup))

    async def answer(self, text: str, reply_markup: object | None = None) -> None:
        self.responses.append((text, reply_markup))


class FakeCallback:
    def __init__(self, data: str, user_id: int = 1001) -> None:
        self.data = data
        self.from_user = FakeUser(user_id)
        self.message = FakeMessage()
        self.answers: list[tuple[str, bool]] = []

    async def answer(
        self,
        text: str = "",
        show_alert: bool = False,
        reply_markup: object | None = None,
    ) -> None:
        self.answers.append((text, show_alert))


class FakeBot:
    def __init__(self) -> None:
        self.edits: list[tuple[int, int, str, object | None]] = []
        self.markup_removals: list[tuple[int, int]] = []

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: object | None = None,
    ) -> None:
        self.edits.append((chat_id, message_id, text, reply_markup))

    async def edit_message_reply_markup(
        self,
        chat_id: int,
        message_id: int,
        reply_markup: object | None = None,
    ) -> None:
        self.markup_removals.append((chat_id, message_id))


class QuizSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database(":memory:")
        await self.database.connect()
        await self.database.upsert_user(1001, "student", "Student", None)
        set_id = await self.database.create_word_set(
            "Quiz", "", 1001, [("humid", "вологий", "humid", "вологий")]
        )
        self.word_id = int((await self.database.get_words(set_id, 1, 0))[0]["id"])

    async def asyncTearDown(self) -> None:
        await self.database.close()

    async def _answer_current_text_question(
        self,
        answer: str,
        expected: str = "humid",
        session_streak: int = 0,
        session_best_streak: int = 0,
    ) -> tuple[FakeState, FakeMessage, dict[str, object]]:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_correct": expected,
                "current_expected_value": expected,
                "current_accepted_value": expected,
                "total_questions": 2,
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": session_streak,
                "session_best_streak": session_best_streak,
                "session_xp": 0,
                "session_earned_xp": 0,
                "session_lost_xp": 0,
            }
        )
        state.state = QuizStates.answering_text.state
        message = FakeMessage()
        message.text = answer
        message.from_user = FakeUser(1001)
        await handle_text_answer(message, state, self.database, FakeBot())
        return state, message, await state.get_data()

    async def test_duplicate_answer_callback_is_rejected(self) -> None:
        state = FakeState(
            {
                "current_status": "answered",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
            }
        )
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)

        self.assertTrue(callback.answers[0][1])
        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 0)

    async def test_duplicate_real_answer_callback_updates_stats_once(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
                "current_expected_value": "вологий",
                "current_accepted_value": "вологий",
                "current_correct": "вологий",
                "total_questions": 1,
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": 0,
                "session_best_streak": 0,
            }
        )
        state.state = QuizStates.answering_choice.state
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)
        await handle_choice_answer(callback, state, self.database)

        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 1)
        self.assertEqual(user["wrong_answers"], 0)
        self.assertEqual(user["total_xp"], 10)
        self.assertEqual(user["current_streak"], 1)
        self.assertEqual(user["best_streak"], 1)
        self.assertTrue(callback.answers[-1][1])

    async def test_concurrent_duplicate_answer_callbacks_update_stats_once(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
                "current_expected_value": "вологий",
                "current_accepted_value": "вологий",
                "current_correct": "вологий",
                "total_questions": 1,
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": 0,
                "session_best_streak": 0,
            }
        )
        state.state = QuizStates.answering_choice.state
        callbacks = [
            FakeCallback(f"quiz:answer:0:{self.word_id}:0"),
            FakeCallback(f"quiz:answer:0:{self.word_id}:0"),
        ]

        await asyncio.gather(
            *(handle_choice_answer(callback, state, self.database) for callback in callbacks)
        )

        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 1)
        self.assertEqual(user["total_xp"], 10)

    async def test_stale_old_question_callback_is_ignored_and_answered(self) -> None:
        await self.database.record_answer(1001, self.word_id, correct=True)
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 1,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
            }
        )
        state.state = QuizStates.answering_choice.state
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)

        self.assertTrue(callback.answers[0][1])
        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 1)
        self.assertEqual(user["total_xp"], 10)
        self.assertEqual(user["current_streak"], 1)
        self.assertEqual(user["best_streak"], 1)

    async def test_choice_callback_cannot_answer_typed_question(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
            }
        )
        state.state = QuizStates.answering_text.state
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)

        self.assertEqual(await state.get_state(), QuizStates.answering_text.state)
        self.assertTrue(callback.answers[0][1])
        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 0)
        self.assertEqual(user["wrong_answers"], 0)
        self.assertEqual(user["total_xp"], 0)
        self.assertEqual(user["current_streak"], 0)
        self.assertEqual(user["best_streak"], 0)

    async def test_deleted_word_during_active_quiz_is_skipped_without_stats(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "selected_word_ids": [self.word_id],
                "option_words": await self.database.get_quiz_words(),
                "quiz_mode": ENGLISH_UKRAINIAN_CHOICE,
                "current_options": ["вологий"],
                "current_expected_value": "вологий",
                "current_accepted_value": "вологий",
                "current_correct": "вологий",
                "total_questions": 1,
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": 0,
                "session_best_streak": 0,
                "last_mode": ENGLISH_UKRAINIAN_CHOICE,
                "last_length": 1,
            }
        )
        state.state = QuizStates.answering_choice.state
        await self.database.delete_word(self.word_id)
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)

        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 0)
        self.assertEqual(user["wrong_answers"], 0)
        self.assertEqual(user["total_xp"], 0)
        self.assertEqual(await state.get_state(), QuizStates.finished.state)
        self.assertTrue(callback.answers)

    async def test_correct_answer_waits_for_next(self) -> None:
        state, message, data = await self._answer_current_text_question("humid")

        self.assertEqual(await state.get_state(), QuizStates.waiting_next.state)
        self.assertEqual(
            message.responses[0][0],
            "✅ <b>Правильно!</b>\n"
            "✨ +10 XP\n"
            "🔥 Серія: <b>1</b>\n\n"
            "➡️ Натисніть кнопку, щоб продовжити.",
        )
        self.assertEqual(data["correct"], 1)
        self.assertEqual(data["current_question_index"], 0)
        self.assertEqual((await self.database.get_user(1001))["total_xp"], 10)
        self.assertEqual(data["session_earned_xp"], 10)
        self.assertEqual(data["session_lost_xp"], 0)
        self.assertEqual(data["session_xp"], 10)

    async def test_wrong_answer_waits_for_next(self) -> None:
        state, message, data = await self._answer_current_text_question("banana")

        self.assertEqual(await state.get_state(), QuizStates.waiting_next.state)
        self.assertEqual(
            message.responses[0][0],
            "❌ <b>Неправильно</b>\n\n"
            "Твоя відповідь:\n<code>banana</code>\n\n"
            "Правильно:\n<b>humid</b>\n\n"
            "💔 −3 XP\n"
            "🔥 Серію втрачено\n\n"
            "➡️ Натисніть кнопку, щоб продовжити.",
        )
        self.assertEqual(data["wrong"], 1)
        self.assertEqual(data["current_question_index"], 0)
        self.assertEqual((await self.database.get_user(1001))["total_xp"], 0)
        self.assertEqual(data["session_earned_xp"], 0)
        self.assertEqual(data["session_lost_xp"], 3)
        self.assertEqual(data["session_xp"], -3)

    async def test_almost_correct_answer_waits_for_next(self) -> None:
        state, message, data = await self._answer_current_text_question("humed")

        self.assertEqual(await state.get_state(), QuizStates.waiting_next.state)
        self.assertEqual(
            message.responses[0][0],
            "🟡 <b>Майже правильно</b>\n\n"
            "Твоя відповідь:\n<code>humed</code>\n\n"
            "Правильно:\n<b>humid</b>\n\n"
            "Помилка в написанні: <b>1 літера</b>\n"
            "\n✨ +5 XP\n"
            "🔥 Серія: <b>0</b>\n\n"
            "➡️ Натисніть кнопку, щоб продовжити.",
        )
        self.assertEqual(data["almost_correct"], 1)
        self.assertEqual(data["current_question_index"], 0)
        self.assertEqual((await self.database.get_user(1001))["total_xp"], 5)
        self.assertEqual(data["session_earned_xp"], 5)
        self.assertEqual(data["session_lost_xp"], 0)
        self.assertEqual(data["session_xp"], 5)

    async def test_wrong_answer_penalty_cannot_lower_xp_below_zero(self) -> None:
        _, message, data = await self._answer_current_text_question("banana")

        self.assertIn("💔 −3 XP", message.responses[0][0])
        self.assertEqual((await self.database.get_user(1001))["total_xp"], 0)
        self.assertEqual(data["session_lost_xp"], 3)

    async def test_duplicate_wrong_answer_cannot_subtract_xp_twice(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["banana"],
                "current_expected_value": "вологий",
                "current_accepted_value": "вологий",
                "current_correct": "вологий",
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": 2,
                "session_best_streak": 2,
            }
        )
        state.state = QuizStates.answering_choice.state
        callback = FakeCallback(f"quiz:answer:0:{self.word_id}:0")

        await handle_choice_answer(callback, state, self.database)
        await handle_choice_answer(callback, state, self.database)

        user = await self.database.get_user(1001)
        data = await state.get_data()
        self.assertEqual(user["total_xp"], 0)
        self.assertEqual(user["wrong_answers"], 1)
        self.assertEqual(data["session_lost_xp"], 3)
        self.assertTrue(callback.answers[-1][1])

    async def test_repeated_typed_answer_cannot_award_xp_twice(self) -> None:
        state, message, _ = await self._answer_current_text_question("humid")

        await handle_text_answer(message, state, self.database, FakeBot())

        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 1)
        self.assertEqual(user["total_xp"], 10)
        self.assertEqual(user["current_streak"], 1)
        self.assertEqual(user["best_streak"], 1)
        self.assertEqual(await state.get_state(), QuizStates.waiting_next.state)

    async def test_level_up_message_is_shown_once_when_crossing_boundary(self) -> None:
        for _ in range(9):
            await self.database.record_answer(1001, self.word_id, correct=True)

        state, message, _ = await self._answer_current_text_question("humid")
        feedback = message.responses[0][0]

        self.assertIn("🎉 <b>НОВИЙ РІВЕНЬ!</b>", feedback)
        self.assertIn("⭐ Рівень <b>2</b>", feedback)
        self.assertIn("✨ 100 XP подолано!", feedback)
        self.assertIn("🚀 Наступна ціль — Рівень 3", feedback)
        self.assertNotIn("Новий ранг:", feedback)
        self.assertNotIn("🎖 <b>НОВИЙ РАНГ!</b>", feedback)
        self.assertIn("🏅 Нове досягнення: ⭐ 100 XP", feedback)

        await handle_text_answer(message, state, self.database, FakeBot())
        self.assertEqual(
            (await self.database.get_user(1001))["total_xp"],
            100,
        )

    async def test_level_and_rank_up_notifications_are_shown_once(self) -> None:
        await self.database.connection.execute(
            """
            UPDATE users
            SET total_xp = 690, correct_answers = 19,
                current_streak = 0, best_streak = 0
            WHERE telegram_id = 1001
            """
        )
        await self.database.connection.commit()

        state, message, _ = await self._answer_current_text_question("humid")
        feedback = message.responses[0][0]

        self.assertEqual(feedback.count("🎉 <b>НОВИЙ РІВЕНЬ!</b>"), 1)
        self.assertEqual(feedback.count("Новий ранг:"), 1)
        self.assertEqual(feedback.count("🎉 <b>НОВИЙ РІВЕНЬ!</b>"), 1)
        self.assertNotIn("🎖 <b>НОВИЙ РАНГ!</b>", feedback)
        self.assertIn("⭐ Рівень <b>5</b>", feedback)
        self.assertIn("📖 Новий ранг: Учень", feedback)
        self.assertIn("✨ 700 XP подолано!", feedback)
        self.assertIn("🚀 Наступна ціль — Рівень 6", feedback)

    async def test_streak_milestone_is_appended_only_at_three(self) -> None:
        state, message, _ = await self._answer_current_text_question(
            "humid",
            session_streak=2,
            session_best_streak=2,
        )
        feedback = message.responses[0][0]

        self.assertIn("\n\n🔥 Серія: 3!", feedback)

    async def test_streak_achievement_does_not_duplicate_milestone_feedback(self) -> None:
        for _ in range(4):
            await self.database.record_answer(1001, self.word_id, correct=True)

        state, message, _ = await self._answer_current_text_question(
            "humid",
            session_streak=4,
            session_best_streak=4,
        )
        feedback = message.responses[0][0]

        self.assertEqual(feedback.count("🔥 Серія: 5!"), 1)
        self.assertNotIn("🏅 Нове досягнення: 🔥 Серія 5", feedback)

    async def test_almost_correct_keeps_session_streak(self) -> None:
        await self.database.record_answer(1001, self.word_id, correct=True)
        await self.database.record_answer(1001, self.word_id, correct=True)
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_correct": "humid",
                "current_expected_value": "humid",
                "current_accepted_value": "humid",
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "session_streak": 2,
                "session_best_streak": 2,
                "session_xp": 0,
            }
        )
        state.state = QuizStates.answering_text.state
        message = FakeMessage()
        message.text = "humed"
        message.from_user = FakeUser(1001)

        await handle_text_answer(message, state, self.database, FakeBot())

        data = await state.get_data()
        user = await self.database.get_user(1001)
        self.assertEqual(data["session_streak"], 2)
        self.assertEqual(data["session_best_streak"], 2)
        self.assertEqual(user["current_streak"], 2)

    async def test_next_callback_is_the_only_advance(self) -> None:
        state, _, _ = await self._answer_current_text_question("humid")
        state.data.update(
            {
                "selected_word_ids": [self.word_id, self.word_id],
                "option_words": await self.database.get_quiz_words(),
                "quiz_mode": ENGLISH_UKRAINIAN_TEXT,
            }
        )
        callback = FakeCallback("quiz:next:0")

        await handle_next_question(callback, state, self.database)

        self.assertEqual(await state.get_state(), QuizStates.answering_text.state)
        self.assertEqual((await state.get_data())["question_index"], 1)
        self.assertTrue(callback.answers)

    async def test_finish_screen_uses_correct_accuracy(self) -> None:
        state = FakeState(
            {
                "correct": 8,
                "wrong": 1,
                "almost_correct": 1,
                "last_set_id": 1,
                "last_mode": MIXED,
                "last_length": 10,
                "session_best_streak": 2,
                "session_xp": 32,
                "session_earned_xp": 35,
                "session_lost_xp": 3,
                "session_start_xp": 210,
                "total_xp": 242,
            }
        )
        target = FakeMessage()
        target.from_user = FakeUser(1001)

        await _finish_quiz(target, state)

        self.assertIn("Точність: <b>80%</b>", target.responses[0][0])
        self.assertIn(
            "🔥 Серія: <b>2</b>",
            target.responses[0][0],
        )
        self.assertIn("✅ Правильних: <b>8/10</b>", target.responses[0][0])
        self.assertIn("✨ Зароблено: <b>+35 XP</b>", target.responses[0][0])
        self.assertIn("💔 Втрачено: <b>−3 XP</b>", target.responses[0][0])
        self.assertIn("⚡ Результат: <b>+32 XP</b>", target.responses[0][0])
        self.assertIn("⭐ Рівень <b>2</b>", target.responses[0][0])
        self.assertIn("🌱 Новачок", target.responses[0][0])
        self.assertIn("✨ 242 XP", target.responses[0][0])
        self.assertIn("█████████░ 94%", target.responses[0][0])
        self.assertIn("До рівня 3: <b>8 XP</b>", target.responses[0][0])
        finish_labels = [
            button.text
            for row in target.responses[0][1].inline_keyboard
            for button in row
        ]
        self.assertEqual(
            finish_labels,
            [
                "🔄 Повторити",
                "🎯 Новий квіз",
                "👤 Профіль",
                "📚 Набори",
                "🏆 Рейтинг",
                "🏠 Головне меню",
            ],
        )
        self.assertEqual(state.state, QuizStates.finished)

    async def test_five_question_mixed_session_uses_real_database_updates(self) -> None:
        set_id = await self.database.create_word_set(
            "Five words",
            "",
            1001,
            [
                ("humid", "вологий", "humid", "вологий"),
                ("cold", "холодний", "cold", "холодний"),
                ("dry", "сухий", "dry", "сухий"),
                ("warm", "теплий", "warm", "теплий"),
                ("mild", "помірний", "mild", "помірний"),
            ],
        )
        words = await self.database.get_quiz_words(set_id)
        state = FakeState(
            {
                "quiz_set_id": set_id,
                "quiz_mode": MIXED,
                "quiz_length": 5,
                "total_questions": 5,
                "selected_word_ids": [int(item["id"]) for item in words],
                "option_words": words,
                "question_index": 0,
                "correct": 0,
                "wrong": 0,
                "almost_correct": 0,
                "last_set_id": set_id,
                "last_mode": MIXED,
                "last_length": 5,
            }
        )
        target = FakeMessage()
        target.from_user = FakeUser(1001)

        for index in range(5):
            await _show_next_question(target, state, self.database)
            current = await state.get_data()
            await _answer_feedback(
                target,
                state,
                self.database,
                "correct",
                str(current["current_correct"]),
            )
            if index < 4:
                current = await state.get_data()
                await state.update_data(question_index=index + 1)
                await _show_next_question(target, state, self.database)

        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 5)
        self.assertEqual(user["wrong_answers"], 0)
        self.assertEqual((await state.get_data())["correct"], 5)

    async def test_all_mode_selection_callbacks_store_mode_and_start_question(self) -> None:
        set_id = await self.database.create_word_set(
            "Modes",
            "",
            1001,
            [
                ("humid", "вологий", "humid", "вологий"),
                ("cold", "холодний", "cold", "холодний"),
                ("dry", "сухий", "dry", "сухий"),
                ("warm", "теплий", "warm", "теплий"),
                ("mild", "помірний", "mild", "помірний"),
            ],
        )
        modes = (
            "mixed",
            "english_ukrainian_choice",
            "ukrainian_english_choice",
            "english_ukrainian_text",
            "ukrainian_english_text",
        )
        for mode in modes:
            state = FakeState({"quiz_set_id": set_id, "quiz_length": 5})
            state.state = QuizStates.choosing_mode.state
            callback = FakeCallback(f"quiz:mode:{mode}")

            await choose_quiz_mode(callback, state, self.database)

            data = await state.get_data()
            self.assertEqual(data["quiz_mode"], mode)
            self.assertEqual(data["question_index"], 0)
            self.assertEqual(data["total_questions"], 5)
            self.assertIn(
                state.state,
                {QuizStates.answering_choice, QuizStates.answering_text},
            )
            self.assertTrue(callback.answers)

    async def test_cancel_during_quiz_setup_clears_without_active_quiz_confirmation(
        self,
    ) -> None:
        for setup_state in (
            QuizStates.choosing_set,
            QuizStates.choosing_length,
            QuizStates.choosing_mode,
        ):
            state = FakeState({"quiz_length": 5})
            state.state = setup_state.state
            callback = FakeCallback("quiz:cancel")

            await cancel_quiz(callback, state)

            self.assertIsNone(await state.get_state())
            self.assertFalse(callback.answers[-1][1])

    async def test_cancel_during_real_quiz_still_requires_confirmation(self) -> None:
        state = FakeState({"current_status": "awaiting"})
        state.state = QuizStates.answering_text.state
        callback = FakeCallback("quiz:cancel")

        await cancel_quiz(callback, state)

        self.assertEqual(
            await state.get_state(),
            QuizStates.cancel_confirmation.state,
        )
        self.assertIn("Завершити поточний квіз?", callback.message.edits[0][0])
        self.assertTrue(callback.answers)

    async def test_cancel_during_quiz_requires_confirmation_then_clears(self) -> None:
        state = FakeState({"current_status": "answered"})
        state.state = QuizStates.waiting_next.state
        callback = FakeCallback("quiz:cancel")

        await cancel_quiz(callback, state)
        self.assertEqual(
            await state.get_state(),
            QuizStates.cancel_confirmation.state,
        )

        confirm = FakeCallback("quiz:cancel:confirm")
        await confirm_cancel_quiz(confirm, state)

        self.assertIsNone(await state.get_state())
        self.assertTrue(confirm.answers)

    async def test_restart_confirmation_does_not_start_two_questions(self) -> None:
        state = FakeState({"current_status": "awaiting"})
        state.state = QuizStates.answering_text.state
        message = FakeMessage()
        message.from_user = FakeUser(1001)

        await prompt_quiz_restart(message, state)
        self.assertEqual(
            await state.get_state(),
            QuizStates.restart_confirmation.state,
        )
        self.assertEqual(len(message.responses), 1)

        continue_callback = FakeCallback("quiz:restart:continue")
        await handle_restart_confirmation(
            continue_callback,
            state,
            self.database,
            FakeBot(),
        )

        self.assertEqual(await state.get_state(), QuizStates.answering_text.state)
        self.assertEqual(len(continue_callback.message.responses), 0)
        self.assertTrue(continue_callback.answers)

    async def test_restart_new_rejects_old_answer_callbacks(self) -> None:
        state = FakeState(
            {
                "current_status": "awaiting",
                "current_question_index": 0,
                "current_word_id": self.word_id,
                "current_options": ["вологий"],
            }
        )
        state.state = QuizStates.answering_choice.state
        message = FakeMessage()
        await prompt_quiz_restart(message, state)
        restart = FakeCallback("quiz:restart:new")

        await handle_restart_confirmation(restart, state, self.database, FakeBot())
        old_answer = FakeCallback(f"quiz:answer:0:{self.word_id}:0")
        await handle_choice_answer(old_answer, state, self.database)

        self.assertEqual(await state.get_state(), QuizStates.choosing_set.state)
        self.assertTrue(old_answer.answers[0][1])