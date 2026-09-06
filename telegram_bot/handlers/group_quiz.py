"""Manual group quiz command and private callback results."""

from __future__ import annotations

import asyncio
import random
from html import escape
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from telegram_bot.access import is_admin
from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.quiz import (
    ENGLISH_UKRAINIAN_CHOICE,
    UKRAINIAN_ENGLISH_CHOICE,
    QuizQuestion,
    build_question,
    normalize_term,
)
from telegram_bot.progress import rank_for_level

router = Router(name=__name__)

GROUP_CHAT_TYPES = {"group", "supergroup"}
GROUP_QUIZ_COMMAND = "groupquiz"
_DIRECTION_CODES = {
    "e": ENGLISH_UKRAINIAN_CHOICE,
    "u": UKRAINIAN_ENGLISH_CHOICE,
}
_GROUP_PROGRESS_LOCK = asyncio.Lock()


def _direction_code(mode: str) -> str:
    return "e" if mode == ENGLISH_UKRAINIAN_CHOICE else "u"


def _same_set_words(
    word: dict[str, Any], words: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    return [candidate for candidate in words if candidate["set_id"] == word["set_id"]]


def _build_group_question(
    word: dict[str, Any],
    mode: str,
    quiz_id: int,
    words: list[dict[str, Any]],
) -> QuizQuestion:
    return build_question(
        word,
        mode,
        _same_set_words(word, words),
        fallback_words=words,
        rng=random.Random(quiz_id),
    )


def _group_quiz_keyboard(
    quiz_id: int,
    word_id: int,
    mode: str,
    options: list[str],
):
    builder = InlineKeyboardBuilder()
    direction = _direction_code(mode)
    for option_index, option in enumerate(options):
        builder.button(
            text=option,
            callback_data=(
                f"groupquiz:answer:{quiz_id}:{word_id}:{direction}:{option_index}"
            ),
        )
    builder.adjust(2)
    return builder.as_markup()


def _question_text(quiz_id: int, question: QuizQuestion) -> str:
    return (
        f"🎯 <b>Груповий квіз #{quiz_id}</b>\n\n"
        f"{escape(question.prompt)}\n\n"
        "Оберіть правильний варіант:"
    )


async def _group_message_denied(message: Message, text: str) -> None:
    await message.answer(text)


@router.message(Command(GROUP_QUIZ_COMMAND))
async def handle_group_quiz(
    message: Message,
    settings: Settings,
    db: Database,
) -> None:
    """Start one shared quiz when the administrator invokes it in a group."""
    if message.chat.type not in GROUP_CHAT_TYPES:
        await _group_message_denied(
            message,
            "⛔ Ця команда працює лише в групі або супергрупі.",
        )
        return
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _group_message_denied(message, "⛔ Доступ заборонено.")
        return

    words = await db.get_quiz_words()
    if not words:
        await _group_message_denied(message, "⚠️ Немає активних слів для квізу.")
        return

    mode = random.SystemRandom().choice(
        (ENGLISH_UKRAINIAN_CHOICE, UKRAINIAN_ENGLISH_CHOICE)
    )
    word = random.SystemRandom().choice(words)
    preview = _build_group_question(word, mode, 0, words)
    if preview.options is None or len(preview.options) != 4:
        await _group_message_denied(
            message,
            "⚠️ Потрібно щонайменше 4 різні варіанти відповіді.",
        )
        return

    group = await db.get_group_by_chat_id(message.chat.id)
    if group is None:
        group_id = await db.create_group(
            message.chat.id,
            message.chat.title or str(message.chat.id),
            created_by=message.from_user.id,
        )
    else:
        group_id = int(group["id"])

    quiz_id = await db.create_group_quiz(
        group_id,
        word_set_id=int(word["set_id"]),
        created_by=message.from_user.id,
        status="active",
    )
    question = _build_group_question(word, mode, quiz_id, words)
    await message.answer(
        _question_text(quiz_id, question),
        reply_markup=_group_quiz_keyboard(
            quiz_id,
            question.word_id,
            question.mode,
            question.options or [],
        ),
    )


@router.callback_query(F.data.startswith("groupquiz:answer:"))
async def handle_group_quiz_answer(
    callback: CallbackQuery,
    db: Database,
) -> None:
    """Record one answer and show its result only in the callback popup."""
    if callback.message is None or callback.message.chat.type not in GROUP_CHAT_TYPES:
        await callback.answer("Цей квіз доступний лише в групі.", show_alert=True)
        return
    try:
        _, _, quiz_id_raw, word_id_raw, direction, option_raw = str(
            callback.data
        ).split(":")
        quiz_id = int(quiz_id_raw)
        word_id = int(word_id_raw)
        option_index = int(option_raw)
        mode = _DIRECTION_CODES[direction]
    except (KeyError, TypeError, ValueError):
        await callback.answer("Некоректний квіз.", show_alert=True)
        return

    quiz = await db.get_group_quiz(quiz_id)
    if (
        quiz is None
        or quiz["status"] != "active"
        or int(quiz["telegram_chat_id"]) != callback.message.chat.id
    ):
        await callback.answer("Цей квіз більше недоступний.", show_alert=True)
        return

    words = await db.get_quiz_words()
    word = next((candidate for candidate in words if int(candidate["id"]) == word_id), None)
    if word is None:
        await callback.answer("Слово для цього квізу більше недоступне.", show_alert=True)
        return
    question = _build_group_question(word, mode, quiz_id, words)
    if question.options is None or not 0 <= option_index < len(question.options):
        await callback.answer("Некоректний варіант відповіді.", show_alert=True)
        return

    selected = question.options[option_index]
    is_correct = normalize_term(selected) == normalize_term(question.correct_answer)
    async with _GROUP_PROGRESS_LOCK:
        progress = await db.record_group_quiz_answer_with_progress(
            quiz_id,
            callback.from_user.id,
            word_id,
            selected,
            is_correct,
        )
    if progress is None:
        await callback.answer("Ти вже відповів на цей квіз.", show_alert=True)
        return

    level = int(progress["level"])
    total_xp = int(progress["total_xp"])
    rank_icon, rank_name = rank_for_level(level)
    xp_delta = int(progress["xp_delta"])
    if is_correct:
        feedback = (
            f"✅ Правильно! +{xp_delta} XP\n"
            f"Рівень {level} · {total_xp} XP · {rank_icon} {rank_name}"
        )
    else:
        feedback = (
            f"❌ Неправильно. Правильна відповідь: {question.correct_answer}\n"
            f"−{abs(xp_delta)} XP\n"
            f"Рівень {level} · {total_xp} XP · {rank_icon} {rank_name}"
        )
    await callback.answer(feedback, show_alert=True)

    if bool(progress["level_up"]):
        display_name = escape(
            getattr(callback.from_user, "full_name", None)
            or getattr(callback.from_user, "username", None)
            or str(callback.from_user.id)
        )
        announcement = (
            f"🎉 {display_name} досягнув {level} рівня — "
            f"{rank_icon} {escape(rank_name)}!\n"
            "Вітаємо з новим рівнем 🚀"
        )
        announcement_id = await db.create_level_announcement(
            callback.from_user.id,
            level,
            announcement,
            group_id=int(quiz["group_id"]),
        )
        if announcement_id is not None:
            await callback.message.answer(announcement)