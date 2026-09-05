"""Derived achievement rules for the English Trainer."""

from __future__ import annotations

from typing import Mapping

ACHIEVEMENT_TOTAL = 10


def unlocked_achievements(
    user: Mapping[str, object],
    learned_words: int,
) -> list[str]:
    """Return the achievements unlocked by the user's current persisted stats."""
    total_xp = int(user.get("total_xp", 0))
    best_streak = int(user.get("best_streak", 0))
    learned_words = int(learned_words)
    achievements: list[str] = []

    for threshold in (100, 500, 1000):
        if total_xp >= threshold:
            achievements.append(f"⭐ {threshold} XP")
    for threshold in (5, 10, 20):
        if best_streak >= threshold:
            achievements.append(f"🔥 Серія {threshold}")
    for threshold in (10, 25, 50, 100):
        if learned_words >= threshold:
            achievements.append(f"📚 {threshold} вивчених слів")

    return achievements


def newly_unlocked_achievements(
    previous_user: Mapping[str, object] | None,
    previous_learned_words: int,
    current_user: Mapping[str, object] | None,
    current_learned_words: int,
) -> list[str]:
    """Return only achievements crossed by one answer transition."""
    if previous_user is None or current_user is None:
        return []
    previous = set(unlocked_achievements(previous_user, previous_learned_words))
    return [
        achievement
        for achievement in unlocked_achievements(current_user, current_learned_words)
        if achievement not in previous
    ]