"""Manual group quiz command and private callback results."""

from __future__ import annotations

import asyncio
import random
from html import escape
from typing import Any, Awaitable, Callable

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
from telegram_bot.progress import (
    MAX_LEVEL,
    level_for_xp,
    level_progress_label,
    rank_for_level,
    threshold_for_level,
)

router = Router(name=__name__)

GROUP_CHAT_TYPES = {"group", "supergroup"}
GROUP_QUIZ_COMMAND = "groupquiz"
GROUP_AUTO_ON_COMMAND = "groupauto_on"
GROUP_AUTO_OFF_COMMAND = "groupauto_off"
GROUP_STATUS_COMMAND = "groupstatus"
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


def _question_text(
    quiz_id: int,
    question: QuizQuestion,
    answered_count: int = 0,
) -> str:
    return (
        f"🎯 <b>Груповий квіз #{quiz_id}</b>\n\n"
        f"{escape(question.prompt)}\n\n"
        "Оберіть правильний варіант:\n"
        f"👥 Відповіли: {answered_count}"
    )


def _final_group_quiz_text(quiz: dict[str, Any]) -> str:
    answered = int(quiz.get("answered_count", 0))
    correct = int(quiz.get("correct_count", 0))
    wrong = max(0, answered - correct)
    accuracy = "—" if answered == 0 else f"{round(correct * 100 / answered):.0f}%"
    prompt = escape(str(quiz.get("question_prompt") or "Питання недоступне"))
    correct_answer = escape(str(quiz.get("correct_answer") or "—"))
    return (
        "🏁 <b>Квіз завершено</b>\n\n"
        f"{prompt}\n"
        f"👥 Відповіли: {answered}\n"
        f"✅ Правильно: {correct}\n"
        f"❌ Неправильно: {wrong}\n"
        f"🎯 Точність: {accuracy}\n"
        f"💡 Правильна відповідь: {correct_answer}"
    )


def _private_progress_text(total_xp: int) -> str:
    level = level_for_xp(total_xp)
    rank_icon, rank_name = rank_for_level(level)
    if level >= MAX_LEVEL:
        progress_line = f"{rank_icon} Рівень {level} · {total_xp} XP"
        return "\n".join(
            (progress_line, level_progress_label(total_xp), f"{rank_icon} {rank_name}")
        )
    next_threshold = threshold_for_level(level + 1)
    return "\n".join(
        (
            f"{rank_icon} Рівень {level} · {total_xp}/{next_threshold} XP",
            f"{rank_icon} {rank_name}",
        )
    )


async def _group_message_denied(message: Message, text: str) -> None:
    await message.answer(text)


async def publish_group_quiz(
    db: Database,
    send_message: Callable[..., Awaitable[Any]],
    *,
    chat_id: int,
    group_title: str,
    created_by: int | None,
    report_errors: bool = False,
) -> int | None:
    """Publish one shared group quiz through the existing question flow."""
    words = await db.get_quiz_words()
    if not words:
        if report_errors:
            await send_message("⚠️ Немає активних слів для квізу.")
        return None

    mode = random.SystemRandom().choice(
        (ENGLISH_UKRAINIAN_CHOICE, UKRAINIAN_ENGLISH_CHOICE)
    )
    word = random.SystemRandom().choice(words)
    preview = _build_group_question(word, mode, 0, words)
    if preview.options is None or len(preview.options) != 4:
        if report_errors:
            await send_message(
                "⚠️ Потрібно щонайменше 4 різні варіанти відповіді."
            )
        return None

    group = await db.get_group_by_chat_id(chat_id)
    if group is None:
        if created_by is None:
            return None
        group_id = await db.create_group(chat_id, group_title, created_by=created_by)
    else:
        group_id = int(group["id"])

    quiz_id = await db.create_group_quiz(
        group_id,
        word_set_id=int(word["set_id"]),
        created_by=created_by,
        status="active",
    )
    question = _build_group_question(word, mode, quiz_id, words)
    await db.set_group_quiz_content(
        quiz_id,
        word_id=question.word_id,
        mode=question.mode,
        question_prompt=question.prompt,
        correct_answer=question.correct_answer,
    )
    sent = await send_message(
        _question_text(quiz_id, question),
        reply_markup=_group_quiz_keyboard(
            quiz_id,
            question.word_id,
            question.mode,
            question.options or [],
        ),
    )
    message_id = getattr(sent, "message_id", None)
    if message_id is not None:
        await db.set_group_quiz_message(quiz_id, int(message_id))
    return quiz_id


