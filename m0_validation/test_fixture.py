"""Unit tests for the Milestone 0 proof-of-capability fixture.

Run with:  python -m unittest discover -s m0_validation -v
"""

import unittest

from m0_validation.fixture import normalise_section_reference


class PositiveCases(unittest.TestCase):
    def test_plain_section(self) -> None:
        self.assertEqual(normalise_section_reference("Section 16"), "Section 16")

    def test_lowercase_prefix(self) -> None:
        self.assertEqual(normalise_section_reference("section 74"), "Section 74")

    def test_abbreviated_prefix_with_dot(self) -> None:
        self.assertEqual(normalise_section_reference("sec. 16"), "Section 16")

    def test_single_letter_prefix(self) -> None:
        self.assertEqual(normalise_section_reference("s 73"), "Section 73")

    def test_whitespace_is_collapsed(self) -> None:
        self.assertEqual(normalise_section_reference("  Section    16  "), "Section 16")

    def test_subclause_suffix_is_uppercased(self) -> None:
        self.assertEqual(normalise_section_reference("S 74a"), "Section 74A")

    def test_leading_zeros_are_removed(self) -> None:
        self.assertEqual(normalise_section_reference("Section 007"), "Section 7")

    def test_is_idempotent(self) -> None:
        once = normalise_section_reference("sec 16A")
        self.assertEqual(normalise_section_reference(once), once)


class NegativeCases(unittest.TestCase):
    def test_empty_string_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("")

    def test_whitespace_only_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("   ")

    def test_missing_number_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("Section")

    def test_unknown_prefix_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("Rule 16")

    def test_non_numeric_section_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("Section ABC")

    def test_zero_section_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("Section 0")

    def test_too_many_tokens_raises(self) -> None:
        with self.assertRaises(ValueError):
            normalise_section_reference("Section 16 of the Act")

    def test_non_string_raises_type_error(self) -> None:
        with self.assertRaises(TypeError):
            normalise_section_reference(16)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
