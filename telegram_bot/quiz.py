"""Quiz question generation and answer normalization."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import difflib
import random
import re
import unicodedata
from typing import Any

ENGLISH_UKRAINIAN_CHOICE = "english_ukrainian_choice"
UKRAINIAN_ENGLISH_CHOICE = "ukrainian_english_choice"
ENGLISH_UKRAINIAN_TEXT = "english_ukrainian_text"
UKRAINIAN_ENGLISH_TEXT = "ukrainian_english_text"
MIXED = "mixed"

MODE_LABELS = {
    MIXED: "🎲 Змішаний",
    ENGLISH_UKRAINIAN_CHOICE: "🇬🇧 → 🇺🇦 Тест",
    UKRAINIAN_ENGLISH_CHOICE: "🇺🇦 → 🇬🇧 Тест",
    ENGLISH_UKRAINIAN_TEXT: "✍️ 🇬🇧 → 🇺🇦",
    UKRAINIAN_ENGLISH_TEXT: "✍️ 🇺🇦 → 🇬🇧",
}

_SUPPORTED_MODES = (
    ENGLISH_UKRAINIAN_CHOICE,
    UKRAINIAN_ENGLISH_CHOICE,
    ENGLISH_UKRAINIAN_TEXT,
    UKRAINIAN_ENGLISH_TEXT,
)


@dataclass(frozen=True)
class QuizQuestion:
    """A rendered question with its canonical answer and optional choices."""

    word_id: int
    mode: str
    prompt: str
    correct_answer: str
    options: list[str] | None

    @property
    def is_text_answer(self) -> bool:
        return self.options is None


@dataclass(frozen=True)
class AnswerEvaluation:
    """Result of evaluating a typed answer."""

    result: str
    correct_answer: str
    distance: int | None = None


def normalize_term(value: str) -> str:
    """Normalize safe presentation differences without removing meaning."""
    value = unicodedata.normalize("NFKC", value).casefold()
    value = (
        value.replace("’", "'")
        .replace("‘", "'")
        .replace("ʼ", "'")
        .replace("`", "'")
    )
    value = re.sub(r"\s*\.+\s*$", "", value)
    return " ".join(value.strip().split())


def split_alternatives(value: str) -> list[str]:
    """Return careful alternatives for slash/comma/semicolon-separated terms.

    If the final alternative contains a shared phrase suffix, attach that suffix
    to earlier single-word alternatives. For example, "beautiful/lovely/gorgeous
    weather" becomes three complete phrases instead of meaningless fragments.
    """
    parts = [
        " ".join(part.strip().split())
        for part in re.split(r"\s*[/;,]\s*", value.strip())
        if part.strip()
    ]
    if len(parts) <= 1:
        return parts or [value.strip()]

    last_words = parts[-1].split()
    if (
        len(last_words) > 1
        and all(len(part.split()) == 1 for part in parts[:-1])
        and all(
            normalize_term(part) != normalize_term(last_words[-1])
            for part in parts[:-1]
        )
    ):
        suffix = " ".join(last_words[1:])
        return [f"{part} {suffix}" for part in parts[:-1]] + [parts[-1]]

    first_words = parts[0].split()
    if len(first_words) > 1 and all(len(part.split()) == 1 for part in parts[1:]):
        prefix = " ".join(first_words[:-1])
        return [parts[0]] + [f"{prefix} {part}" for part in parts[1:]]

    if len(parts) == 2:
        left_words = parts[0].split()
        right_words = parts[1].split()
        if len(left_words) >= 2 and len(right_words) >= 2:
            prefix = " ".join(left_words[:-1])
            suffix = " ".join(right_words[1:])
            return [
                f"{prefix} {left_words[-1]} {suffix}",
                f"{prefix} {right_words[0]} {suffix}",
            ]
    return parts


def answer_variants(value: str, accepted_value: str | None = None) -> list[str]:
    """Combine stored and displayed forms into unique normalized answers."""
    candidates = split_alternatives(value)
    if accepted_value and accepted_value != value:
        candidates.extend(split_alternatives(accepted_value))
    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = normalize_term(candidate)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result or [normalize_term(value)]


def canonical_answer(value: str, accepted_value: str | None = None) -> str:
    """Return a human-readable first accepted alternative."""
    variants = split_alternatives(value)
    if accepted_value and accepted_value != value:
        variants.extend(split_alternatives(accepted_value))
    return next((variant for variant in variants if variant.strip()), value.strip())


def levenshtein_distance(first: str, second: str) -> int:
    """Calculate edit distance without adding a third-party dependency."""
    if len(first) < len(second):
        first, second = second, first
    previous = list(range(len(second) + 1))
    for first_index, first_char in enumerate(first, start=1):
        current = [first_index]
        for second_index, second_char in enumerate(second, start=1):
            insert = current[second_index - 1] + 1
            delete = previous[second_index] + 1
            replace = previous[second_index - 1] + (first_char != second_char)
            current.append(min(insert, delete, replace))
        previous = current
    return previous[-1]


def evaluate_text_answer(
    answer: str, correct_value: str, accepted_value: str | None = None
) -> AnswerEvaluation:
    """Classify a text response as correct, almost correct, or wrong."""
    normalized_answer = normalize_term(answer)
    variants = answer_variants(correct_value, accepted_value)
    if normalized_answer in variants:
        return AnswerEvaluation("correct", canonical_answer(correct_value, accepted_value), 0)

    best_variant = min(
        variants,
        key=lambda variant: levenshtein_distance(normalized_answer, variant),
    )
    distance = levenshtein_distance(normalized_answer, best_variant)
    threshold = max(1, round(len(best_variant) * 0.2))
    similarity = difflib.SequenceMatcher(None, normalized_answer, best_variant).ratio()
    if distance <= threshold and similarity >= 0.7:
        return AnswerEvaluation("almost", best_variant, distance)
    return AnswerEvaluation("wrong", canonical_answer(correct_value, accepted_value), distance)


def _choice_value(word: dict[str, Any], ukrainian: bool) -> str:
    field = "ukrainian" if ukrainian else "english"
    accepted_field = "accepted_ukrainian" if ukrainian else "accepted_english"
    return canonical_answer(str(word[field]), str(word.get(accepted_field) or ""))


def _resolve_mode(mode: str, rng: random.Random) -> str:
    return rng.choice(_SUPPORTED_MODES) if mode == MIXED else mode


def build_question(
    word: dict[str, Any],
    mode: str,
    same_set_words: Iterable[dict[str, Any]],
    fallback_words: Iterable[dict[str, Any]] = (),
    rng: random.Random | None = None,
) -> QuizQuestion:
    """Generate one question and shuffled choices for the selected word."""
    generator = rng or random.Random()
    resolved_mode = _resolve_mode(mode, generator)
    english = str(word["english"])
    ukrainian = str(word["ukrainian"])
    is_english_to_ukrainian = resolved_mode in (
        ENGLISH_UKRAINIAN_CHOICE,
        ENGLISH_UKRAINIAN_TEXT,
    )
    is_choice = resolved_mode in (
        ENGLISH_UKRAINIAN_CHOICE,
        UKRAINIAN_ENGLISH_CHOICE,
    )
    if is_english_to_ukrainian:
        prompt = f'Що означає «{english}»?'
        correct = _choice_value(word, ukrainian=True)
        field_is_ukrainian = True
    else:
        prompt = f'Як буде «{ukrainian}»?'
        correct = _choice_value(word, ukrainian=False)
        field_is_ukrainian = False

    if resolved_mode == ENGLISH_UKRAINIAN_TEXT:
        prompt = f"Переклади українською:\n{english}"
    elif resolved_mode == UKRAINIAN_ENGLISH_TEXT:
        prompt = f"Напиши англійською:\n{ukrainian}"

    if not is_choice:
        return QuizQuestion(int(word["id"]), resolved_mode, prompt, correct, None)

    choices = [correct]
    seen = {normalize_term(correct)}
    candidates = [
        candidate
        for candidate in same_set_words
        if int(candidate["id"]) != int(word["id"])
    ]
    fallback = [
        candidate
        for candidate in fallback_words
        if int(candidate["id"]) != int(word["id"])
    ]
    generator.shuffle(candidates)
    generator.shuffle(fallback)
    for candidate in candidates + fallback:
        value = _choice_value(candidate, ukrainian=field_is_ukrainian)
        normalized = normalize_term(value)
        if normalized in seen:
            continue
        seen.add(normalized)
        choices.append(value)
        if len(choices) == 4:
            break
    generator.shuffle(choices)
    return QuizQuestion(int(word["id"]), resolved_mode, prompt, correct, choices)