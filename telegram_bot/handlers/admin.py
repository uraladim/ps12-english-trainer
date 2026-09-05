"""Administrator commands, FSM flows, and import previews."""

from dataclasses import asdict
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from telegram_bot.access import is_admin
from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.importer import ImportResult, parse_bulk_text
from telegram_bot.keyboards import admin_menu_keyboard, import_preview_keyboard
from telegram_bot.handlers.menu import show_main_menu
from telegram_bot.ui import present_ui

router = Router(name=__name__)


class AdminStates(StatesGroup):
    waiting_set_name = State()
    waiting_set_words = State()
    waiting_rename = State()
    waiting_add_words = State()


def _entries_from_data(data: dict[str, object]) -> list[tuple[str, str, str, str]]:
    raw_entries = data.get("entries", [])
    return [
        (
            str(entry["english"]),
            str(entry["ukrainian"]),
            str(entry["accepted_english"]),
            str(entry["accepted_ukrainian"]),
        )
        for entry in raw_entries
    ]


def _preview_text(
    set_name: str, recognized_count: int, duplicate_count: int, invalid_lines: list[dict]
) -> str:
    text = (
        f"📚 Набір: <b>{escape(set_name)}</b>\n"
        f"🔎 Знайдено: <b>{recognized_count}</b>\n"
        f"⚠️ Дублікатів: <b>{duplicate_count}</b>\n"
        f"❌ Не вдалося розпізнати: <b>{len(invalid_lines)}</b>"
    )
    if invalid_lines:
        text += "\n\n<b>Проблемні рядки:</b>"
        for invalid in invalid_lines:
            text += (
                f"\n• Рядок {invalid['line_number']}: "
                f"<code>{escape(str(invalid['text']))}</code> — "
                f"{escape(str(invalid['reason']))}"
            )
    return text


def _result_data(result: ImportResult) -> dict[str, object]:
    return {
        "entries": [asdict(entry) for entry in result.entries],
        "recognized_count": result.recognized_count,
        "duplicate_count": result.duplicate_count,
        "invalid_lines": [asdict(line) for line in result.invalid_lines],
    }


async def _admin_message_denied(message: Message) -> None:
    await message.answer("⛔ Доступ заборонено.")


@router.message(Command("admin"))
async def handle_admin(
    message: Message,
    settings: Settings,
    state: FSMContext | None = None,
    bot: Bot | None = None,
) -> None:
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _admin_message_denied(message)
        return
    if state is not None:
        await state.clear()
    await present_ui(
        message,
        "⚙️ <b>Панель адміністратора</b>\n\nОберіть дію:",
        reply_markup=admin_menu_keyboard(),
        bot=bot,
    )


