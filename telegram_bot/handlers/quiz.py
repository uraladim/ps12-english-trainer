"""Interactive individual quiz flow backed by the existing SQLite database."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from html import escape
import logging
import random
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from telegram_bot.achievements import newly_unlocked_achievements
from telegram_bot.database import Database
from telegram_bot.handlers.menu import (
    _profile_keyboard,
    _ranking_keyboard,
    _show_profile,
    profile_text,
    ranking_text,
    show_main_menu,
)
from telegram_bot.handlers.sets import _render_set_list
from telegram_bot.keyboards import main_menu_keyboard
from telegram_bot.navigation import QUIZ_SETUP_STATE_NAMES
from telegram_bot.progress import (
    MAX_LEVEL,
    level_for_xp,
    level_progress_bar,
    level_progress_label,
    level_progress_percent,
    rank_for_level,
    streak_milestone_message,
    threshold_for_level,
)
from telegram_bot.ui import present_ui
from telegram_bot.quiz import (
    ENGLISH_UKRAINIAN_CHOICE,
    ENGLISH_UKRAINIAN_TEXT,
    MIXED,
    MODE_LABELS,
    UKRAINIAN_ENGLISH_CHOICE,
    UKRAINIAN_ENGLISH_TEXT,
    answer_variants,
    build_question,
    evaluate_text_answer,
    normalize_term,
)

router = Router(name=__name__)
logger = logging.getLogger(__name__)


class QuizStates(StatesGroup):
    """States for selecting and answering one individual quiz."""

    choosing_set = State()
    choosing_length = State()
    choosing_mode = State()
    answering_choice = State()
    answering_text = State()
    waiting_next = State()
    restart_confirmation = State()
    cancel_confirmation = State()
    finished = State()


QUIZ_LENGTHS = (5, 10, 15, 20)
QUIZ_SETUP_STATES = (
    QuizStates.choosing_set,
    QuizStates.choosing_length,
    QuizStates.choosing_mode,
)
ACTIVE_QUIZ_STATES = (
    QuizStates.answering_choice,
    QuizStates.answering_text,
    QuizStates.waiting_next,
)
_ANSWER_LOCKS: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def _set_selection_keyboard(word_sets: list[dict[str, Any]]):
    builder = InlineKeyboardBuilder()
    if sum(int(word_set["word_count"]) for word_set in word_sets) > 0:
        builder.button(text="🎲 Усі набори", callback_data="quiz:set:all")
    for word_set in word_sets:
        count = int(word_set["word_count"])
        if count:
            builder.button(
                text=f"📚 {word_set['name']} ({count})",
                callback_data=f"quiz:set:{word_set['id']}",
            )
    builder.button(text="🏠 Головне меню", callback_data="quiz:menu")
    builder.adjust(1)
    return builder.as_markup()


def _length_keyboard():
    builder = InlineKeyboardBuilder()
    for length in QUIZ_LENGTHS:
        builder.button(text=f"{length} питань", callback_data=f"quiz:length:{length}")
    builder.button(text="⬅️ Назад", callback_data="quiz:back:set")
    builder.button(text="❌ Скасувати", callback_data="quiz:cancel")
    builder.adjust(4, 1, 1)
    return builder.as_markup()


def _mode_keyboard():
    builder = InlineKeyboardBuilder()
    for mode in (
        MIXED,
        ENGLISH_UKRAINIAN_CHOICE,
        UKRAINIAN_ENGLISH_CHOICE,
        ENGLISH_UKRAINIAN_TEXT,
        UKRAINIAN_ENGLISH_TEXT,
    ):
        builder.button(text=MODE_LABELS[mode], callback_data=f"quiz:mode:{mode}")
    builder.button(text="⬅️ Назад", callback_data="quiz:back:length")
    builder.button(text="❌ Скасувати", callback_data="quiz:cancel")
    builder.adjust(1)
    return builder.as_markup()


def _next_keyboard(question_index: int, has_more: bool = True):
    builder = InlineKeyboardBuilder()
    builder.button(
        text="➡️ Наступне питання",
        callback_data=f"quiz:next:{question_index}",
    )
    builder.button(text="❌ Завершити", callback_data="quiz:cancel")
    builder.adjust(1)
    return builder.as_markup()


def _finish_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Повторити", callback_data="quiz:retry")
    builder.button(text="🎯 Новий квіз", callback_data="quiz:new")
    builder.button(text="👤 Профіль", callback_data="quiz:profile")
    builder.button(text="📚 Набори", callback_data="quiz:sets")
    builder.button(text="🏆 Рейтинг", callback_data="quiz:ranking")
    builder.button(text="🏠 Головне меню", callback_data="quiz:menu")
    builder.adjust(1)
    return builder.as_markup()


def _restart_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="▶️ Продовжити", callback_data="quiz:restart:continue")
    builder.button(text="🔄 Почати новий", callback_data="quiz:restart:new")
    builder.button(text="❌ Скасувати", callback_data="quiz:restart:cancel")
    builder.adjust(1)
    return builder.as_markup()


def _cancel_confirmation_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Так", callback_data="quiz:cancel:confirm")
    builder.button(text="↩️ Продовжити", callback_data="quiz:cancel:resume")
    builder.adjust(1)
    return builder.as_markup()


def _format_question_text(
    question_index: int,
    total_questions: int,
    word: dict[str, Any],
    mode: str,
) -> str:
    """Build one consistent question layout for every quiz direction."""
    if mode == ENGLISH_UKRAINIAN_TEXT:
        label = "🇬🇧 Переклади українською:"
        clue = str(word["english"])
    elif mode == UKRAINIAN_ENGLISH_TEXT:
        label = "🇺🇦 Переклади англійською:"
        clue = str(word["ukrainian"])
    elif mode == ENGLISH_UKRAINIAN_CHOICE:
        label = "🇬🇧 Переклади українською:"
        clue = str(word["english"])
    else:
        label = "🇺🇦 Переклади англійською:"
        clue = str(word["ukrainian"])
    return (
        f"🧠 <b>Питання {question_index + 1}/{total_questions}</b>\n\n"
        f"{label}\n\n"
        f"<b>{escape(clue)}</b>"
    )


async def _save_quiz_message_reference(state: FSMContext, message: Any) -> None:
    if message is None or getattr(message, "message_id", None) is None:
        return
    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    if chat_id is not None:
        await state.update_data(
            quiz_message_id=int(message.message_id),
            quiz_chat_id=int(chat_id),
        )


async def _remove_saved_quiz_keyboard(state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    message_id = data.get("quiz_message_id")
    chat_id = data.get("quiz_chat_id")
    if message_id is None or chat_id is None:
        return
    try:
        await bot.edit_message_reply_markup(
            chat_id=int(chat_id),
            message_id=int(message_id),
            reply_markup=None,
        )
    except TelegramBadRequest as exc:
        logger.info("Saved quiz keyboard already unavailable: %s", exc)


async def _show_set_selection(
    message: Message | CallbackQuery,
    db: Database,
    bot: Bot | None = None,
) -> None:
    total = await db.count_word_sets()
    word_sets = [
        word_set
        for word_set in await db.list_word_sets(limit=max(total, 1), offset=0)
        if int(word_set["word_count"]) > 0
    ]
    text = (
        "🎯 <b>Почати квіз</b>\n\n<b>1/3 — Набір</b>\nОберіть набір:"
        if word_sets
        else "🎯 <b>Почати квіз</b>\n\n<b>1/3 — Набір</b>\nНаразі немає доступних слів."
    )
    markup = _set_selection_keyboard(word_sets) if word_sets else None
    await present_ui(
        message,
        text,
        reply_markup=markup,
        bot=bot,
    )


@router.message(StateFilter(*ACTIVE_QUIZ_STATES), F.text == "🎯 Почати квіз")
async def prompt_quiz_restart(
    message: Message, state: FSMContext, bot: Bot | None = None
) -> None:
    """Ask before replacing a quiz that is already in progress."""
    previous_state = await state.get_state()
    await state.update_data(restart_previous_state=previous_state)
    await state.set_state(QuizStates.restart_confirmation)
    await present_ui(
        message,
        "⚠️ <b>У вас уже є активний квіз.</b>",
        reply_markup=_restart_keyboard(),
        bot=bot,
    )


@router.message(StateFilter(*QUIZ_SETUP_STATES), F.text == "🎯 Почати квіз")
async def restart_quiz_setup(
    message: Message, state: FSMContext, db: Database, bot: Bot
) -> None:
    """Restart setup directly; no question means no active-quiz confirmation."""
    await state.clear()
    await state.set_state(QuizStates.choosing_set)
    await _show_set_selection(message, db, bot)


@router.message(StateFilter(None), F.text == "🎯 Почати квіз")
async def start_quiz(
    message: Message, state: FSMContext, db: Database, bot: Bot
) -> None:
    """Start a new quiz selection flow from an idle state."""
    await state.clear()
    await state.set_state(QuizStates.choosing_set)
    await _show_set_selection(message, db, bot)


@router.callback_query(F.data == "quiz:set:all")
async def choose_all_sets(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    if await state.get_state() != QuizStates.choosing_set.state:
        await callback.answer("Цей вибір більше не активний.", show_alert=True)
        return
    await state.update_data(quiz_set_id=None, quiz_set_label="🎲 Усі набори")
    await state.set_state(QuizStates.choosing_length)
    await present_ui(
        callback,
        "🎲 <b>Усі набори</b>\n\n"
        "<b>2/3 — Кількість питань</b>\nОберіть кількість:",
        reply_markup=_length_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("quiz:set:"))
async def choose_word_set(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    if await state.get_state() != QuizStates.choosing_set.state:
        await callback.answer("Цей вибір більше не активний.", show_alert=True)
        return
    set_id = int(callback.data.split(":")[-1])
    word_set = await db.get_word_set(set_id)
    if word_set is None or int(word_set["word_count"]) == 0:
        await callback.answer("У цьому наборі немає доступних слів.", show_alert=True)
        return
    await state.update_data(
        quiz_set_id=set_id,
        quiz_set_label=str(word_set["name"]),
    )
    await state.set_state(QuizStates.choosing_length)
    await present_ui(
        callback,
        f"📚 <b>{escape(str(word_set['name']))}</b>\n\n"
        "<b>2/3 — Кількість питань</b>\nОберіть кількість:",
        reply_markup=_length_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "quiz:back:set")
async def back_to_quiz_set_selection(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    if await state.get_state() != QuizStates.choosing_length.state:
        await callback.answer("Ця кнопка більше не активна.", show_alert=True)
        return
    await state.set_state(QuizStates.choosing_set)
    await _show_set_selection(callback, db)
    await callback.answer()


@router.callback_query(F.data == "quiz:back:length")
async def back_to_quiz_length(
    callback: CallbackQuery, state: FSMContext
) -> None:
    if await state.get_state() != QuizStates.choosing_mode.state:
        await callback.answer("Ця кнопка більше не активна.", show_alert=True)
        return
    data = await state.get_data()
    await state.set_state(QuizStates.choosing_length)
    await present_ui(
        callback,
        f"📚 <b>{escape(str(data.get('quiz_set_label', 'Набір')))}</b>\n\n"
        "<b>2/3 — Кількість питань</b>\nОберіть кількість:",
        reply_markup=_length_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("quiz:length:"))
async def choose_quiz_length(
    callback: CallbackQuery, state: FSMContext
) -> None:
    logger.info(
        "Quiz callback received: handler=choose_quiz_length callback_data=%s state=%s",
        callback.data,
        await state.get_state(),
    )
    if await state.get_state() != QuizStates.choosing_length.state:
        await callback.answer("Цей вибір більше не активний.", show_alert=True)
        return
    length = int(callback.data.split(":")[-1])
    if length not in QUIZ_LENGTHS:
        await callback.answer("Неправильна кількість питань.", show_alert=True)
        return
    await state.update_data(quiz_length=length)
    await state.set_state(QuizStates.choosing_mode)
    await present_ui(
        callback,
        "<b>3/3 — Режим</b>\nОберіть режим:\n"
        "Рекомендовано: 🎲 Змішаний.",
        reply_markup=_mode_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("quiz:mode:"))
async def choose_quiz_mode(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    """Store the selected mode and begin the first question."""
    logger.info(
        "Quiz callback received: handler=choose_quiz_mode callback_data=%s state=%s",
        callback.data,
        await state.get_state(),
    )
    if await state.get_state() != QuizStates.choosing_mode.state:
        await callback.answer("Цей вибір більше не активний.", show_alert=True)
        return
    mode = callback.data.removeprefix("quiz:mode:")
    if mode not in MODE_LABELS:
        await callback.answer("Невідомий режим квізу.", show_alert=True)
        return
    data = await state.get_data()
    try:
        requested_length = int(data["quiz_length"])
    except (KeyError, TypeError, ValueError):
        await callback.answer("Сесію квізу не знайдено.", show_alert=True)
        return
    set_id_value = data.get("quiz_set_id")
    set_id = int(set_id_value) if set_id_value is not None else None
    await state.update_data(quiz_mode=mode)
    logger.info(
        "Quiz callback selected handler=choose_quiz_mode mode=%s next_state=first_question",
        mode,
    )
    await _begin_quiz(callback, state, db, set_id, mode, requested_length)
    await callback.answer()


async def _begin_quiz(
    target: Message | CallbackQuery,
    state: FSMContext,
    db: Database,
    set_id: int | None,
    mode: str,
    requested_length: int,
) -> None:
    source_words = await db.get_quiz_words(set_id)
    all_words = await db.get_quiz_words()
    if not source_words:
        await present_ui(
            target,
            "У вибраному джерелі більше немає слів.",
            reply_markup=main_menu_keyboard(),
            bot=getattr(target, "bot", None),
        )
        await state.clear()
        return

    total_questions = min(requested_length, len(source_words))
    selected_words = random.SystemRandom().sample(source_words, total_questions)
    user_id = target.from_user.id if target.from_user else 0
    user = await db.get_user(user_id) if user_id else None
    await state.update_data(
        quiz_set_id=set_id,
        quiz_mode=mode,
        quiz_length=requested_length,
        total_questions=total_questions,
        selected_word_ids=[int(word["id"]) for word in selected_words],
        option_words=all_words,
        question_index=0,
        correct=0,
        wrong=0,
        almost_correct=0,
        session_streak=0,
        session_best_streak=0,
        session_xp=0,
        session_earned_xp=0,
        session_lost_xp=0,
        session_start_xp=int(user["total_xp"]) if user else 0,
        current_status="awaiting",
        last_set_id=set_id,
        last_mode=mode,
        last_length=requested_length,
    )
    await _show_next_question(target, state, db)


def _question_markup(question: Any, question_index: int, word_id: int):
    builder = InlineKeyboardBuilder()
    if question.options:
        for option_index, option in enumerate(question.options):
            builder.button(
                text=option,
                callback_data=f"quiz:answer:{question_index}:{word_id}:{option_index}",
            )
    builder.button(text="❌ Завершити", callback_data="quiz:cancel")
    builder.adjust(1)
    return builder.as_markup()


def _question_markup_from_state(data: dict[str, Any]):
    builder = InlineKeyboardBuilder()
    for option_index, option in enumerate(data.get("current_options", [])):
        builder.button(
            text=str(option),
            callback_data=(
                f"quiz:answer:{data['current_question_index']}:"
                f"{data['current_word_id']}:{option_index}"
            ),
        )
    builder.button(text="❌ Завершити", callback_data="quiz:cancel")
    builder.adjust(1)
    return builder.as_markup()


async def _restore_quiz_screen(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    """Restore the screen that was replaced by a confirmation prompt."""
    if callback.message is None:
        return
    current_state = await state.get_state()
    data = await state.get_data()
    if current_state == QuizStates.choosing_set.state:
        await _show_set_selection(callback, db)
    elif current_state == QuizStates.choosing_length.state:
        await present_ui(
            callback,
            f"📚 <b>{escape(str(data.get('quiz_set_label', 'Набір')))}</b>\n\n"
            "<b>2/3 — Кількість питань</b>\nОберіть кількість:",
            reply_markup=_length_keyboard(),
        )
    elif current_state == QuizStates.choosing_mode.state:
        await present_ui(
            callback,
            "<b>3/3 — Режим</b>\nОберіть режим:\n"
            "Рекомендовано: 🎲 Змішаний.",
            reply_markup=_mode_keyboard(),
        )
    elif data.get("current_status") == "awaiting":
        sent_message = await present_ui(
            callback,
            str(data.get("current_question_text", "Поточне питання")),
            reply_markup=_question_markup_from_state(data),
        )
        await _save_quiz_message_reference(state, sent_message or callback.message)
    elif data.get("current_status") == "answered":
        sent_message = await present_ui(
            callback,
            str(data.get("current_feedback_text", "Відповідь оцінено.")),
            reply_markup=_next_keyboard(int(data.get("current_question_index", 0))),
        )
        await _save_quiz_message_reference(state, sent_message or callback.message)


async def _show_next_question(
    target: Message | CallbackQuery, state: FSMContext, db: Database
) -> None:
    data = await state.get_data()
    selected_ids = [int(word_id) for word_id in data.get("selected_word_ids", [])]
    question_index = int(data.get("question_index", 0))
    mode = str(data.get("quiz_mode", MIXED))
    option_words = list(data.get("option_words", []))

    word: dict[str, Any] | None = None
    while question_index < len(selected_ids):
        word = await db.get_word(selected_ids[question_index])
        if word is not None:
            break
        question_index += 1
        await state.update_data(question_index=question_index)
    if word is None:
        await _finish_quiz(target, state)
        return

    same_set_words = [
        option_word
        for option_word in option_words
        if int(option_word["set_id"]) == int(word["set_id"])
    ]
    question = build_question(
        word=word,
        mode=mode,
        same_set_words=same_set_words,
        fallback_words=option_words,
        rng=random.SystemRandom(),
    )
    expected_value = (
        str(word["ukrainian"])
        if question.mode
        in (ENGLISH_UKRAINIAN_CHOICE, ENGLISH_UKRAINIAN_TEXT)
        else str(word["english"])
    )
    accepted_value = (
        str(word["accepted_ukrainian"])
        if question.mode
        in (ENGLISH_UKRAINIAN_CHOICE, ENGLISH_UKRAINIAN_TEXT)
        else str(word["accepted_english"])
    )
    await state.update_data(
        current_question_index=question_index,
        current_word_id=int(word["id"]),
        current_mode=question.mode,
        current_correct=question.correct_answer,
        current_expected_value=expected_value,
        current_accepted_value=accepted_value,
        current_options=question.options or [],
        current_status="awaiting",
    )
    await state.set_state(
        QuizStates.answering_text
        if question.is_text_answer
        else QuizStates.answering_choice
    )
    question_text = _format_question_text(
        question_index,
        len(selected_ids),
        word,
        question.mode,
    )
    await state.update_data(
        current_question_text=question_text,
        current_question_prompt=question.prompt,
        current_is_text=question.is_text_answer,
    )
    sent_message = await present_ui(
        target,
        question_text,
        reply_markup=_question_markup(question, question_index, int(word["id"])),
        bot=getattr(target, "bot", None),
    )
    await _save_quiz_message_reference(
        state,
        sent_message or (target.message if isinstance(target, CallbackQuery) else None),
    )


async def _finish_quiz(target: Message | CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    correct = int(data.get("correct", 0))
    wrong = int(data.get("wrong", 0))
    almost = int(data.get("almost_correct", 0))
    total = correct + wrong + almost
    accuracy = correct / total * 100 if total else 0
    session_xp = int(data.get("session_xp", 0))
    earned_xp = int(data.get("session_earned_xp", max(session_xp, 0)))
    lost_xp = int(data.get("session_lost_xp", max(-session_xp, 0)))
    net_xp = earned_xp - lost_xp
    total_xp = max(
        0,
        int(data.get("total_xp", int(data.get("session_start_xp", 0)) + net_xp)),
    )
    finish_level = level_for_xp(total_xp)
    finish_rank_icon, finish_rank_name = rank_for_level(finish_level)
    result_text = f"+{net_xp}" if net_xp >= 0 else f"−{abs(net_xp)}"
    finish_data = {
        "last_set_id": data.get("last_set_id", data.get("quiz_set_id")),
        "last_mode": data.get("last_mode", data.get("quiz_mode", MIXED)),
        "last_length": data.get("last_length", data.get("quiz_length", 5)),
    }
    await state.clear()
    await state.update_data(**finish_data)
    await state.set_state(QuizStates.finished)
    text = (
        "🏁 <b>Квіз завершено!</b>\n\n"
        f"✅ Правильних: <b>{correct}/{total}</b>\n"
        f"🟡 Майже правильних: <b>{almost}</b>\n"
        f"❌ Неправильних: <b>{wrong}</b>\n"
        f"📊 Точність: <b>{accuracy:.0f}%</b>\n"
        f"✨ Зароблено: <b>+{earned_xp} XP</b>\n"
        + (f"💔 Втрачено: <b>−{lost_xp} XP</b>\n" if lost_xp else "")
        + f"⚡ Результат: <b>{result_text} XP</b>\n"
        f"🔥 Серія: <b>{int(data.get('session_best_streak', 0))}</b>\n"
        f"⭐ Рівень <b>{finish_level}</b> · "
        f"{finish_rank_icon} {finish_rank_name}\n"
        f"✨ {total_xp} XP\n"
        f"{level_progress_bar(total_xp)} "
        f"{level_progress_percent(total_xp)}%\n"
        f"{level_progress_label(total_xp, bold_remaining=True)}"
    )
    await present_ui(
        target,
        text,
        reply_markup=_finish_keyboard(),
        bot=getattr(target, "bot", None),
    )


async def _answer_feedback(
    target: Message | CallbackQuery,
    state: FSMContext,
    db: Database,
    result: str,
    answer: str,
    distance: int | None = None,
    bot: Bot | None = None,
) -> bool:
    user_id = target.from_user.id if target.from_user else 0
    async with _ANSWER_LOCKS[user_id]:
        data = await state.get_data()
        if data.get("current_status") != "awaiting":
            return False
        await _answer_feedback_locked(
            target,
            state,
            db,
            result,
            answer,
            user_id=user_id,
            distance=distance,
            bot=bot,
            data=data,
        )
    return True


async def _answer_feedback_locked(
    target: Message | CallbackQuery,
    state: FSMContext,
    db: Database,
    result: str,
    answer: str,
    distance: int | None = None,
    bot: Bot | None = None,
    *,
    user_id: int,
    data: dict[str, object],
) -> None:
    word_id = int(data["current_word_id"])
    correct_answer = str(data["current_correct"])
    tracks_achievements = result in {"correct", "almost"}
    previous_user = await db.get_user(user_id) if tracks_achievements else None
    previous_learned_words = (
        await db.count_learned_words(user_id) if tracks_achievements else 0
    )
    if result == "correct":
        progress = await db.record_answer(user_id, word_id, correct=True, xp=10)
        counter_name = "correct"
        session_streak = int(data.get("session_streak", 0)) + 1
        session_best_streak = max(
            int(data.get("session_best_streak", 0)),
            session_streak,
        )
        feedback = (
            "✅ <b>Правильно!</b>\n"
            f"✨ +{int(progress['xp_awarded'])} XP\n"
            f"🔥 Серія: <b>{session_streak}</b>"
        )
    elif result == "almost":
        progress = await db.record_answer(
            user_id,
            word_id,
            correct=False,
            xp=5,
            preserve_streak=True,
        )
        counter_name = "almost_correct"
        session_streak = int(data.get("session_streak", 0))
        session_best_streak = int(data.get("session_best_streak", 0))
        error_count = int(distance or 0)
        if error_count == 1:
            spelling = "Помилка в написанні: <b>1 літера</b>"
        else:
            spelling = f"Помилки в написанні: <b>{error_count} літер</b>"
        feedback = (
            "🟡 <b>Майже правильно</b>\n"
            f"\nТвоя відповідь:\n<code>{escape(answer)}</code>\n"
            f"\nПравильно:\n<b>{escape(correct_answer)}</b>\n"
            f"\n{spelling}\n"
            f"\n✨ +{int(progress['xp_awarded'])} XP\n"
            f"🔥 Серія: <b>{session_streak}</b>"
        )
    else:
        progress = await db.record_answer(user_id, word_id, correct=False, xp=-3)
        counter_name = "wrong"
        session_streak = 0
        session_best_streak = int(data.get("session_best_streak", 0))
        penalty = f"💔 −{abs(int(progress['xp_awarded']))} XP"
        streak_lost = "🔥 Серію втрачено"
        if isinstance(target, CallbackQuery):
            feedback = (
                "❌ <b>Неправильно</b>\n"
                f"💔 −{abs(int(progress['xp_awarded']))} XP\n"
                f"{streak_lost}\n"
                f"Правильна відповідь: <b>{escape(correct_answer)}</b>"
            )
        else:
            feedback = (
                "❌ <b>Неправильно</b>\n"
                f"\nТвоя відповідь:\n<code>{escape(answer)}</code>\n"
                f"\nПравильно:\n<b>{escape(correct_answer)}</b>"
                f"\n\n{penalty}\n{streak_lost}"
            )
    new_achievements: list[str] = []
    if tracks_achievements:
        current_user = await db.get_user(user_id)
        current_learned_words = await db.count_learned_words(user_id)
        new_achievements = newly_unlocked_achievements(
            previous_user,
            previous_learned_words,
            current_user,
            current_learned_words,
        )
    if new_achievements:
        new_achievements = [
            achievement
            for achievement in new_achievements
            if not achievement.startswith("🔥 Серія")
        ]
    counts = {
        "correct": int(data.get("correct", 0)),
        "wrong": int(data.get("wrong", 0)),
        "almost_correct": int(data.get("almost_correct", 0)),
    }
    counts[counter_name] += 1
    await state.update_data(
        **counts,
        session_streak=session_streak,
        session_best_streak=session_best_streak,
        session_xp=int(data.get("session_xp", 0))
        + int(progress["xp_delta"]),
        session_earned_xp=int(data.get("session_earned_xp", 0))
        + max(0, int(progress["xp_delta"])),
        session_lost_xp=int(data.get("session_lost_xp", 0))
        + max(0, -int(progress["xp_delta"])),
        total_xp=int(progress["total_xp"]),
        current_status="answered",
    )
    await state.set_state(QuizStates.waiting_next)
    question_index = int(data["current_question_index"])
    if new_achievements:
        for achievement in new_achievements:
            feedback += f"\n\n🏅 Нове досягнення: {achievement}"
    feedback += "\n\n➡️ Натисніть кнопку, щоб продовжити."
    milestone = (
        streak_milestone_message(session_streak)
        if result == "correct"
        else None
    )
    if milestone:
        feedback += f"\n\n{milestone}"
    if bool(progress["level_up"]):
        current_level = int(progress["level"])
        current_rank_icon, current_rank_name = rank_for_level(current_level)
        previous_level = (
            level_for_xp(int(previous_user["total_xp"]))
            if previous_user is not None
            else current_level
        )
        previous_rank = rank_for_level(previous_level)
        rank_up = previous_rank != (current_rank_icon, current_rank_name)
        threshold_xp = threshold_for_level(current_level)
        feedback += (
            "\n\n🎉 <b>НОВИЙ РІВЕНЬ!</b>\n"
            f"⭐ Рівень <b>{current_level}</b>\n"
            + (
                f"{current_rank_icon} Новий ранг: {current_rank_name}\n"
                if rank_up
                else ""
            )
            + f"✨ {threshold_xp} XP подолано!\n"
            + (
                "🏆 Максимальний рівень!"
                if current_level >= MAX_LEVEL
                else f"🚀 Наступна ціль — Рівень {current_level + 1}"
            )
        )
    markup = _next_keyboard(question_index)
    await state.update_data(current_feedback_text=feedback)
    sent_message = await present_ui(
        target,
        feedback,
        reply_markup=markup,
        bot=bot,
    )
    await _save_quiz_message_reference(
        state,
        sent_message or (target.message if isinstance(target, CallbackQuery) else None),
    )


async def _skip_deleted_question(
    target: Message | CallbackQuery, state: FSMContext, db: Database
) -> None:
    """Skip a word removed by an admin after it was shown to the user."""
    data = await state.get_data()
    await state.update_data(question_index=int(data["current_question_index"]) + 1)
    await state.set_state(QuizStates.answering_choice)
    if isinstance(target, CallbackQuery):
        if target.message:
            await present_ui(target, "Це слово було видалено. Переходимо далі…")
    else:
        await target.answer("Це слово було видалено. Переходимо далі…")
    await _show_next_question(target, state, db)


@router.callback_query(F.data.startswith("quiz:answer:"))
async def handle_choice_answer(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    data = await state.get_data()
    parts = callback.data.split(":")
    if (
        len(parts) != 5
        or await state.get_state() != QuizStates.answering_choice.state
        or data.get("current_status") != "awaiting"
        or str(data.get("current_question_index")) != parts[2]
        or str(data.get("current_word_id")) != parts[3]
    ):
        await callback.answer("Це питання вже оцінене або більше не активне.", show_alert=True)
        return
    try:
        option_index = int(parts[4])
        options = list(data.get("current_options", []))
        answer = str(options[option_index])
    except (IndexError, ValueError, TypeError):
        await callback.answer("Варіант відповіді більше не доступний.", show_alert=True)
        return
    if await db.get_word(int(parts[3])) is None:
        await _skip_deleted_question(callback, state, db)
        await callback.answer()
        return
    expected = str(data["current_expected_value"])
    accepted = str(data.get("current_accepted_value") or "")
    result = (
        "correct"
        if normalize_term(answer) in answer_variants(expected, accepted)
        else "wrong"
    )
    await _answer_feedback(callback, state, db, result, answer)
    await callback.answer()


@router.message(QuizStates.answering_text)
async def handle_text_answer(
    message: Message, state: FSMContext, db: Database, bot: Bot
) -> None:
    data = await state.get_data()
    if data.get("current_status") != "awaiting":
        return
    if message.from_user is None:
        return
    if await db.get_word(int(data["current_word_id"])) is None:
        await _skip_deleted_question(message, state, db)
        return
    evaluation = evaluate_text_answer(
        message.text or "",
        str(data["current_expected_value"]),
        str(data.get("current_accepted_value") or ""),
    )
    await _answer_feedback(
        message,
        state,
        db,
        evaluation.result,
        message.text or "",
        distance=evaluation.distance,
        bot=bot,
    )


@router.callback_query(F.data.startswith("quiz:next:"))
async def handle_next_question(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    data = await state.get_data()
    question_index = callback.data.split(":")[-1]
    if (
        await state.get_state() != QuizStates.waiting_next.state
        or
        data.get("current_status") != "answered"
        or str(data.get("current_question_index")) != question_index
    ):
        await callback.answer("Ця кнопка більше не активна.", show_alert=True)
        return
    await state.update_data(question_index=int(question_index) + 1)
    await state.set_state(QuizStates.answering_choice)
    await _show_next_question(callback, state, db)
    await callback.answer()


@router.callback_query(F.data.startswith("quiz:restart:"))
async def handle_restart_confirmation(
    callback: CallbackQuery, state: FSMContext, db: Database, bot: Bot
) -> None:
    data = await state.get_data()
    if await state.get_state() != QuizStates.restart_confirmation.state:
        await callback.answer("Це підтвердження більше не активне.", show_alert=True)
        return

    action = callback.data.removeprefix("quiz:restart:")
    previous_state = data.get("restart_previous_state")
    if action in {"continue", "cancel"}:
        await state.set_state(previous_state)
        if callback.message:
            await callback.message.edit_text(
                "✅ Квіз продовжено." if action == "continue" else "Квіз не змінено."
            )
        await callback.answer()
        return

    if action == "new":
        await _remove_saved_quiz_keyboard(state, bot)
        await state.clear()
        await state.set_state(QuizStates.choosing_set)
        await _show_set_selection(callback, db)
        await callback.answer()
        return

    await callback.answer("Невідома дія.", show_alert=True)


@router.callback_query(F.data == "quiz:cancel")
async def cancel_quiz(callback: CallbackQuery, state: FSMContext) -> None:
    logger.info(
        "Quiz callback received: handler=cancel_quiz callback_data=%s state=%s",
        callback.data,
        await state.get_state(),
    )
    current_state = await state.get_state()
    if current_state in QUIZ_SETUP_STATE_NAMES:
        await state.clear()
        await show_main_menu(callback)
        await callback.answer()
        return
    if current_state not in {quiz_state.state for quiz_state in ACTIVE_QUIZ_STATES}:
        await callback.answer("Цей квіз уже не активний.", show_alert=True)
        return
    await state.update_data(cancel_previous_state=current_state)
    await state.set_state(QuizStates.cancel_confirmation)
    if callback.message:
        await callback.message.edit_text(
            "Завершити поточний квіз?",
            reply_markup=_cancel_confirmation_keyboard(),
        )
    await callback.answer()


@router.callback_query(F.data == "quiz:cancel:confirm")
async def confirm_cancel_quiz(callback: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != QuizStates.cancel_confirmation.state:
        await callback.answer("Це підтвердження більше не активне.", show_alert=True)
        return
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()


@router.callback_query(F.data == "quiz:cancel:resume")
async def resume_cancelled_quiz(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    data = await state.get_data()
    if await state.get_state() != QuizStates.cancel_confirmation.state:
        await callback.answer("Це підтвердження більше не активне.", show_alert=True)
        return
    previous_state = data.get("cancel_previous_state")
    await state.set_state(previous_state)
    await _restore_quiz_screen(callback, state, db)
    await callback.answer()


@router.callback_query(F.data == "quiz:retry")
async def retry_quiz(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    set_id = data.get("last_set_id")
    mode = str(data.get("last_mode", MIXED))
    length = int(data.get("last_length", 5))
    await state.clear()
    await _begin_quiz(callback, state, db, set_id, mode, length)
    await callback.answer()


@router.callback_query(F.data == "quiz:new")
async def new_quiz(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await state.set_state(QuizStates.choosing_set)
    await _show_set_selection(callback, db)
    await callback.answer()


@router.callback_query(F.data == "quiz:profile")
async def quiz_profile(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await _show_profile(callback, db)
    await callback.answer()


@router.callback_query(F.data == "quiz:sets")
async def quiz_sets(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await _render_set_list(callback, db, page=0, admin=False)
    await callback.answer()


@router.callback_query(F.data == "quiz:ranking")
async def quiz_ranking(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    await state.clear()
    await present_ui(
        callback,
        ranking_text(await db.get_ranking(), callback.from_user.id),
        reply_markup=_ranking_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "quiz:menu")
async def quiz_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()