"""RTL normalisation: the marks between the letters, not the letters."""

import unittest

from sutur.rtlfix import (
    LRM,
    has_arabic,
    has_latin,
    isolate_latin,
    latin_runs,
    normalize_rtl,
)


class PunctuationTests(unittest.TestCase):
    def test_ascii_marks_become_arabic_beside_arabic(self):
        self.assertEqual("مرحبا، كيف حالك؟", normalize_rtl("مرحبا, كيف حالك?"))

    def test_a_semicolon_beside_arabic_is_converted(self):
        self.assertEqual("قال كده؛ خلاص", normalize_rtl("قال كده; خلاص"))

    def test_a_latin_line_is_left_alone(self):
        line = "the price, is 3.5 and rising?"
        self.assertEqual(line, normalize_rtl(line))

    def test_a_decimal_comma_inside_digits_is_not_touched(self):
        self.assertEqual("سعرها 3,5 جنيه", normalize_rtl("سعرها 3,5 جنيه"))

    def test_a_mark_between_a_digit_and_arabic_takes_the_arabic_form(self):
        # the sentence is Arabic; only the number is Latin-script
        self.assertEqual("في 2026، بدأ", normalize_rtl("في 2026, بدأ"))

    def test_a_mark_after_a_latin_name_in_an_arabic_line_is_arabic(self):
        # the comma follows a name but the sentence around it is Arabic
        self.assertEqual("قال BNP Paribas، ثم مشي", normalize_rtl("قال BNP Paribas, ثم مشي"))

    def test_a_space_before_the_mark_is_removed(self):
        self.assertEqual("نص، نص", normalize_rtl("نص ، نص"))

    def test_arabic_punctuation_gets_one_space_after_it(self):
        self.assertEqual("نص، نص", normalize_rtl("نص،نص"))

    def test_a_full_stop_is_not_given_a_space(self):
        self.assertEqual("3.5", normalize_rtl("3.5"))


class BracketTests(unittest.TestCase):
    def test_a_reversed_pair_is_put_back_the_right_way(self):
        self.assertEqual("قال (نص) وبعدين", normalize_rtl("قال )نص( وبعدين"))

    def test_a_correct_pair_is_untouched(self):
        line = "قال (نص) وبعدين"
        self.assertEqual(line, normalize_rtl(line))

    def test_an_unbalanced_line_is_left_for_a_human(self):
        line = "قال )نص وبعدين"
        self.assertEqual(line, normalize_rtl(line))


class RunTests(unittest.TestCase):
    def test_two_latin_words_are_two_runs(self):
        self.assertEqual([(0, 3), (4, 11)], latin_runs("BNP Paribas"))

    def test_an_apostrophe_stays_inside_its_run(self):
        self.assertEqual([(0, 5)], latin_runs("don't"))

    def test_has_arabic_and_has_latin_answer_separately(self):
        self.assertTrue(has_arabic("نص"))
        self.assertFalse(has_latin("نص"))
        self.assertTrue(has_latin("BNP"))
        self.assertFalse(has_arabic("BNP"))


class IsolateTests(unittest.TestCase):
    def test_a_latin_run_inside_arabic_is_marked(self):
        out = isolate_latin("قال BNP Paribas إن")
        self.assertIn(LRM + "BNP" + LRM, out)
        self.assertIn(LRM + "Paribas" + LRM, out)

    def test_the_marks_are_invisible_and_reversible(self):
        line = "قال BNP Paribas إن"
        self.assertEqual(line, isolate_latin(line).replace(LRM, ""))

    def test_a_pure_arabic_line_is_not_marked(self):
        line = "نص عربي فقط"
        self.assertEqual(line, isolate_latin(line))

    def test_isolation_is_off_unless_asked_for(self):
        line = "قال BNP Paribas إن"
        self.assertNotIn(LRM, normalize_rtl(line))


if __name__ == "__main__":
    unittest.main()
