"""Derived progress calculations for quiz users."""

XP_PER_LEVEL = 100
LEVEL_PROGRESS_SEGMENTS = 10
RANKS = (
    (1, 2, "🌱", "Новачок"),
    (3, 4, "📖", "Учень"),
    (5, 7, "🔎", "Дослідник"),
    (8, 10, "🎯", "Практик"),
    (11, 15, "🧠", "Знавець"),
    (16, 20, "🥇", "Експерт"),
    (21, 30, "💎", "Майстер"),
    (31, 40, "🔥", "Профі"),
    (41, 50, "👑", "Еліта"),
    (51, 51, "🏆", "Легенда"),
)


def level_for_xp(total_xp: int) -> int:
    """Return the user's one-based level without storing a duplicate value."""
    return max(0, int(total_xp)) // XP_PER_LEVEL + 1


def rank_for_level(level: int) -> tuple[str, str]:
    """Return the rank icon and name for a one-based level."""
    normalized_level = max(1, int(level))
    for first_level, last_level, icon, name in RANKS:
        if first_level <= normalized_level <= last_level:
            return icon, name
    return RANKS[-1][2], RANKS[-1][3]


def rank_for_xp(total_xp: int) -> tuple[str, str]:
    """Return the rank icon and name derived from total XP."""
    return rank_for_level(level_for_xp(total_xp))


def xp_to_next_level(total_xp: int) -> int:
    """Return the XP still needed to reach the next level."""
    normalized_xp = max(0, int(total_xp))
    return XP_PER_LEVEL - normalized_xp % XP_PER_LEVEL


def level_progress_percent(total_xp: int) -> int:
    """Return progress through the current 100-XP level."""
    return max(0, int(total_xp)) % XP_PER_LEVEL


def level_progress_bar(total_xp: int) -> str:
    """Render current level progress as a ten-segment text bar."""
    percent = level_progress_percent(total_xp)
    filled = min(
        LEVEL_PROGRESS_SEGMENTS,
        (percent + LEVEL_PROGRESS_SEGMENTS // 2) // LEVEL_PROGRESS_SEGMENTS,
    )
    return "█" * filled + "░" * (LEVEL_PROGRESS_SEGMENTS - filled)


def streak_milestone_message(streak: int) -> str | None:
    """Return milestone feedback for a newly reached streak, if any."""
    current_streak = int(streak)
    if current_streak == 3:
        return "🔥 Серія: 3!"
    if current_streak == 5:
        return "🔥 Серія: 5!\nЧудовий темп 👏"
    if current_streak == 10:
        return "🔥 Серія: 10!\nОце вже серйозно 🚀"
    if current_streak >= 20 and current_streak % 10 == 0:
        return (
            f"🔥 Серія: {current_streak}!\n"
            "Вражаюча стабільність 💪"
        )
    return None