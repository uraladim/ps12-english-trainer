"""Middleware that keeps the user registry current."""

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

from telegram_bot.database import Database


class UserRegistrationMiddleware(BaseMiddleware):
    """Register or refresh users before each message and callback is handled."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        database = data.get("db")
        if isinstance(user, User) and isinstance(database, Database):
            await database.upsert_user(
                telegram_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
            )
        return await handler(event, data)