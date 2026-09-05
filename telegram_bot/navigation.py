"""Shared navigation helpers for handler state transitions."""

from aiogram.fsm.context import FSMContext


QUIZ_SETUP_STATE_NAMES = frozenset(
    {
        "QuizStates:choosing_set",
        "QuizStates:choosing_length",
        "QuizStates:choosing_mode",
    }
)


async def clear_quiz_setup(state: FSMContext) -> bool:
    """Clear only a quiz setup flow, leaving a real quiz untouched."""
    if await state.get_state() not in QUIZ_SETUP_STATE_NAMES:
        return False
    await state.clear()
    return True