@router.callback_query(F.data == "admin:menu")
async def handle_admin_menu(
    callback: CallbackQuery, settings: Settings, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await state.clear()
    await present_ui(
        callback,
        "⚙️ <b>Панель адміністратора</b>\n\nОберіть дію:",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:main")
async def handle_admin_main_menu(
    callback: CallbackQuery, settings: Settings, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()


@router.callback_query(F.data == "admin:add_set")
async def start_add_set(
    callback: CallbackQuery, state: FSMContext, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_set_name)
    await present_ui(callback, "Введіть назву нового набору слів:")
    await callback.answer()


@router.message(AdminStates.waiting_set_name)
async def receive_set_name(
    message: Message,
    state: FSMContext,
    settings: Settings,
    bot: Bot | None = None,
) -> None:
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _admin_message_denied(message)
        await state.clear()
        return
    name = (message.text or "").strip()
    if not name:
        await present_ui(
            message,
            "Назва не може бути порожньою. Спробуйте ще раз:",
            bot=bot,
        )
        return
    await state.update_data(set_name=name)
    await state.set_state(AdminStates.waiting_set_words)
    await present_ui(
        message,
        "Тепер надішліть слова одним повідомленням — кожен рядок у форматі "
        "English - Ukrainian."
        ,
        bot=bot,
    )


@router.message(AdminStates.waiting_set_words)
async def receive_set_words(
    message: Message,
    state: FSMContext,
    settings: Settings,
    bot: Bot | None = None,
) -> None:
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _admin_message_denied(message)
        await state.clear()
        return
    result = parse_bulk_text(message.text or "")
    data = await state.get_data()
    await state.update_data(**_result_data(result))
    await present_ui(
        message,
        _preview_text(
            str(data["set_name"]),
            result.recognized_count,
            result.duplicate_count,
            [asdict(line) for line in result.invalid_lines],
        ),
        reply_markup=import_preview_keyboard("new"),
        bot=bot,
    )


@router.callback_query(F.data == "admin:import:new")
async def import_new_set(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    data = await state.get_data()
    entries = _entries_from_data(data)
    if not entries:
        await callback.answer("Немає коректних слів для імпорту.", show_alert=True)
        return
    if callback.message is None:
        return
    set_id = await db.create_word_set(
        name=str(data["set_name"]),
        description="",
        created_by=callback.from_user.id,
        entries=entries,
    )
    await state.clear()
    await present_ui(
        callback,
        f"✅ Набір <b>{escape(str(data['set_name']))}</b> створено. "
        f"Імпортовано слів: <b>{len(entries)}</b>.\nID набору: <code>{set_id}</code>",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer("Імпорт завершено.")


@router.callback_query(F.data == "admin:import:cancel")
async def cancel_import(
    callback: CallbackQuery, state: FSMContext, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await state.clear()
    await present_ui(callback, "❌ Імпорт скасовано.", reply_markup=admin_menu_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("admin:rename:"))
async def start_rename(
    callback: CallbackQuery, state: FSMContext, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    set_id = int(callback.data.split(":")[-1])
    await state.set_state(AdminStates.waiting_rename)
    await state.update_data(set_id=set_id)
    await present_ui(callback, "Введіть нову назву набору:")
    await callback.answer()


@router.message(AdminStates.waiting_rename)
async def receive_rename(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
    bot: Bot | None = None,
) -> None:
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _admin_message_denied(message)
        await state.clear()
        return
    name = (message.text or "").strip()
    if not name:
        await present_ui(
            message,
            "Назва не може бути порожньою. Спробуйте ще раз:",
            bot=bot,
        )
        return
    data = await state.get_data()
    renamed = await db.rename_word_set(int(data["set_id"]), name)
    await state.clear()
    await present_ui(
        message,
        "✅ Набір перейменовано." if renamed else "Набір не знайдено.",
        reply_markup=admin_menu_keyboard(),
        bot=bot,
    )


@router.callback_query(F.data.startswith("admin:add_words:"))
async def start_add_words(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    set_id = int(callback.data.split(":")[-1])
    if await db.get_word_set(set_id) is None:
        await callback.answer("Набір не знайдено.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_add_words)
    await state.update_data(set_id=set_id)
    await present_ui(callback, "Надішліть додаткові слова одним повідомленням:")
    await callback.answer()


@router.message(AdminStates.waiting_add_words)
async def receive_add_words(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
    bot: Bot | None = None,
) -> None:
    if message.from_user is None or not is_admin(message.from_user.id, settings):
        await _admin_message_denied(message)
        await state.clear()
        return
    data = await state.get_data()
    set_id = int(data["set_id"])
    word_set = await db.get_word_set(set_id)
    if word_set is None:
        await state.clear()
        await present_ui(message, "Набір не знайдено.", bot=bot)
        return
    result = parse_bulk_text(message.text or "", await db.get_word_keys(set_id))
    await state.update_data(**_result_data(result), set_name=str(word_set["name"]))
    await present_ui(
        message,
        _preview_text(
            str(word_set["name"]),
            result.recognized_count,
            result.duplicate_count,
            [asdict(line) for line in result.invalid_lines],
        ),
        reply_markup=import_preview_keyboard("add"),
        bot=bot,
    )


@router.callback_query(F.data == "admin:import:add")
async def import_more_words(
    callback: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    data = await state.get_data()
    entries = _entries_from_data(data)
    if not entries:
        await callback.answer("Немає нових коректних слів.", show_alert=True)
        return
    inserted, _ = await db.add_words(int(data["set_id"]), entries)
    await state.clear()
    await present_ui(
        callback,
        f"✅ Додано нових слів: <b>{inserted}</b>.",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer("Імпорт завершено.")


@router.callback_query(F.data.startswith("admin:setdelete:confirm:"))
async def confirm_delete_set(
    callback: CallbackQuery, db: Database, settings: Settings
) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    set_id = int(callback.data.split(":")[-1])
    deleted = await db.delete_word_set(set_id)
    await present_ui(
        callback,
        "✅ Набір і всі його слова видалено." if deleted else "Набір не знайдено.",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:setdelete:cancel:"))
async def cancel_delete_set(callback: CallbackQuery, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await present_ui(
        callback,
        "Видалення скасовано.",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:setdelete:"))
async def request_delete_set(callback: CallbackQuery, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    set_id = int(callback.data.split(":")[-1])
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Так, видалити", callback_data=f"admin:setdelete:confirm:{set_id}")
    builder.button(text="❌ Скасувати", callback_data=f"admin:setdelete:cancel:{set_id}")
    builder.adjust(1)
    await present_ui(
        callback,
        "⚠️ Ви впевнені, що хочете видалити набір і всі його слова?",
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:stats")
async def handle_stats(callback: CallbackQuery, db: Database, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    stats = await db.get_admin_stats()
    await present_ui(
        callback,
        "📊 <b>Статистика</b>\n\n"
        f"Користувачів: <b>{stats['users']}</b>\n"
        f"Наборів слів: <b>{stats['word_sets']}</b>\n"
        f"Слів: <b>{stats['words']}</b>",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:settings")
async def handle_settings(callback: CallbackQuery, settings: Settings) -> None:
    if not is_admin(callback.from_user.id, settings):
        await callback.answer("Доступ заборонено.", show_alert=True)
        return
    await present_ui(
        callback,
        "⚙️ <b>Налаштування</b>\n\n"
        "Налаштування квізів будуть додані в наступній фазі.",
        reply_markup=admin_menu_keyboard(),
    )
    await callback.answer()