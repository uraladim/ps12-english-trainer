"""Persistent SQLite storage for the quiz bot."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import aiosqlite

from telegram_bot.progress import level_for_xp


class Database:
    """Small repository around a single aiosqlite connection."""

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.connection: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open the database and create the schema if it does not exist."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = await aiosqlite.connect(self.path)
        self.connection.row_factory = aiosqlite.Row
        await self.connection.execute("PRAGMA foreign_keys = ON")
        await self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT NOT NULL,
                last_name TEXT,
                total_xp INTEGER NOT NULL DEFAULT 0,
                correct_answers INTEGER NOT NULL DEFAULT 0,
                wrong_answers INTEGER NOT NULL DEFAULT 0,
                current_streak INTEGER NOT NULL DEFAULT 0,
                best_streak INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS word_sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_by INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS words (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                set_id INTEGER NOT NULL,
                english TEXT NOT NULL,
                ukrainian TEXT NOT NULL,
                accepted_english TEXT NOT NULL,
                accepted_ukrainian TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (set_id) REFERENCES word_sets(id) ON DELETE CASCADE,
                UNIQUE (set_id, english, ukrainian)
            );

            CREATE TABLE IF NOT EXISTS user_word_stats (
                user_id INTEGER NOT NULL,
                word_id INTEGER NOT NULL,
                correct_count INTEGER NOT NULL DEFAULT 0,
                wrong_count INTEGER NOT NULL DEFAULT 0,
                last_answered_at TEXT,
                PRIMARY KEY (user_id, word_id),
                FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
                FOREIGN KEY (word_id) REFERENCES words(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_words_set_id ON words(set_id);
            CREATE INDEX IF NOT EXISTS idx_word_sets_created_at ON word_sets(created_at);

            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_chat_id INTEGER NOT NULL UNIQUE,
                title TEXT NOT NULL,
                created_by INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (created_by) REFERENCES users(telegram_id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS group_quizzes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                word_set_id INTEGER,
                created_by INTEGER,
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                started_at TEXT,
                completed_at TEXT,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE,
                FOREIGN KEY (word_set_id) REFERENCES word_sets(id) ON DELETE SET NULL,
                FOREIGN KEY (created_by) REFERENCES users(telegram_id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS group_quiz_answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_quiz_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                word_id INTEGER,
                answer TEXT NOT NULL,
                is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (group_quiz_id, user_id, word_id),
                FOREIGN KEY (group_quiz_id) REFERENCES group_quizzes(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
                FOREIGN KEY (word_id) REFERENCES words(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS level_announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER,
                user_id INTEGER NOT NULL,
                level INTEGER NOT NULL,
                message TEXT NOT NULL,
                announced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (group_id, user_id, level),
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE
            );
            """
        )
        async with self.connection.execute(
            "PRAGMA table_info(level_announcements)"
        ) as cursor:
            columns = {str(row["name"]) for row in await cursor.fetchall()}
        if "group_id" not in columns:
            await self.connection.execute(
                "ALTER TABLE level_announcements ADD COLUMN group_id INTEGER"
            )
        await self.connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_level_announcements_group_user_level
            ON level_announcements(group_id, user_id, level)
            """
        )
        await self.connection.commit()

    async def close(self) -> None:
        """Close the database connection."""
        if self.connection is not None:
            await self.connection.close()
            self.connection = None

    def _connection(self) -> aiosqlite.Connection:
        if self.connection is None:
            raise RuntimeError("Database is not connected.")
        return self.connection

    async def upsert_user(
        self,
        telegram_id: int,
        username: str | None,
        first_name: str,
        last_name: str | None,
    ) -> None:
        """Register a Telegram user or refresh their profile fields."""
        connection = self._connection()
        await connection.execute(
            """
            INSERT INTO users (telegram_id, username, first_name, last_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                updated_at = CURRENT_TIMESTAMP
            """,
            (telegram_id, username, first_name, last_name),
        )
        await connection.commit()

    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        """Return one user's persisted profile."""
        async with self._connection().execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_ranking(self) -> list[dict[str, Any]]:
        """Return users in deterministic XP ranking order."""
        async with self._connection().execute(
            """
            SELECT telegram_id, username, first_name, last_name, total_xp
            FROM users
            ORDER BY
                total_xp DESC,
                LOWER(COALESCE(first_name, '')) ASC,
                LOWER(COALESCE(last_name, '')) ASC,
                telegram_id ASC
            """
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def create_word_set(
        self,
        name: str,
        description: str,
        created_by: int,
        entries: Sequence[tuple[str, str, str, str]],
    ) -> int:
        """Create a set and its initial words in one transaction."""
        connection = self._connection()
        async with connection.execute(
            """
            INSERT INTO word_sets (name, description, created_by)
            VALUES (?, ?, ?)
            """,
            (name, description, created_by),
        ) as cursor:
            set_id = int(cursor.lastrowid)
        await self._insert_words(set_id, entries)
        await connection.commit()
        return set_id

    async def _insert_words(
        self, set_id: int, entries: Sequence[tuple[str, str, str, str]]
    ) -> None:
        if not entries:
            return
        await self._connection().executemany(
            """
            INSERT OR IGNORE INTO words
                (set_id, english, ukrainian, accepted_english, accepted_ukrainian)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(set_id, english, ukrainian, accepted_english, accepted_ukrainian)
             for english, ukrainian, accepted_english, accepted_ukrainian in entries],
        )

    async def add_words(
        self, set_id: int, entries: Sequence[tuple[str, str, str, str]]
    ) -> tuple[int, int]:
        """Add words to a set and return (inserted_count, duplicate_count)."""
        connection = self._connection()
        existing = await self.get_word_keys(set_id)
        unique_entries: list[tuple[str, str, str, str]] = []
        duplicate_count = 0
        seen = set(existing)
        for english, ukrainian, accepted_english, accepted_ukrainian in entries:
            key = (english.casefold().strip(), ukrainian.casefold().strip())
            if key in seen:
                duplicate_count += 1
                continue
            seen.add(key)
            unique_entries.append(
                (english, ukrainian, accepted_english, accepted_ukrainian)
            )
        await self._insert_words(set_id, unique_entries)
        await connection.commit()
        return len(unique_entries), duplicate_count

    async def get_word_keys(self, set_id: int) -> set[tuple[str, str]]:
        """Return normalized English/Ukrainian pairs already in a set."""
        async with self._connection().execute(
            "SELECT english, ukrainian FROM words WHERE set_id = ?", (set_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return {
            (str(row["english"]).casefold().strip(), str(row["ukrainian"]).casefold().strip())
            for row in rows
        }

    async def count_word_sets(self) -> int:
        async with self._connection().execute("SELECT COUNT(*) FROM word_sets") as cursor:
            row = await cursor.fetchone()
        return int(row[0])

    async def list_word_sets(self, limit: int, offset: int) -> list[dict[str, Any]]:
        async with self._connection().execute(
            """
            SELECT ws.id, ws.name, ws.description, ws.created_by, ws.created_at,
                   COUNT(w.id) AS word_count
            FROM word_sets AS ws
            LEFT JOIN words AS w ON w.set_id = ws.id
            GROUP BY ws.id
            ORDER BY ws.created_at DESC, ws.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_word_set(self, set_id: int) -> dict[str, Any] | None:
        async with self._connection().execute(
            """
            SELECT ws.id, ws.name, ws.description, ws.created_by, ws.created_at,
                   COUNT(w.id) AS word_count
            FROM word_sets AS ws
            LEFT JOIN words AS w ON w.set_id = ws.id
            WHERE ws.id = ?
            GROUP BY ws.id
            """,
            (set_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_words(
        self, set_id: int, limit: int, offset: int
    ) -> list[dict[str, Any]]:
        async with self._connection().execute(
            """
            SELECT id, set_id, english, ukrainian
            FROM words
            WHERE set_id = ?
            ORDER BY id
            LIMIT ? OFFSET ?
            """,
            (set_id, limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_quiz_words(self, set_id: int | None = None) -> list[dict[str, Any]]:
        """Return all active words for one set, or every set when set_id is None."""
        if set_id is None:
            query = """
                SELECT id, set_id, english, ukrainian,
                       accepted_english, accepted_ukrainian
                FROM words
                ORDER BY id
            """
            parameters: tuple[object, ...] = ()
        else:
            query = """
                SELECT id, set_id, english, ukrainian,
                       accepted_english, accepted_ukrainian
                FROM words
                WHERE set_id = ?
                ORDER BY id
            """
            parameters = (set_id,)
        async with self._connection().execute(query, parameters) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_word(self, word_id: int) -> dict[str, Any] | None:
        """Return one active word, or None if it was deleted during a quiz."""
        async with self._connection().execute(
            """
            SELECT id, set_id, english, ukrainian,
                   accepted_english, accepted_ukrainian
            FROM words
            WHERE id = ?
            """,
            (word_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else None

    async def count_words(self, set_id: int) -> int:
        async with self._connection().execute(
            "SELECT COUNT(*) FROM words WHERE set_id = ?", (set_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return int(row[0])

    async def rename_word_set(self, set_id: int, name: str) -> bool:
        cursor = await self._connection().execute(
            "UPDATE word_sets SET name = ? WHERE id = ?", (name, set_id)
        )
        await self._connection().commit()
        return cursor.rowcount > 0

    async def delete_word(self, word_id: int) -> bool:
        cursor = await self._connection().execute(
            "DELETE FROM words WHERE id = ?", (word_id,)
        )
        await self._connection().commit()
        return cursor.rowcount > 0

    async def delete_word_set(self, set_id: int) -> bool:
        cursor = await self._connection().execute(
            "DELETE FROM word_sets WHERE id = ?", (set_id,)
        )
        await self._connection().commit()
        return cursor.rowcount > 0

    async def _record_progress_in_transaction(
        self,
        connection: aiosqlite.Connection,
        user_id: int,
        word_id: int,
        correct: bool,
        xp: int | None = None,
        preserve_streak: bool = False,
    ) -> dict[str, int | bool]:
        async with connection.execute(
            """
            SELECT total_xp, current_streak, best_streak
            FROM users
            WHERE telegram_id = ?
            """,
            (user_id,),
        ) as cursor:
            user = await cursor.fetchone()
        if user is None:
            raise ValueError(f"User {user_id} is not registered.")

        current_xp = int(user["total_xp"])
        xp_delta = int(xp if xp is not None else (10 if correct else -3))
        next_xp = max(0, current_xp + xp_delta)
        previous_level = level_for_xp(current_xp)
        next_level = level_for_xp(next_xp)
        current_streak = int(user["current_streak"])
        best_streak = int(user["best_streak"])
        next_streak = (
            current_streak
            if preserve_streak
            else current_streak + 1 if correct else 0
        )
        next_best_streak = max(best_streak, next_streak)
        correct_increment = 1 if correct else 0
        wrong_increment = 0 if correct else 1

        await connection.execute(
            """
            UPDATE users
            SET total_xp = total_xp + ?,
                correct_answers = correct_answers + ?,
                wrong_answers = wrong_answers + ?,
                current_streak = ?,
                best_streak = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE telegram_id = ?
            """,
            (
                next_xp - current_xp,
                correct_increment,
                wrong_increment,
                next_streak,
                next_best_streak,
                user_id,
            ),
        )
        await connection.execute(
            """
            INSERT INTO user_word_stats
                (user_id, word_id, correct_count, wrong_count, last_answered_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, word_id) DO UPDATE SET
                correct_count = user_word_stats.correct_count + excluded.correct_count,
                wrong_count = user_word_stats.wrong_count + excluded.wrong_count,
                last_answered_at = CURRENT_TIMESTAMP
            """,
            (user_id, word_id, correct_increment, wrong_increment),
        )
        return {
            "xp_awarded": xp_delta,
            "xp_delta": xp_delta,
            "total_xp": next_xp,
            "level": next_level,
            "level_up": next_level > previous_level,
        }

    async def record_answer(
        self,
        user_id: int,
        word_id: int,
        correct: bool,
        xp: int | None = None,
        preserve_streak: bool = False,
    ) -> dict[str, int | bool]:
        """Persist an answer, XP, totals, and streaks atomically."""
        connection = self._connection()
        await connection.execute("BEGIN")
        try:
            progress = await self._record_progress_in_transaction(
                connection,
                user_id,
                word_id,
                correct,
                xp,
                preserve_streak,
            )
            await connection.commit()
            return progress
        except Exception:
            await connection.rollback()
            raise

    async def record_group_quiz_answer_with_progress(
        self,
        group_quiz_id: int,
        user_id: int,
        word_id: int,
        answer: str,
        correct: bool,
    ) -> dict[str, int | bool] | None:
        """Atomically record a first group answer and apply shared progression."""
        connection = self._connection()
        await connection.execute("BEGIN")
        try:
            async with connection.execute(
                """
                INSERT INTO group_quiz_answers
                    (group_quiz_id, user_id, word_id, answer, is_correct)
                SELECT ?, ?, ?, ?, ?
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM group_quiz_answers
                    WHERE group_quiz_id = ? AND user_id = ?
                )
                """,
                (
                    group_quiz_id,
                    user_id,
                    word_id,
                    answer,
                    int(correct),
                    group_quiz_id,
                    user_id,
                ),
            ) as cursor:
                if not cursor.rowcount:
                    await connection.rollback()
                    return None
            progress = await self._record_progress_in_transaction(
                connection,
                user_id,
                word_id,
                correct,
                10 if correct else -3,
            )
            await connection.commit()
            return progress
        except Exception:
            await connection.rollback()
            raise

    async def count_learned_words(self, user_id: int) -> int:
        """Count words answered correctly at least once by a user."""
        async with self._connection().execute(
            """
            SELECT COUNT(*)
            FROM user_word_stats
            WHERE user_id = ? AND correct_count > 0
            """,
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return int(row[0])

    async def get_admin_stats(self) -> dict[str, int]:
        connection = self._connection()
        stats: dict[str, int] = {}
        for key, table in (("users", "users"), ("word_sets", "word_sets"), ("words", "words")):
            async with connection.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                row = await cursor.fetchone()
            stats[key] = int(row[0])
        return stats

    async def create_group(
        self,
        telegram_chat_id: int,
        title: str,
        created_by: int | None = None,
    ) -> int:
        """Create a future group-mode record without changing private quiz data."""
        connection = self._connection()
        async with connection.execute(
            """
            INSERT INTO groups (telegram_chat_id, title, created_by)
            VALUES (?, ?, ?)
            """,
            (telegram_chat_id, title, created_by),
        ) as cursor:
            group_id = int(cursor.lastrowid)
        await connection.commit()
        return group_id

    async def get_group_by_chat_id(self, telegram_chat_id: int) -> dict[str, Any] | None:
        """Return the group-mode record for a Telegram group chat."""
        async with self._connection().execute(
            """
            SELECT id, telegram_chat_id, title, created_by, created_at
            FROM groups
            WHERE telegram_chat_id = ?
            """,
            (telegram_chat_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else None

    async def create_group_quiz(
        self,
        group_id: int,
        word_set_id: int | None = None,
        created_by: int | None = None,
        status: str = "draft",
    ) -> int:
        """Create a future group-quiz record without starting a group quiz."""
        connection = self._connection()
        async with connection.execute(
            """
            INSERT INTO group_quizzes (group_id, word_set_id, created_by, status)
            VALUES (?, ?, ?, ?)
            """,
            (group_id, word_set_id, created_by, status),
        ) as cursor:
            group_quiz_id = int(cursor.lastrowid)
        await connection.commit()
        return group_quiz_id

    async def get_group_quiz(self, group_quiz_id: int) -> dict[str, Any] | None:
        """Return a group quiz together with its Telegram chat id."""
        async with self._connection().execute(
            """
            SELECT gq.id, gq.group_id, gq.word_set_id, gq.created_by,
                   gq.status, gq.created_at, gq.started_at, gq.completed_at,
                   g.telegram_chat_id
            FROM group_quizzes AS gq
            JOIN groups AS g ON g.id = gq.group_id
            WHERE gq.id = ?
            """,
            (group_quiz_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else None

    async def record_group_quiz_answer(
        self,
        group_quiz_id: int,
        user_id: int,
        word_id: int | None,
        answer: str,
        is_correct: bool,
    ) -> int | None:
        """Store a future group-quiz answer without awarding private-quiz XP."""
        connection = self._connection()
        async with connection.execute(
            """
            INSERT INTO group_quiz_answers
                (group_quiz_id, user_id, word_id, answer, is_correct)
            SELECT ?, ?, ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1
                FROM group_quiz_answers
                WHERE group_quiz_id = ? AND user_id = ?
            )
            """,
            (
                group_quiz_id,
                user_id,
                word_id,
                answer,
                int(is_correct),
                group_quiz_id,
                user_id,
            ),
        ) as cursor:
            answer_id = int(cursor.lastrowid) if cursor.rowcount else None
        await connection.commit()
        return answer_id

    async def create_level_announcement(
        self,
        user_id: int,
        level: int,
        message: str,
        group_id: int | None = None,
    ) -> int | None:
        """Store one public level announcement per group/user/level."""
        connection = self._connection()
        async with connection.execute(
            """
            INSERT INTO level_announcements (group_id, user_id, level, message)
            SELECT ?, ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1
                FROM level_announcements
                WHERE group_id IS ? AND user_id = ? AND level = ?
            )
            """,
            (group_id, user_id, level, message, group_id, user_id, level),
        ) as cursor:
            announcement_id = int(cursor.lastrowid) if cursor.rowcount else None
        await connection.commit()
        return announcement_id