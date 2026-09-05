import unittest

from telegram_bot.handlers.menu import profile_text, ranking_text
from telegram_bot.handlers.quiz import (
    _format_question_text,
    _finish_keyboard,
    _length_keyboard,
    _mode_keyboard,
    _next_keyboard,
    _question_markup,
    _set_selection_keyboard,
)
from telegram_bot.keyboards import admin_menu_keyboard
from telegram_bot.quiz import (
    ENGLISH_UKRAINIAN_CHOICE,
    UKRAINIAN_ENGLISH_CHOICE,
)


def inline_labels(markup) -> list[str]:
    return [
        button.text
        for row in markup.inline_keyboard
        for button in row
        if button.text is not None
    ]


class UiCopyTests(unittest.TestCase):
    def test_profile_contains_compact_progress_and_all_stats(self) -> None:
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

        self.assertIn("⭐ Рівень 2 · 🌱 Новачок", text)
        self.assertIn("✨ 109 XP", text)
        progress_line = text.splitlines()[4]
        self.assertEqual(len(progress_line.split()[0]), 10)
        self.assertIn("↗️ До рівня 3: 141 XP", text)
        self.assertIn("🔥 Поточна серія: 3", text)
        self.assertIn("🏆 Рекорд: 5", text)
        self.assertIn("📚 Вивчено слів: 4", text)
        self.assertIn("🎯 Відповідей: 10", text)
        self.assertIn("✅ Правильних: 8", text)
        self.assertIn("📊 Точність: 80.0%", text)

    def test_ranking_shows_position_without_duplicate_out_of_top_ten_user(self) -> None:
        users = [
            {
                "telegram_id": user_id,
                "first_name": f"User {user_id}",
                "last_name": None,
                "username": None,
                "total_xp": (13 - user_id) * 10,
            }
            for user_id in range(1, 13)
        ]

        text = ranking_text(users, current_user_id=12)

        self.assertIn("🏆 <b>Рейтинг PS-12</b>", text)
        self.assertIn("👤 Ви: #12", text)
        self.assertIn("✨ 10 XP · ⭐ Рівень 1", text)
        self.assertIn("🌱 Новачок", text)
        self.assertNotIn("User 12", text)

    def test_ranking_uses_persisted_xp_and_shared_level_rank_helpers(self) -> None:
        text = ranking_text(
            [
                {
                    "telegram_id": 1,
                    "first_name": "Current",
                    "last_name": None,
                    "username": None,
                    "total_xp": 258,
                },
                {
                    "telegram_id": 2,
                    "first_name": "Top",
                    "last_name": None,
                    "username": None,
                    "total_xp": 298,
                },
            ],
            current_user_id=1,
        )

        self.assertLess(text.index("Top"), text.index("Current"))
        self.assertIn("🥇 Top — 298 XP • ⭐ 3 • 🌱 Новачок", text)
        self.assertIn("🥈 Current (Ви) — 258 XP • ⭐ 3 • 🌱 Новачок", text)
        self.assertIn("👤 Ви: #2", text)
        self.assertIn("✨ 258 XP · ⭐ Рівень 3", text)
        self.assertIn("🌱 Новачок", text)

    def test_quiz_and_admin_buttons_use_compact_labels(self) -> None:
        set_markup = _set_selection_keyboard(
            [{"id": 1, "name": "Basics", "word_count": 3}]
        )
        length_markup = _length_keyboard()
        mode_markup = _mode_keyboard()
        finish_markup = _finish_keyboard()
        admin_markup = admin_menu_keyboard()

        self.assertIn("🎲 Усі набори", inline_labels(set_markup))
        self.assertIn("🏠 Головне меню", inline_labels(set_markup))
        self.assertEqual(
            inline_labels(length_markup)[:4],
            ["5 питань", "10 питань", "15 питань", "20 питань"],
        )
        self.assertIn("❌ Скасувати", inline_labels(length_markup))
        self.assertEqual(
            inline_labels(mode_markup),
            [
                "🎲 Змішаний",
                "🇬🇧 → 🇺🇦 Тест",
                "🇺🇦 → 🇬🇧 Тест",
                "✍️ 🇬🇧 → 🇺🇦",
                "✍️ 🇺🇦 → 🇬🇧",
                "⬅️ Назад",
                "❌ Скасувати",
            ],
        )
        next_markup = _next_keyboard(0)
        question_markup = _question_markup(
            type("Question", (), {"options": ["answer"]})(),
            0,
            1,
        )
        self.assertIn("❌ Завершити", inline_labels(next_markup))
        self.assertIn("❌ Завершити", inline_labels(question_markup))
        self.assertNotIn("❌ Завершити квіз", inline_labels(next_markup))
        self.assertNotIn("❌ Завершити квіз", inline_labels(question_markup))
        self.assertEqual(
            [
                button.callback_data
                for row in next_markup.inline_keyboard
                for button in row
            ][-1],
            "quiz:cancel",
        )
        self.assertEqual(
            [
                button.callback_data
                for row in mode_markup.inline_keyboard
                for button in row
            ][:5],
            [
                "quiz:mode:mixed",
                "quiz:mode:english_ukrainian_choice",
                "quiz:mode:ukrainian_english_choice",
                "quiz:mode:english_ukrainian_text",
                "quiz:mode:ukrainian_english_text",
            ],
        )
        self.assertIn("🔄 Повторити", inline_labels(finish_markup))
        self.assertIn("👤 Профіль", inline_labels(finish_markup))
        self.assertIn("➕ Новий набір", inline_labels(admin_markup))

    def test_question_copy_is_compact_and_directional(self) -> None:
        text = _format_question_text(
            0,
            5,
            {"english": "wasp", "ukrainian": "оса"},
            UKRAINIAN_ENGLISH_CHOICE,
        )

        self.assertIn("🧠 <b>Питання 1/5</b>", text)
        self.assertIn("🇺🇦 Переклади англійською:", text)
        self.assertIn("<b>оса</b>", text)

        english_text = _format_question_text(
            0,
            5,
            {"english": "wasp", "ukrainian": "оса"},
            "english_ukrainian_choice",
        )
        self.assertIn("🇬🇧 Переклади українською:", english_text)