"""Clue selection: the clues a case may use, the walk that picks them, the proof, and a whole case from a seed (#10, #9, #2).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import string
import unittest

from wrong_person import builder, clues, engine, wording

TABLE = wording.load_riddles()
# The board of the engine's worked example, and a chapter's board from seed 1
SMALL = engine.Board("Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split(), (1, 2, 2, 3))
CHAPTER = builder.build_board(TABLE, 1)
CHAPTER_NAMED = [name for name, _ in CHAPTER.riddles]


class Vocabulary(unittest.TestCase):
    """The letter sets and the rules a clue may be, and each rule's survivors as one whole number."""

    def test_the_crime_words_are_short_and_plain(self):
        self.assertIsInstance(clues.CRIME_WORDS, tuple)
        self.assertEqual(len(clues.CRIME_WORDS), 31)
        self.assertEqual(len(set(clues.CRIME_WORDS)), 31)
        for word in clues.CRIME_WORDS:
            self.assertTrue(3 <= len(word) <= 5, word)
            self.assertTrue(word.isascii() and word.isalpha() and word.isupper(), word)
            self.assertEqual(len(set(word)), len(word), word)
        self.assertIsInstance(clues.LETTER_SETS, tuple)
        self.assertEqual(clues.LETTER_SETS, tuple(string.ascii_uppercase) + clues.CRIME_WORDS)
        for value in clues.LETTER_SETS:         # each is a letter set the engine takes
            engine.Rule("name", "contains", value)

    def test_candidates_follow_the_rules_of_a_clue(self):
        for board, named in ((SMALL, ["Michael", "Ruth"]), (CHAPTER.board, CHAPTER_NAMED), (SMALL, [])):
            space = engine.rule_space(board, clues.LETTER_SETS, named)
            kept = clues.candidates(board, named)
            self.assertIsInstance(kept, tuple)
            for rule in kept:
                if rule.match == "is":
                    self.assertIn(rule.scope, ("line", "next_to", "near"), rule)
            self.assertNotIn(engine.Rule("name", "is", named[0], False) if named else None, kept)
            letters = [rule for rule in space if rule.match != "is"]
            self.assertEqual([rule for rule in kept if rule.match != "is"], letters)
            # the order is the space's: only rules are left out, never moved
            self.assertEqual(list(kept), [rule for rule in space if rule in kept])
            riddled = [rule for rule in space if rule.match == "is" and rule.scope in ("line", "next_to", "near")]
            self.assertEqual([rule for rule in kept if rule.match == "is"], riddled)
            self.assertEqual(len(riddled), 6 * len(named))
        self.assertEqual(len(clues.candidates(SMALL, [])), 6 * 3 * 2 * len(clues.LETTER_SETS))
        # what the space refuses, candidates refuses in the same words
        for args, start in (((SMALL, "Ruth"), "named people must be a list or a tuple"),
                            (("board", []), "board must be an engine.Board, got str"),
                            ((SMALL, ["Zoe"]), "'Zoe' is named but is not on the board")):
            with self.assertRaises(ValueError) as refused:
                clues.candidates(*args)
            self.assertTrue(str(refused.exception).startswith(start), str(refused.exception))

    def test_a_mask_says_what_the_engine_says(self):
        for board, named in ((SMALL, ["Michael", "Ruth"]), (CHAPTER.board, CHAPTER_NAMED)):
            rules = clues.candidates(board, named)
            masks = clues._masks(board, rules)
            self.assertIsInstance(masks, tuple)
            self.assertEqual(len(masks), len(rules))
            for rule, mask in zip(rules, masks):
                self.assertIs(type(mask), int)
                self.assertEqual(mask >> len(board), 0, rule)           # no bit past the last suspect
                for i in range(len(board)):
                    self.assertEqual(bool(mask >> i & 1), engine.holds(rule, board, i), (rule, board.names[i]))
        self.assertEqual(clues._masks(SMALL, ()), ())


if __name__ == "__main__":
    unittest.main(verbosity=2)
