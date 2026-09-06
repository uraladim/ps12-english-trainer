"""Message and callback routers."""

from telegram_bot.handlers.admin import router as admin_router
from telegram_bot.handlers.common import router as common_router
from telegram_bot.handlers.group_quiz import router as group_quiz_router
from telegram_bot.handlers.menu import router as menu_router
from telegram_bot.handlers.quiz import router as quiz_router
from telegram_bot.handlers.sets import router as sets_router
from telegram_bot.handlers.start import router as start_router

__all__ = [
    "admin_router",
    "common_router",
    "group_quiz_router",
    "menu_router",
    "quiz_router",
    "sets_router",
    "start_router",
]
