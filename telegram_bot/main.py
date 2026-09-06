"""Bot entrypoint."""

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from telegram_bot.config import Settings
from telegram_bot.database import Database
from telegram_bot.group_scheduler import GroupQuizScheduler
from telegram_bot.handlers import (
    admin_router,
    common_router,
    group_quiz_router,
    menu_router,
    quiz_router,
    sets_router,
    start_router,
)
from telegram_bot.middleware import UserRegistrationMiddleware

logging.basicConfig(level=logging.INFO)


def build_dispatcher(database: Database, settings: Settings) -> Dispatcher:
    """Build the production dispatcher and preserve main-menu reachability."""
    dispatcher = Dispatcher()
    dispatcher["db"] = database
    dispatcher["settings"] = settings
    registration = UserRegistrationMiddleware()
    dispatcher.message.outer_middleware(registration)
    dispatcher.callback_query.outer_middleware(registration)
    dispatcher.include_router(start_router)
    dispatcher.include_router(common_router)
    dispatcher.include_router(admin_router)
    dispatcher.include_router(group_quiz_router)
    # Global main-menu actions must win over active quiz text handlers.
    dispatcher.include_router(menu_router)
    dispatcher.include_router(sets_router)
    dispatcher.include_router(quiz_router)
    return dispatcher


async def main() -> None:
    """Create the bot dispatcher and start long polling."""
    settings = Settings.from_env()
    database = Database(settings.database_path)
    await database.connect()
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = build_dispatcher(database, settings)
    scheduler = GroupQuizScheduler(database, bot)
    scheduler_task = asyncio.create_task(scheduler.run())

    try:
        await dispatcher.start_polling(bot)
    finally:
        await scheduler.stop()
        await scheduler_task
        await database.close()
        await bot.session.close()


def run() -> None:
    """Run the bot from the command line."""
    asyncio.run(main())


if __name__ == "__main__":
    run()
