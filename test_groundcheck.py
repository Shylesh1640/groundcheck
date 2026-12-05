"""Run with:  python -m unittest -v   (no dependencies; also works under pytest)"""
import json
import unittest
from pathlib import Path

from groundcheck import (CONTRADICTED, OFF_TOPIC, PARTIAL, SUPPORTED, UNSUPPORTED,
                         check, numbers, split_claims)

EXAMPLES = Path(__file__).parent / "examples"
POLICY = (EXAMPLES / "policy.txt").read_text(encoding="utf-8")
CASES = json.loads((EXAMPLES / "cases.json").read_text(encoding="utf-8"))


class ExampleCases(unittest.TestCase):
    def test_every_example_case_gets_the_expected_verdicts(self):
        for case in CASES:
            with self.subTest(case=case["name"]):
                report = check(POLICY, case["answer"])
                self.assertEqual(report.verdicts(), case["expected"])
                needle = case.get("expected_missing_contains")
                if needle:
                    self.assertIn(needle, report.missing)

    def test_the_three_required_cases_cover_supported_unsupported_and_in_between(self):
        supported, unsupported, between = (check(POLICY, c["answer"]).verdicts() for c in CASES[:3])
        self.assertEqual(set(supported), {SUPPORTED})
        self.assertEqual(set(unsupported), {UNSUPPORTED})
        self.assertEqual(set(between), {SUPPORTED, PARTIAL})


class Details(unittest.TestCase):
    def test_wrong_number_is_a_contradiction_not_just_unsupported(self):
        self.assertEqual(check(POLICY, "Refunds arrive within 3 business days.").verdicts(), [CONTRADICTED])

    def test_invented_number_where_policy_gives_none_is_not_fully_supported(self):
        self.assertNotEqual(check(POLICY, "Return shipping is free for defective items within 14 days.",
                                  omissions=False).verdicts(), [SUPPORTED])

    def test_number_words_equal_digits(self):
        self.assertEqual(numbers("thirty days"), numbers("30 days"))

    def test_greetings_and_questions_are_not_judged(self):
        self.assertEqual(check(POLICY, "Hello! Anything else I can help with?").verdicts(), [])

    def test_compound_sentence_is_split_but_short_noun_pairs_are_not(self):
        self.assertEqual(len(split_claims("Items can be returned within 30 days and refunds take 5-7 business days.")), 2)
        self.assertEqual(len(split_claims("Gift cards and final-sale items cannot be returned.")), 1)

    def test_empty_answer_does_not_crash(self):
        self.assertEqual(check(POLICY, "").verdicts(), [])


if __name__ == "__main__":
    unittest.main()
