import unittest

from telegram_bot.achievements import (
    newly_unlocked_achievements,
    unlocked_achievements,
)
from telegram_bot.handlers.menu import profile_text, ranking_text
from telegram_bot.progress import rank_for_level, rank_for_xp


class AchievementTests(unittest.TestCase):
    def test_achievements_use_existing_stats_and_thresholds(self) -> None:
        user = {
            "total_xp": 500,
            "correct_answers": 1,
            "best_streak": 5,
        }

        self.assertEqual(
            unlocked_achievements(user, learned_words=25),
            [
                "⭐ 100 XP",
                "⭐ 500 XP",
                "🔥 Серія 5",
                "📚 10 вивчених слів",
                "📚 25 вивчених слів",
            ],
        )
        self.assertNotIn("⭐ 1000 XP", unlocked_achievements(user, 25))
        self.assertNotIn("🔥 Серія 10", unlocked_achievements(user, 25))
        self.assertNotIn("🔥 Серія 20", unlocked_achievements(user, 25))
        self.assertNotIn("📚 50 вивчених слів", unlocked_achievements(user, 25))
        self.assertNotIn("📚 100 вивчених слів", unlocked_achievements(user, 25))

    def test_new_achievements_are_not_reported_twice(self) -> None:
        before = {"total_xp": 90, "correct_answers": 1, "best_streak": 2}
        after = {"total_xp": 100, "correct_answers": 2, "best_streak": 3}

        self.assertEqual(
            newly_unlocked_achievements(before, 9, after, 10),
            ["⭐ 100 XP", "📚 10 вивчених слів"],
        )
        self.assertEqual(
            newly_unlocked_achievements(after, 10, after, 10),
            [],
        )

    def test_profile_shows_only_unlocked_achievements_compactly(self) -> None:
        text = profile_text(
            {
                "first_name": "Student",
                "last_name": None,
                "total_xp": 100,
                "correct_answers": 1,
                "wrong_answers": 0,
                "current_streak": 3,
                "best_streak": 3,
            },
            learned_words=10,
        )

        self.assertIn("🏅 Досягнення: 2/10", text)
        self.assertIn("⭐ 100 XP", text)
        self.assertIn("📚 10 вивчених слів", text)
        self.assertNotIn("⭐ 500 XP", text)
        self.assertNotIn("🔥 Серія 5", text)
        self.assertNotIn("📚 25 вивчених слів", text)

    def test_rank_boundaries_are_derived_from_level(self) -> None:
        expected = {
            1: ("🌱", "Новачок"),
            2: ("🌱", "Новачок"),
            3: ("📖", "Учень"),
            5: ("🔎", "Дослідник"),
            8: ("🎯", "Практик"),
            11: ("🧠", "Знавець"),
            16: ("🥇", "Експерт"),
            21: ("💎", "Майстер"),
            31: ("🔥", "Профі"),
            41: ("👑", "Еліта"),
            51: ("🏆", "Легенда"),
            100: ("🏆", "Легенда"),
        }
        for level, rank in expected.items():
            self.assertEqual(rank_for_level(level), rank)
        self.assertEqual(rank_for_xp(200), ("📖", "Учень"))

    def test_ranking_includes_level_and_rank(self) -> None:
        text = ranking_text(
            [
                {
                    "telegram_id": 1,
                    "first_name": "Student",
                    "last_name": None,
                    "username": None,
                    "total_xp": 200,
                }
            ],
            current_user_id=1,
        )

        self.assertIn(
            "1. Student (Ви) — 200 XP • ⭐ 3 • 📖 Учень",
            text,
        )