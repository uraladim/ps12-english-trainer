"""Vocabulary set browsing and admin set management views."""

from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from telegram_bot.access import is_admin
from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.handlers.menu import show_main_menu
from telegram_bot.keyboards import main_menu_keyboard
from telegram_bot.navigation import clear_quiz_setup
from telegram_bot.ui import present_ui, safe_edit_message

router = Router(name=__name__)

SET_PAGE_SIZE = 6
WORD_PAGE_SIZE = 8


def _page(value: str | None) -> int:
    try:
        return max(0, int(value or "0"))
    except ValueError:
        return 0


def _set_list_keyboard(
    word_sets: list[dict[str, object]], page: int, total: int, admin: bool
):
    builder = InlineKeyboardBuilder()
    for word_set in word_sets:
        prefix = "admin:set" if admin else "user:set"
        builder.button(
            text=f"📚 {word_set['name']} ({word_set['word_count']})",
            callback_data=f"{prefix}:{word_set['id']}",
        )
    last_page = max(0, (total - 1) // SET_PAGE_SIZE)
    if page > 0:
        prefix = "admin:sets" if admin else "user:sets"
        builder.button(text="⬅️ Назад", callback_data=f"{prefix}:{page - 1}")
    if page < last_page:
        prefix = "admin:sets" if admin else "user:sets"
        builder.button(text="➡️ Далі", callback_data=f"{prefix}:{page + 1}")
    if admin:
        builder.button(
            text="🔄 Оновити",
            callback_data=f"admin:sets:refresh:{page}",
        )
        builder.button(text="⬅️ Назад", callback_data="admin:menu")
    else:
        builder.button(
            text="🔄 Оновити",
            callback_data=f"user:sets:refresh:{page}",
        )
        builder.button(text="🏠 Головне меню", callback_data="user:menu")
    builder.adjust(1)
    return builder.as_markup()


async def _render_set_list(
    target: Message | CallbackQuery,
    db: Database,
    page: int,
    admin: bool,
    bot: Bot | None = None,
) -> None:
    total = await db.count_word_sets()
    page = min(page, max(0, (total - 1) // SET_PAGE_SIZE))
    word_sets = await db.list_word_sets(
        limit=SET_PAGE_SIZE, offset=page * SET_PAGE_SIZE
    )
    title = "📚 <b>Набори</b>" if admin else "📚 <b>Набори слів</b>"
    if not word_sets:
        text = f"{title}\n\nПоки що немає наборів."
    else:
        text = f"{title}\n\nОберіть набір:"
    markup = _set_list_keyboard(word_sets, page, total, admin)
    await present_ui(
        target,
        text,
        reply_markup=markup,
        bot=bot,
    )


@router.message(F.text == "📚 Набори слів")
async def handle_user_sets(
    message: Message,
    db: Database,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    if state is not None:
        await clear_quiz_setup(state)
    await _render_set_list(message, db, page=0, admin=False, bot=bot)


@router.callback_query(F.data == "user:sets")
async def handle_user_sets_callback(callback: CallbackQuery, db: Database) -> None:
    await _render_set_list(callback, db, page=0, admin=False)
    await callback.answer()


@router.callback_query(F.data == "user:menu")
async def handle_user_main_menu(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()


@router.callback_query(F.data.startswith("user:sets:"))
async def handle_user_sets_page(callback: CallbackQuery, db: Database) -> None:
    await _render_set_list(callback, db, _page(callback.data.split(":")[-1]), admin=False)
    await callback.answer()


def _set_detail_keyboard(set_id: int, word_count: int, admin: bool):
    builder = InlineKeyboardBuilder()
    prefix = "admin" if admin else "user"
    builder.button(
        text=f"📖 Слова ({word_count})",
        callback_data=f"{prefix}:setwords:{set_id}:0",
    )
    builder.button(text="🔄 Оновити", callback_data=f"{prefix}:set:refresh:{set_id}")
    if admin:
        builder.button(text="✏️ Перейменувати", callback_data=f"admin:rename:{set_id}")
        builder.button(text="➕ Додати слова", callback_data=f"admin:add_words:{set_id}")
        builder.button(text="🗑 Видалити набір", callback_data=f"admin:setdelete:{set_id}")
        builder.button(text="⬅️ Назад", callback_data="admin:sets:0")
    else:
        builder.button(text="⬅️ Назад", callback_data="user:sets:0")
        builder.button(text="🏠 Головне меню", callback_data="user:menu")
    builder.adjust(1)
    return builder.as_markup()


async def _render_set_detail(
    target: CallbackQuery, db: Database, set_id: int, admin: bool
) -> None:
    word_set = await db.get_word_set(set_id)
    if word_set is None:
        text = "Набір не знайдено."
        if target.message:
            await target.message.edit_text(text)
        return
    name = escape(str(word_set["name"]))
    description = escape(str(word_set["description"] or ""))
    text = f"📚 <b>{name}</b>\n\n📖 Слів: <b>{word_set['word_count']}</b>"
    if description:
        text += f"\n📝 {description}"
    await present_ui(
        target,
        text,
        reply_markup=_set_detail_keyboard(
            int(word_set["id"]), int(word_set["word_count"]), admin
        )
    )


@router.callback_query(F.data.regexp(r"^user:set:\d+$"))
async def handle_user_set(callback: CallbackQuery, db: Database) -> None:
    await _render_set_detail(callback, db, int(callback.data.split(":")[-1]), admin=False)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^user:set:refresh:\d+$"))
async def refresh_user_set(callback: CallbackQuery, db: Database) -> None:
    await _render_set_detail(callback, db, int(callback.data.split(":")[-1]), admin=False)
    await callback.answer()


def _word_page_keyboard(set_id: int, page: int, total: int, admin: bool):
    builder = InlineKeyboardBuilder()
    last_page = max(0, (total - 1) // WORD_PAGE_SIZE)
    prefix = "admin:setwords" if admin else "user:setwords"
    if page > 0:
        builder.button(
            text="⬅️",
            callback_data=f"{prefix}:{set_id}:{page - 1}",
        )
    if page < last_page:
        builder.button(
            text="➡️",
            callback_data=f"{prefix}:{set_id}:{page + 1}",
        )
    back = "admin:set" if admin else "user:set"
    builder.button(text="⬅️ Назад", callback_data=f"{back}:{set_id}")
    if not admin:
        builder.button(text="🏠 Головне меню", callback_data="user:menu")
    builder.adjust(2)
    return builder.as_markup()


async def _render_words(
    target: CallbackQuery, db: Database, set_id: int, page: int, admin: bool
) -> None:
    word_set = await db.get_word_set(set_id)
    if word_set is None:
        if target.message:
            await target.message.edit_text("Набір не знайдено.")
        return
    total = int(word_set["word_count"])
    page = min(page, max(0, (total - 1) // WORD_PAGE_SIZE))
    words = await db.get_words(set_id, WORD_PAGE_SIZE, page * WORD_PAGE_SIZE)
    lines = [
        f"{index}. <b>{escape(str(word['english']))}</b> — "
        f"{escape(str(word['ukrainian']))}"
        for index, word in enumerate(words, start=page * WORD_PAGE_SIZE + 1)
    ]
    text = (
        f"📖 <b>{escape(str(word_set['name']))}</b>\n"
        f"Слова: {page * WORD_PAGE_SIZE + 1 if words else 0}–"
        f"{page * WORD_PAGE_SIZE + len(words)} із {total}\n\n"
        + ("\n".join(lines) if lines else "У цьому наборі ще немає слів.")
    )
    builder = InlineKeyboardBuilder()
    if admin:
        for word in words:
            label = str(word["english"])
            if len(label) > 35:
                label = f"{label[:32]}..."
            builder.button(
                text=f"🗑 {label}",
                callback_data=f"admin:worddel:{word['id']}:{set_id}:{page}",
            )
    navigation = _word_page_keyboard(set_id, page, total, admin)
    for row in navigation.inline_keyboard:
        for button in row:
            builder.add(button)
    builder.adjust(1)
    await present_ui(
        target,
        text,
        reply_markup=builder.as_markup(),
        bot=getattr(target, "bot", None),
    )


@router.callback_query(F.data.startswith("user:setwords:"))
async def handle_user_words(callback: CallbackQuery, db: Database) -> None:
    _, _, set_id, page = callback.data.split(":")
    await _render_words(callback, db, int(set_id), _page(page), admin=False)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:sets:"))
async def handle_admin_sets(callback: CallbackQuery, db: Database, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await _render_set_list(callback, db, _page(callback.data.split(":")[-1]), admin=True)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin:set:\d+$"))
async def handle_admin_set(callback: CallbackQuery, db: Database, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await _render_set_detail(callback, db, int(callback.data.split(":")[-1]), admin=True)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin:set:refresh:\d+$"))
async def refresh_admin_set(
    callback: CallbackQuery, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await _render_set_detail(callback, db, int(callback.data.split(":")[-1]), admin=True)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:setwords:"))
async def handle_admin_words(callback: CallbackQuery, db: Database, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    _, _, set_id, page = callback.data.split(":")
    await _render_words(callback, db, int(set_id), _page(page), admin=True)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:worddel:"))
async def handle_admin_word_delete(
    callback: CallbackQuery, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    _, _, word_id, set_id, page = callback.data.split(":")
    deleted = await db.delete_word(int(word_id))
    await callback.answer("Слово видалено." if deleted else "Слово вже видалене.")
    await _render_words(callback, db, int(set_id), _page(page), admin=True)