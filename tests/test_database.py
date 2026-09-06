import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from telegram_bot.database import Database


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database(":memory:")
        await self.database.connect()

    async def asyncTearDown(self) -> None:
        await self.database.close()

    async def test_persistent_database_path_creates_missing_parent_directories(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "mounted" / "persistent" / "quiz.db"
            database = Database(str(path))
            await database.connect()
            await database.close()

            self.assertTrue(path.is_file())

    async def test_user_registration_and_word_set_import_persist(self) -> None:
        await self.database.upsert_user(
            telegram_id=1001,
            username="student",
            first_name="Test",
            last_name="Student",
        )
        set_id = await self.database.create_word_set(
            name="Climate and the weather",
            description="",
            created_by=1001,
            entries=[
                ("climate", "клімат", "climate", "клімат"),
                ("cold", "холодний", "cold", "холодний"),
            ],
        )

        word_set = await self.database.get_word_set(set_id)
        self.assertIsNotNone(word_set)
        self.assertEqual(word_set["word_count"], 2)
        self.assertEqual((await self.database.get_user(1001))["username"], "student")

        inserted, duplicates = await self.database.add_words(
            set_id,
            [
                ("cold", "холодний", "cold", "холодний"),
                ("mild", "м'який, помірний", "mild", "м'який, помірний"),
            ],
        )
        self.assertEqual(inserted, 1)
        self.assertEqual(duplicates, 1)
        self.assertEqual(await self.database.count_words(set_id), 3)

    async def test_ranking_orders_xp_and_ties_deterministically(self) -> None:
        await self.database.upsert_user(3, None, "Top", None)
        await self.database.upsert_user(2, None, "Same", None)
        await self.database.upsert_user(1, None, "Same", None)
        await self.database.connection.execute(
            "UPDATE users SET total_xp = 100 WHERE telegram_id IN (1, 2)"
        )
        await self.database.connection.execute(
            "UPDATE users SET total_xp = 200 WHERE telegram_id = 3"
        )
        await self.database.connection.commit()

        ranking = await self.database.get_ranking()

        self.assertEqual(
            [user["telegram_id"] for user in ranking],
            [3, 1, 2],
        )

    async def test_delete_set_cascades_to_words(self) -> None:
        set_id = await self.database.create_word_set(
            name="Temporary",
            description="",
            created_by=1001,
            entries=[("one", "один", "one", "один")],
        )

        self.assertTrue(await self.database.delete_word_set(set_id))
        self.assertEqual(await self.database.count_words(set_id), 0)
        self.assertIsNone(await self.database.get_word_set(set_id))

    async def test_streaks_and_word_stats_update_for_correct_and_wrong_answers(self) -> None:
        await self.database.upsert_user(
            telegram_id=1001,
            username=None,
            first_name="Test",
            last_name=None,
        )
        set_id = await self.database.create_word_set(
            name="Streaks",
            description="",
            created_by=1001,
            entries=[("humid", "вологий", "humid", "вологий")],
        )
        word_id = int((await self.database.get_words(set_id, 1, 0))[0]["id"])

        await self.database.record_answer(1001, word_id, correct=True)
        await self.database.record_answer(1001, word_id, correct=True)
        user = await self.database.get_user(1001)
        self.assertEqual(user["correct_answers"], 2)
        self.assertEqual(user["current_streak"], 2)
        self.assertEqual(user["best_streak"], 2)
        self.assertEqual(user["total_xp"], 20)

        await self.database.record_answer(1001, word_id, correct=False)
        user = await self.database.get_user(1001)
        self.assertEqual(user["wrong_answers"], 1)
        self.assertEqual(user["current_streak"], 0)
        self.assertEqual(user["best_streak"], 2)
        self.assertEqual(user["total_xp"], 17)
        self.assertEqual(await self.database.count_learned_words(1001), 1)

        async with self.database.connection.execute(
            "SELECT correct_count, wrong_count, last_answered_at "
            "FROM user_word_stats WHERE user_id = ? AND word_id = ?",
            (1001, word_id),
        ) as cursor:
            stats = await cursor.fetchone()
        self.assertEqual(stats["correct_count"], 2)
        self.assertEqual(stats["wrong_count"], 1)
        self.assertIsNotNone(stats["last_answered_at"])

    async def test_almost_correct_xp_is_distinct_from_wrong_xp(self) -> None:
        await self.database.upsert_user(1001, None, "Test", None)
        set_id = await self.database.create_word_set(
            "XP", "", 1001, [("humid", "вологий", "humid", "вологий")]
        )
        word_id = int((await self.database.get_words(set_id, 1, 0))[0]["id"])

        almost_progress = await self.database.record_answer(
            1001, word_id, correct=False, xp=5
        )
        wrong_progress = await self.database.record_answer(
            1001, word_id, correct=False, xp=0
        )

        self.assertEqual(almost_progress["xp_awarded"], 5)
        self.assertEqual(almost_progress["total_xp"], 5)
        self.assertFalse(almost_progress["level_up"])
        self.assertEqual(wrong_progress["xp_awarded"], 0)
        self.assertEqual(wrong_progress["total_xp"], 5)
        self.assertEqual((await self.database.get_user(1001))["total_xp"], 5)

    async def test_almost_correct_preserves_streak_but_wrong_resets_it(self) -> None:
        await self.database.upsert_user(1001, None, "Test", None)
        set_id = await self.database.create_word_set(
            "Streak rules", "", 1001, [("humid", "вологий", "humid", "вологий")]
        )
        word_id = int((await self.database.get_words(set_id, 1, 0))[0]["id"])

        await self.database.record_answer(1001, word_id, correct=True)
        await self.database.record_answer(1001, word_id, correct=True)
        await self.database.record_answer(
            1001,
            word_id,
            correct=False,
            xp=5,
            preserve_streak=True,
        )
        user = await self.database.get_user(1001)
        self.assertEqual(user["current_streak"], 2)
        self.assertEqual(user["best_streak"], 2)

        await self.database.record_answer(1001, word_id, correct=False, xp=0)
        user = await self.database.get_user(1001)
        self.assertEqual(user["current_streak"], 0)
        self.assertEqual(user["best_streak"], 2)

    async def test_group_mode_schema_and_helpers_are_isolated(self) -> None:
        await self.database.upsert_user(1001, "tester", "Test", None)
        set_id = await self.database.create_word_set(
            "Test set",
            "",
            1001,
            [("hello", "привіт", "hello", "привіт")],
        )
        word_id = int((await self.database.get_words(set_id, 1, 0))[0]["id"])

        async with self.database.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ) as cursor:
            table_names = {row[0] for row in await cursor.fetchall()}
        self.assertTrue(
            {
                "groups",
                "group_quizzes",
                "group_quiz_answers",
                "level_announcements",
            }.issubset(table_names)
        )

        group_id = await self.database.create_group(-100123, "Test group", created_by=1001)
        group_quiz_id = await self.database.create_group_quiz(
            group_id,
            word_set_id=set_id,
            created_by=1001,
        )
        answer_id = await self.database.record_group_quiz_answer(
            group_quiz_id,
            1001,
            word_id,
            "привіт",
            is_correct=True,
        )
        announcement_id = await self.database.create_level_announcement(
            1001,
            2,
            "Level up",
        )
        self.assertGreater(group_id, 0)
        self.assertGreater(group_quiz_id, 0)
        self.assertGreater(answer_id, 0)
        self.assertGreater(announcement_id, 0)

        user = await self.database.get_user(1001)
        self.assertEqual(user["total_xp"], 0)
        self.assertEqual(user["correct_answers"], 0)
        self.assertEqual(await self.database.count_learned_words(1001), 0)
        self.assertEqual((await self.database.get_word_set(set_id))["word_count"], 1)

        with TemporaryDirectory() as temporary_directory:
            persistent = Database(str(Path(temporary_directory) / "group-mode.db"))
            await persistent.connect()
            persistent_group_id = await persistent.create_group(-100456, "Persistent group")
            await persistent.close()
            await persistent.connect()
            async with persistent.connection.execute(
                "SELECT COUNT(*) FROM groups"
            ) as cursor:
                self.assertEqual((await cursor.fetchone())[0], 1)
            self.assertGreater(persistent_group_id, 0)
            await persistent.close()
