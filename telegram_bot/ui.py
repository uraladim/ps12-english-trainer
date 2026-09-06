"""Safe single-screen presentation helpers for bot-owned UI messages."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

logger = logging.getLogger(__name__)

_last_ui_messages: dict[tuple[int, int], int] = {}


def _target_key(target: Message | CallbackQuery) -> tuple[int, int] | None:
    user = getattr(target, "from_user", None)
    if user is None:
        return None
    message = target.message if isinstance(target, CallbackQuery) else target
    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    user_id = getattr(user, "id", None)
    if chat_id is None or user_id is None:
        return None
    return int(chat_id), int(user_id)


def remember_ui_message(message: Any, user_id: int | None = None) -> None:
    """Remember a bot message when its chat and sender are available."""
    message_id = getattr(message, "message_id", None)
    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    if message_id is None or chat_id is None or user_id is None:
        return
    _last_ui_messages[(int(chat_id), int(user_id))] = int(message_id)


def clear_ui_message(target: Message | CallbackQuery) -> None:
    key = _target_key(target)
    if key is not None:
        _last_ui_messages.pop(key, None)


def _is_not_modified(error: TelegramBadRequest) -> bool:
    return "not modified" in str(error).casefold()


async def safe_edit_message(
    message: Message,
    text: str,
    reply_markup: Any | None = None,
) -> bool:
    """Edit a bot message and treat stale/already-equal messages as harmless."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
        return True
    except TelegramBadRequest as exc:
        if _is_not_modified(exc):
            return True
        logger.info("UI message could not be edited: %s", exc)
        return False


async def safe_delete_message(message: Message | None) -> bool:
    if message is None:
        return False
    delete = getattr(message, "delete", None)
    if not callable(delete):
        return False
    try:
        await delete()
        return True
    except TelegramBadRequest as exc:
        logger.info("UI message was already unavailable: %s", exc)
        return False


async def present_ui(
    target: Message | CallbackQuery,
    text: str,
    reply_markup: Any | None = None,
    *,
    bot: Bot | None = None,
    force_new: bool = False,
) -> Message | None:
    """Edit the current UI message or safely replace it with one new message."""
    key = _target_key(target)
    current = target.message if isinstance(target, CallbackQuery) else None

    if isinstance(target, CallbackQuery):
        if current is not None and not force_new:
            if await safe_edit_message(current, text, reply_markup):
                if key is not None and current.message_id is not None:
                    _last_ui_messages[key] = int(current.message_id)
                return current
        if current is not None:
            await safe_delete_message(current)
        if current is None:
            return None
        try:
            sent = await current.answer(text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            logger.info("Replacement UI message could not be sent: %s", exc)
            return None
        message_id = getattr(sent, "message_id", None)
        if message_id is not None and key is not None:
            _last_ui_messages[key] = int(message_id)
        return sent

    active_bot = bot or getattr(target, "bot", None)
    if not force_new and active_bot is not None and key is not None:
        previous_id = _last_ui_messages.get(key)
        if previous_id is not None:
            try:
                await active_bot.edit_message_text(
                    chat_id=key[0],
                    message_id=previous_id,
                    text=text,
                    reply_markup=reply_markup,
                )
                await safe_delete_message(target)
                return None
            except TelegramBadRequest as exc:
                if _is_not_modified(exc):
                    await safe_delete_message(target)
                    return None
                logger.info("Previous UI message could not be edited: %s", exc)
                try:
                    await active_bot.delete_message(
                        chat_id=key[0],
                        message_id=previous_id,
                    )
                except TelegramBadRequest as delete_exc:
                    logger.info("Previous UI message was already gone: %s", delete_exc)
                _last_ui_messages.pop(key, None)

    try:
        sent = await target.answer(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        logger.info("New UI message could not be sent: %s", exc)
        return None
    message_id = getattr(sent, "message_id", None)
    if message_id is not None and key is not None:
        _last_ui_messages[key] = int(message_id)
    await safe_delete_message(target)
    return sent