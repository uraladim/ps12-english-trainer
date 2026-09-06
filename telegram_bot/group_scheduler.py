"""Non-blocking persisted scheduler for automatic group quizzes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import random
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from telegram_bot.database import Database
from telegram_bot.handlers.group_quiz import (
    _final_group_quiz_text,
    publish_group_quiz,
)

logger = logging.getLogger(__name__)

SCHEDULER_INTERVAL_SECONDS = 30


def generate_daily_times(
    minimum: int,
    maximum: int,
    start_hour: int,
    end_hour: int,
    rng: random.Random | None = None,
) -> list[str]:
    """Generate sorted local HH:MM slots within the configured daily window."""
    generator = rng or random.SystemRandom()
    count = generator.randint(minimum, maximum)
    start_minute = start_hour * 60
    end_minute = end_hour * 60
    available = end_minute - start_minute
    if count < 1 or count > available:
        raise ValueError("The daily quiz count does not fit the configured time window.")
    slots = sorted(generator.sample(range(start_minute, end_minute), count))
    return [f"{slot // 60:02d}:{slot % 60:02d}" for slot in slots]


class GroupQuizScheduler:
    """Run persisted group schedules inside the existing bot process."""

    def __init__(
        self,
        database: Database,
        bot: Bot,
        interval_seconds: int = SCHEDULER_INTERVAL_SECONDS,
    ) -> None:
        self.database = database
        self.bot = bot
        self.interval_seconds = interval_seconds
        self._stop_event = asyncio.Event()

    async def _close_expired(self, now: datetime) -> int:
        expired = await self.database.close_expired_group_quizzes(now)
        for quiz in expired:
            message_id = quiz.get("message_id")
            if message_id is None:
                continue
            try:
                await self.bot.edit_message_text(
                    chat_id=int(quiz["telegram_chat_id"]),
                    message_id=int(message_id),
                    text=_final_group_quiz_text(quiz),
                    reply_markup=None,
                )
            except TelegramBadRequest:
                logger.info(
                    "Could not finalize expired group quiz %s",
                    quiz["id"],
                )
        return len(expired)

    async def tick(self, now: datetime | None = None) -> int:
        """Process at most one due slot per group and close expired quizzes."""
        current_utc = now or datetime.now(timezone.utc)
        await self._close_expired(current_utc)
        published = 0
        for group in await self.database.list_auto_quiz_groups():
            try:
                zone = ZoneInfo(str(group["timezone"]))
            except Exception:
                logger.exception("Invalid timezone for group %s", group["id"])
                continue
            local_now = current_utc.astimezone(zone)
            if local_now.hour >= int(group["end_hour"]):
                continue

            schedule_date = local_now.date().isoformat()
            planned_times = generate_daily_times(
                int(group["min_quizzes_per_day"]),
                int(group["max_quizzes_per_day"]),
                int(group["start_hour"]),
                int(group["end_hour"]),
            )
            schedule = await self.database.create_daily_group_schedule(
                int(group["id"]),
                schedule_date,
                json.dumps(planned_times),
                len(planned_times),
            )
            if local_now.hour < int(group["start_hour"]):
                continue
            if not await self.database.claim_due_schedule_slot(
                int(schedule["id"]),
                local_now.strftime("%H:%M"),
            ):
                continue

            async def send_message(text: str, *, reply_markup: object):
                return await self.bot.send_message(
                    chat_id=int(group["telegram_chat_id"]),
                    text=text,
                    reply_markup=reply_markup,
                )

            created_by = group.get("created_by")
            await publish_group_quiz(
                self.database,
                send_message,
                chat_id=int(group["telegram_chat_id"]),
                group_title=str(group["title"]),
                created_by=int(created_by) if created_by is not None else None,
            )
            published += 1
        return published

    async def run(self) -> None:
        """Run until stopped without blocking the bot polling loop."""
        while not self._stop_event.is_set():
            try:
                await self.tick()
            except Exception:
                logger.exception("Automatic group quiz scheduler tick failed")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.interval_seconds,
                )
            except asyncio.TimeoutError:
                continue

    async def stop(self) -> None:
        """Stop the scheduler and wake its non-blocking wait."""
        self._stop_event.set()