async def _admin_group(
    message: Message,
    settings: Settings,
    db: Database,
) -> dict[str, Any] | None:
    if message.chat.type not in GROUP_CHAT_TYPES:
        await _group_message_denied(
            message,
            "⛔ Ця команда працює лише в групі або супергрупі.",
        )
        return None
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _group_message_denied(message, "⛔ Доступ заборонено.")
        return None
    group = await db.get_group_by_chat_id(message.chat.id)
    if group is None:
        group_id = await db.create_group(
            message.chat.id,
            message.chat.title or str(message.chat.id),
            created_by=message.from_user.id,
        )
        group = await db.get_group_by_chat_id(message.chat.id)
        if group is None or int(group["id"]) != group_id:
            raise RuntimeError("Registered group could not be loaded.")
    return group


def _group_settings_text(group: dict[str, Any]) -> str:
    enabled = "увімкнено" if int(group["auto_quiz_enabled"]) else "вимкнено"
    return (
        "⚙️ <b>Автоматичні групові квізи</b>\n\n"
        f"Статус: <b>{enabled}</b>\n"
        f"Квізів на день: <b>{int(group['min_quizzes_per_day'])}–"
        f"{int(group['max_quizzes_per_day'])}</b>\n"
        f"Час: <b>{int(group['start_hour']):02d}:00–"
        f"{int(group['end_hour']):02d}:00</b>\n"
        f"Часовий пояс: <b>{escape(str(group['timezone']))}</b>"
    )


@router.message(Command(GROUP_QUIZ_COMMAND))
async def handle_group_quiz(
    message: Message,
    settings: Settings,
    db: Database,
) -> None:
    """Start one shared quiz when the administrator invokes it in a group."""
    if await _admin_group(message, settings, db) is None:
        return
    await publish_group_quiz(
        db,
        message.answer,
        chat_id=message.chat.id,
        group_title=message.chat.title or str(message.chat.id),
        created_by=message.from_user.id if message.from_user else None,
        report_errors=True,
    )


@router.message(Command(GROUP_AUTO_ON_COMMAND))
async def handle_group_auto_on(
    message: Message,
    settings: Settings,
    db: Database,
) -> None:
    group = await _admin_group(message, settings, db)
    if group is None:
        return
    await db.set_group_auto_quiz_enabled(int(group["id"]), True)
    group["auto_quiz_enabled"] = 1
    await message.answer(
        "✅ Автоматичні квізи увімкнено.\n\n" + _group_settings_text(group)
    )


@router.message(Command(GROUP_AUTO_OFF_COMMAND))
async def handle_group_auto_off(
    message: Message,
    settings: Settings,
    db: Database,
) -> None:
    group = await _admin_group(message, settings, db)
    if group is None:
        return
    await db.set_group_auto_quiz_enabled(int(group["id"]), False)
    group["auto_quiz_enabled"] = 0
    await message.answer(
        "⏸ Автоматичні квізи вимкнено.\n\n" + _group_settings_text(group)
    )


@router.message(Command(GROUP_STATUS_COMMAND))
async def handle_group_status(
    message: Message,
    settings: Settings,
    db: Database,
) -> None:
    group = await _admin_group(message, settings, db)
    if group is not None:
        await message.answer(_group_settings_text(group))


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
        or int(quiz["telegram_chat_id"]) != callback.message.chat.id
    ):
        await callback.answer("Цей квіз більше недоступний.", show_alert=True)
        return
    if quiz["status"] != "active":
        await callback.message.edit_text(
            _final_group_quiz_text(quiz),
            reply_markup=None,
        )
        await callback.answer("⏰ Цей квіз уже завершено.", show_alert=True)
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
        latest_quiz = await db.get_group_quiz(quiz_id)
        if latest_quiz is not None and latest_quiz["status"] != "active":
            await callback.message.edit_text(
                _final_group_quiz_text(latest_quiz),
                reply_markup=None,
            )
            await callback.answer("⏰ Цей квіз уже завершено.", show_alert=True)
        else:
            await callback.answer("Ти вже відповів на цей квіз.", show_alert=True)
        return

    updated_quiz = await db.get_group_quiz(quiz_id)
    answered_count = int(updated_quiz["answered_count"]) if updated_quiz else 0
    await callback.message.edit_text(
        _question_text(quiz_id, question, answered_count),
        reply_markup=callback.message.reply_markup,
    )

    level = int(progress["level"])
    total_xp = int(progress["total_xp"])
    rank_icon, rank_name = rank_for_level(level)
    xp_delta = int(progress["xp_delta"])
    progress_text = _private_progress_text(total_xp)
    if is_correct:
        feedback = (
            f"✅ Правильно! +{xp_delta} XP\n"
            f"{progress_text}"
        )
    else:
        feedback = (
            f"❌ Неправильно\n"
            f"Правильна відповідь: {question.correct_answer}\n"
            f"−{abs(xp_delta)} XP\n"
            f"{progress_text}"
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