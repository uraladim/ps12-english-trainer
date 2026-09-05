"""Reply-keyboard menu actions outside the quiz engine."""

from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from telegram_bot.achievements import ACHIEVEMENT_TOTAL, unlocked_achievements
from telegram_bot.database import Database
from telegram_bot.navigation import clear_quiz_setup
from telegram_bot.keyboards import main_menu_keyboard
from telegram_bot.progress import (
    MAX_LEVEL,
    level_for_xp,
    level_progress_bar,
    level_progress_label,
    level_progress_percent,
    rank_for_level,
)
from telegram_bot.ui import present_ui

router = Router(name=__name__)


def _display_name(user: dict[str, object]) -> str:
    """Return a safe display name without exposing internal identifiers."""
    first_name = str(user.get("first_name") or "").strip()
    last_name = str(user.get("last_name") or "").strip()
    name = " ".join(part for part in (first_name, last_name) if part)
    if name:
        return escape(name)
    username = str(user.get("username") or "").strip().lstrip("@")
    return escape(f"@{username}" if username else "Користувач")


def profile_text(user: dict[str, object], learned_words: int = 0) -> str:
    """Render the compact persisted profile screen."""
    correct = int(user["correct_answers"])
    wrong = int(user["wrong_answers"])
    total_answers = correct + wrong
    accuracy = (correct / total_answers * 100) if total_answers else 0
    total_xp = int(user["total_xp"])
    level = level_for_xp(total_xp)
    rank_icon, rank_name = rank_for_level(level)
    achievements = unlocked_achievements(user, learned_words)
    text = (
        f"👤 <b>{_display_name(user)}</b>\n\n"
        f"⭐ Рівень {level} · {rank_icon} {rank_name}\n"
        f"✨ {total_xp} XP\n"
        f"{level_progress_bar(total_xp)} "
        f"{level_progress_percent(total_xp)}%\n"
        f"{level_progress_label(total_xp)}\n\n"
        f"🔥 Поточна серія: {int(user['current_streak'])}\n"
        f"🏆 Рекорд: {int(user['best_streak'])}\n\n"
        f"📚 Вивчено слів: {int(learned_words)}\n"
        f"🎯 Відповідей: {total_answers}\n"
        f"✅ Правильних: {correct}\n"
        f"📊 Точність: {accuracy:.1f}%\n\n"
        f"🏅 Досягнення: {len(achievements)}/{ACHIEVEMENT_TOTAL}"
    )
    if achievements:
        text += f"\n{' · '.join(achievements)}"
    return text


def ranking_text(
    users: list[dict[str, object]],
    current_user_id: int | None,
    limit: int = 10,
) -> str:
    """Render a deterministic top-users leaderboard and current-user position."""
    ordered = sorted(
        users,
        key=lambda user: (
            -max(0, int(user.get("total_xp", 0))),
            str(user.get("first_name") or "").casefold(),
            str(user.get("last_name") or "").casefold(),
            int(user.get("telegram_id", 0)),
        ),
    )
    top_users = ordered[:limit]
    lines = ["🏆 <b>Рейтинг PS-12</b>"]
    if not ordered:
        return "\n\n".join(lines + ["Поки що немає учасників."])

    rows: list[str] = []
    medals = ("🥇", "🥈", "🥉")
    for index, user in enumerate(top_users, start=1):
        prefix = medals[index - 1] if index <= len(medals) else f"{index}."
        xp = max(0, int(user.get("total_xp", 0)))
        level = level_for_xp(xp)
        rank_icon, rank_name = rank_for_level(level)
        is_current = (
            current_user_id is not None
            and int(user.get("telegram_id", -1)) == int(current_user_id)
        )
        marker = " (Ви)" if is_current else ""
        rank_suffix = f" • {rank_icon} {rank_name}" if xp >= 100 else ""
        rows.append(f"{prefix} {_display_name(user)}{marker} — {xp} XP{rank_suffix}")

    sections = [lines[0], "\n".join(rows)]
    if current_user_id is not None:
        current_position = next(
            (
                index
                for index, user in enumerate(ordered, start=1)
                if int(user.get("telegram_id", -1)) == int(current_user_id)
            ),
            None,
        )
        if current_position is not None:
            current = ordered[current_position - 1]
            current_xp = max(0, int(current.get("total_xp", 0)))
            current_level = level_for_xp(current_xp)
            current_rank_icon, current_rank_name = rank_for_level(current_level)
            sections.append(
                "\n".join(
                    [
                        "──────────",
                        f"👤 Ви: #{current_position}",
                        f"✨ {current_xp} XP · ⭐ Рівень {current_level}",
                        f"{current_rank_icon} {current_rank_name}",
                        *(
                            [level_progress_label(current_xp)]
                            if current_level >= MAX_LEVEL
                            else []
                        ),
                    ]
                )
            )
    return "\n\n".join(sections)


def _profile_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Оновити", callback_data="menu:profile")
    builder.button(text="🏠 Головне меню", callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


def _ranking_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Оновити", callback_data="menu:ranking")
    builder.button(text="🏠 Головне меню", callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


async def show_main_menu(
    target: Message | CallbackQuery,
    *,
    bot: Bot | None = None,
) -> None:
    """Show one main-menu UI message and keep the reply keyboard available."""
    await present_ui(
        target,
        "🏠 <b>Головне меню</b>\n\nОберіть дію:",
        reply_markup=main_menu_keyboard(),
        bot=bot,
        force_new=isinstance(target, CallbackQuery),
    )


async def _show_profile(
    target: Message | CallbackQuery,
    db: Database,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    if state is not None:
        await clear_quiz_setup(state)
    user_id = target.from_user.id if target.from_user else None
    if user_id is None:
        return
    user = await db.get_user(user_id)
    if user is None:
        await present_ui(target, "Профіль ще не створено. Надішліть /start.", bot=bot)
        return
    learned_words = await db.count_learned_words(user_id)
    await present_ui(
        target,
        profile_text(user, learned_words),
        reply_markup=_profile_keyboard(),
        bot=bot,
    )


@router.message(F.text == "👤 Мій профіль")
async def handle_profile(
    message: Message,
    db: Database,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    """Show persisted user progress."""
    await _show_profile(message, db, state, bot)


@router.callback_query(F.data == "menu:profile")
async def refresh_profile(
    callback: CallbackQuery, db: Database, state: FSMContext
) -> None:
    await _show_profile(callback, db, state)
    await callback.answer()


@router.message(F.text == "🏆 Рейтинг")
async def handle_ranking(
    message: Message,
    db: Database,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    if state is not None:
        await clear_quiz_setup(state)
    current_user_id = message.from_user.id if message.from_user else None
    await present_ui(
        message,
        ranking_text(await db.get_ranking(), current_user_id),
        reply_markup=_ranking_keyboard(),
        bot=bot,
    )


@router.callback_query(F.data == "menu:ranking")
async def refresh_ranking(
    callback: CallbackQuery, db: Database, state: FSMContext
) -> None:
    await clear_quiz_setup(state)
    await present_ui(
        callback,
        ranking_text(await db.get_ranking(), callback.from_user.id),
        reply_markup=_ranking_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "menu:main")
async def handle_main_menu_callback(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()