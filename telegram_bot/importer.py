"""Parsing and validation for bulk vocabulary imports."""

from __future__ import annotations

from dataclasses import dataclass
import re
from collections.abc import Iterable


@dataclass(frozen=True)
class WordEntry:
    """A normalized vocabulary pair ready to be stored."""

    english: str
    ukrainian: str
    accepted_english: str
    accepted_ukrainian: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.english.casefold(), self.ukrainian.casefold())

    def as_database_tuple(self) -> tuple[str, str, str, str]:
        return (
            self.english,
            self.ukrainian,
            self.accepted_english,
            self.accepted_ukrainian,
        )


@dataclass(frozen=True)
class InvalidLine:
    """A line that could not be interpreted as a vocabulary pair."""

    line_number: int
    text: str
    reason: str


@dataclass(frozen=True)
class ImportResult:
    """Summary of parsing a single bulk import message."""

    entries: list[WordEntry]
    recognized_count: int
    duplicate_count: int
    invalid_lines: list[InvalidLine]


def normalize_term(value: str) -> str:
    """Trim a term and collapse repeated whitespace."""
    return " ".join(value.strip().split())


def _split_line(line: str) -> tuple[str, str] | None:
    """Split a line using an explicit separator before considering a hyphen."""
    for separator in ("—", "–", ";", "\t", "|"):
        if separator in line:
            left, right = line.split(separator, 1)
            return left, right

    # Require whitespace around a normal hyphen. This preserves
    # compound English terms such as "mother-in-law".
    match = re.search(r"\s+-\s+", line)
    if match:
        return line[: match.start()], line[match.end() :]
    return None


def parse_bulk_text(
    text: str, existing_keys: Iterable[tuple[str, str]] = ()
) -> ImportResult:
    """Parse one message into unique vocabulary entries and problems."""
    seen = {
        (english.casefold().strip(), ukrainian.casefold().strip())
        for english, ukrainian in existing_keys
    }
    entries: list[WordEntry] = []
    invalid_lines: list[InvalidLine] = []
    recognized_count = 0
    duplicate_count = 0

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        parts = _split_line(line)
        if parts is None:
            invalid_lines.append(
                InvalidLine(
                    line_number,
                    raw_line,
                    "не знайдено підтримуваного роздільника",
                )
            )
            continue
        english = normalize_term(parts[0])
        ukrainian = normalize_term(parts[1])
        if not english or not ukrainian:
            invalid_lines.append(
                InvalidLine(
                    line_number,
                    raw_line,
                    "англійська або українська частина порожня",
                )
            )
            continue

        recognized_count += 1
        entry = WordEntry(
            english=english,
            ukrainian=ukrainian,
            accepted_english=english.casefold(),
            accepted_ukrainian=ukrainian.casefold(),
        )
        if entry.key in seen:
            duplicate_count += 1
            continue
        seen.add(entry.key)
        entries.append(entry)

    return ImportResult(
        entries=entries,
        recognized_count=recognized_count,
        duplicate_count=duplicate_count,
        invalid_lines=invalid_lines,
    )