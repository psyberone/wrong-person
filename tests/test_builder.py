"""The board builder and what it is built from: the name rule, the name pool and near-twins (#10).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import unittest

from wrong_person import wording


class Names(unittest.TestCase):
    """What a name may be, and when two names are too alike to share a board."""

    def test_the_name_rule_is_one_function(self):
        for good in ("Zo\u00eb", "Zoe", "Ann", "McCoy", "Bartholom"):
            self.assertIsNone(wording.name_problem(good), good)
        for bad in ("zoe", "ZOE", "Zoe Smith", "Bartholomew", "", "R2", "Zo-e"):
            self.assertTrue(wording.name_problem(bad).startswith(wording._NAME_RULE), bad)
        # the words are the ones check_riddles gives after the name
        for bad in ("zoe", "Zoe Smith", "\u0301Ann", "Ann\u00df"):
            self.assertEqual(wording.check_riddles({bad: ["the one"]})[0], f"{bad!r} {wording.name_problem(bad)}")
        self.assertEqual(wording.name_problem("Zoe Smith"), wording._NAME_RULE + ": ' ' (U+0020) is not a letter A to Z")
        self.assertEqual(wording.fold("Zo\u00eb"), "Zoe")
        self.assertEqual(wording.fold("Ren\u00e9e Zo\u00eb"), "Renee Zoe")
        self.assertEqual(wording.fold(""), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
