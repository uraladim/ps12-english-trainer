import unittest

from telegram_bot.importer import parse_bulk_text


class BulkImporterTests(unittest.TestCase):
    def test_preserves_hyphens_inside_english_terms(self) -> None:
        result = parse_bulk_text("mother-in-law - свекруха")

        self.assertEqual(result.recognized_count, 1)
        self.assertEqual(result.invalid_lines, [])
        self.assertEqual(result.entries[0].english, "mother-in-law")
        self.assertEqual(result.entries[0].ukrainian, "свекруха")

    def test_supports_unambiguous_separators_and_detects_duplicates(self) -> None:
        result = parse_bulk_text(
            "climate — клімат\n"
            "cold; холодний\n"
            "cool\tпрохолодний\n"
            "humid | вологий\n"
            "climate — клімат\n"
            "\n"
        )

        self.assertEqual(result.recognized_count, 5)
        self.assertEqual(result.duplicate_count, 1)
        self.assertEqual(len(result.entries), 4)
        self.assertEqual(result.invalid_lines, [])

    def test_reports_unrecognized_lines(self) -> None:
        result = parse_bulk_text("valid - дійсний\nnot a pair")

        self.assertEqual(len(result.invalid_lines), 1)
        self.assertEqual(result.invalid_lines[0].line_number, 2)
        self.assertEqual(result.invalid_lines[0].text, "not a pair")

    def test_detects_duplicates_against_existing_set(self) -> None:
        result = parse_bulk_text(
            "climate - клімат\nnew - новий",
            existing_keys={("Climate", "КЛІМАТ")},
        )

        self.assertEqual(result.duplicate_count, 1)
        self.assertEqual([entry.english for entry in result.entries], ["new"])
