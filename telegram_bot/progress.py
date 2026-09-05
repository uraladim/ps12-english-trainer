"""Derived progress calculations for quiz users."""

from bisect import bisect_right


LEVEL_PROGRESS_SEGMENTS = 10
MAX_LEVEL = 50

# Each entry is the total XP required to enter that one-based level.
# The table is deterministic, strictly increasing, and intentionally remains
# derived from total_xp so no historical level field is needed.
LEVEL_THRESHOLDS = (
    0,
    100,
    250,
    450,
    700,
    1000,
    1350,
    1750,
    2200,
    2700,
    3300,
    4000,
    4800,
    5700,
    6700,
    7800,
    9000,
    10300,
    11700,
    13200,
    14800,
    16500,
    18300,
    20200,
    22200,
    24300,
    26500,
    28800,
    31200,
    33700,
    36300,
    39000,
    41800,
    44700,
    47700,
    50800,
    54000,
    57300,
    60700,
    64200,
    67800,
    71507,
    75321,
    79242,
    83270,
    87405,
    91647,
    95996,
    100452,
    105000,
)

if len(LEVEL_THRESHOLDS) != MAX_LEVEL:
    raise RuntimeError("LEVEL_THRESHOLDS must define exactly 50 levels")

RANKS = (
    (1, 4, "🌱", "Новачок"),
    (5, 9, "📖", "Учень"),
    (10, 14, "✏️", "Практик"),
    (15, 19, "🧠", "Знавець"),
    (20, 29, "🎓", "Експерт"),
    (30, 39, "💎", "Майстер"),
    (40, 49, "👑", "Профі"),
    (50, 50, "🏆", "Легенда"),
)


def threshold_for_level(level: int) -> int:
    """Return the total XP required to enter a clamped one-based level."""
    normalized_level = min(MAX_LEVEL, max(1, int(level)))
    return LEVEL_THRESHOLDS[normalized_level - 1]


def level_for_xp(total_xp: int) -> int:
    """Return the user's derived one-based level, capped at level 50."""
    normalized_xp = max(0, int(total_xp))
    return min(MAX_LEVEL, bisect_right(LEVEL_THRESHOLDS, normalized_xp))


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
    """Return the XP still needed to reach the next level, or zero at max."""
    normalized_xp = max(0, int(total_xp))
    level = level_for_xp(normalized_xp)
    if level >= MAX_LEVEL:
        return 0
    return threshold_for_level(level + 1) - normalized_xp


def level_progress_percent(total_xp: int) -> int:
    """Return progress through the real current-level XP interval."""
    normalized_xp = max(0, int(total_xp))
    level = level_for_xp(normalized_xp)
    if level >= MAX_LEVEL:
        return 100
    current_threshold = threshold_for_level(level)
    next_threshold = threshold_for_level(level + 1)
    interval = next_threshold - current_threshold
    return ((normalized_xp - current_threshold) * 100) // interval


def level_progress_bar(total_xp: int) -> str:
    """Render current level progress as a ten-segment text bar."""
    percent = level_progress_percent(total_xp)
    filled = min(
        LEVEL_PROGRESS_SEGMENTS,
        (percent + LEVEL_PROGRESS_SEGMENTS // 2) // LEVEL_PROGRESS_SEGMENTS,
    )
    return "█" * filled + "░" * (LEVEL_PROGRESS_SEGMENTS - filled)


def level_progress_label(total_xp: int, *, bold_remaining: bool = False) -> str:
    """Render the shared next-level/max-level label for user-facing screens."""
    level = level_for_xp(total_xp)
    if level >= MAX_LEVEL:
        return "🏆 Максимальний рівень!"
    remaining = xp_to_next_level(total_xp)
    remaining_text = f"{remaining} XP"
    if bold_remaining:
        remaining_text = f"<b>{remaining_text}</b>"
    return f"↗️ До рівня {level + 1}: {remaining_text}"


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