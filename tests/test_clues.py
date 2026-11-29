"""Clue selection: the clues a case may use, the walk that picks them, the proof, and a whole case from a seed (#10, #9, #2).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import random
import string
import unittest

from wrong_person import builder, clues, engine, wording

TABLE = wording.load_riddles()
# The board of the engine's worked example, and a chapter's board from seed 1
SMALL = engine.Board("Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split(), (1, 2, 2, 3))
CHAPTER = builder.build_board(TABLE, 1)
CHAPTER_NAMED = [name for name, _ in CHAPTER.riddles]
# A board of eight made by hand, for walks on survivors given by hand: Ann did it, Bob is arrested, Hal is the victim
EIGHT = engine.Board(["Ann", "Bob", "Cal", "Dee", "Eve", "Fay", "Gus", "Hal"], (1, 1, 1, 8))
HAND = builder.Setup(EIGHT, "Ann", "Hal", "Bob", (), 0)


def keeps(*names):
    """The survivors of a rule given by hand: the names it keeps, as bits."""
    return sum(1 << EIGHT.index(name) for name in names)


def drops(*names):
    return (1 << 8) - 1 & ~keeps(*names)


def walk(pairs, k, seed=0, riddles=(0, 0)):
    """A walk on the board of eight, over (rule, survivors) pairs given by hand."""
    rules, masks = zip(*pairs) if pairs else ((), ())
    return clues._walk(HAND, rules, masks, k, random.Random(seed), riddles=riddles)


def letter(scope, value, positive=True):
    return engine.Rule(scope, "contains", value, positive)


def finished_walks(k=5, riddles=(1, 2), seeds=range(1, 7), tries=60):
    """Every walk that finished on the chapters of these seeds: (setup, rules, masks, positions chosen)."""
    done = []
    for seed in seeds:
        setup = builder.build_board(TABLE, seed)
        rules = clues.candidates(setup.board, [name for name, _ in setup.riddles])     # the arrested person too: the walk leaves them out
        masks = clues._masks(setup.board, rules)
        rng = random.Random(seed)
        for _ in range(tries):
            chosen = clues._walk(setup, rules, masks, k, rng, riddles=riddles)
            if chosen is not None:
                done.append((setup, rules, masks, chosen))
    return done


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


class Walk(unittest.TestCase):
    """The walk: suspects struck clue by clue down a curve, each clue keeping a witness, to the killer and the arrested person."""

    def test_a_walk_ends_on_the_killer_and_the_arrested_person(self):
        for k in (5, 7, 9):
            done = finished_walks(k=k, seeds=range(1, 4), tries=40)
            self.assertGreater(len(done), 3, k)
            for setup, rules, _, chosen in done:
                board = setup.board
                self.assertIsInstance(chosen, list)
                self.assertEqual(len(chosen), k)
                self.assertEqual(len(set(chosen)), k)
                picked = [rules[at] for at in chosen]
                killer, decoy = board.index(setup.killer), board.index(setup.decoy)
                self.assertEqual(engine.survivors(picked, board), sorted([killer, decoy]), picked)
                note = engine.Rule("name", "is", setup.decoy, False)
                report = engine.audit(picked + [note], board)
                self.assertTrue(report.sound, picked)
                self.assertEqual(report.killer, killer)
                self.assertEqual(engine.decoys(picked + [note], board, killer), [decoy])
        # by hand: two clues, each striking three, and the curve's aim met
        pairs = [(letter("name", "A"), drops("Cal", "Dee", "Eve")), (letter("line", "B"), drops("Fay", "Gus", "Hal"))]
        for seed in range(8):
            self.assertIn(walk(pairs, 2, seed), ([0, 1], [1, 0]), seed)
        self.assertEqual(walk(pairs[:1] + [(letter("line", "B"), keeps("Ann", "Bob"))], 1), [1])

    def test_a_walk_that_cannot_finish_says_none(self):
        self.assertIsNone(walk([], 1))
        self.assertIsNone(walk([(letter("name", "A"), drops())], 1))                      # strikes nobody
        self.assertIsNone(walk([(letter("name", "A"), keeps("Ann"))], 1))                 # strikes the arrested person
        self.assertIsNone(walk([(letter("name", "A"), keeps("Bob", "Cal"))], 1))          # strikes the killer
        self.assertIsNone(walk([(letter("name", "A"), keeps("Ann", "Bob", "Cal"))], 1))   # the last clue leaves three
        self.assertEqual(walk([(letter("name", "A"), keeps("Ann", "Bob"))], 1), [0])
        # a clue that strikes the killer or the arrested person is never drawn, however well it fits the curve
        for struck in (keeps("Ann", "Cal", "Dee", "Eve"), keeps("Bob", "Cal", "Dee", "Eve")):
            pairs = [(letter("chapter", "D"), struck), (letter("name", "A"), keeps("Ann", "Bob", "Cal", "Dee")),
                     (letter("line", "B"), drops("Cal", "Dee"))]
            for seed in range(16):
                self.assertEqual(walk(pairs, 2, seed), [1, 2], seed)
        for seed in range(8):
            # the first clue strikes all it can, and the second has no one left to strike; or the other way round, and the
            # first loses its only witness
            self.assertIsNone(walk([(letter("name", "A"), keeps("Ann", "Bob")), (letter("line", "B"), drops("Cal"))], 2, seed))
            # with no clue to finish on, every seed says none
            self.assertIsNone(walk([(letter("name", "A"), drops("Cal", "Dee", "Eve")), (letter("line", "B"), drops("Fay"))], 2, seed))
        # a board where no clue fits: each rule strikes everyone or nobody
        setup = builder.Setup(engine.Board(["Ann", "Bob", "Cal"], (1, 1, 1, 3)), "Ann", "Cal", "Bob", (), 0)
        rules = clues.candidates(setup.board, [])
        rules = tuple(rule for rule in rules if rule.value in ("Q", "X"))
        self.assertIsNone(clues._walk(setup, rules, clues._masks(setup.board, rules), 1, random.Random(0), riddles=(0, 0)))

    def test_every_clue_keeps_a_witness_who_is_not_the_victim(self):
        for setup, rules, _, chosen in finished_walks():
            board = setup.board
            picked = [rules[at] for at in chosen]
            struck = [engine.Rule("name", "is", setup.victim, False), engine.Rule("name", "is", setup.decoy, False)]
            for at in range(len(picked)):
                left = engine.survivors(picked[:at] + picked[at + 1:] + struck, board)
                self.assertNotEqual(left, [board.index(setup.killer)], (picked, at))
        # by hand: a clue whose only witness is the victim is never taken
        self.assertIsNone(walk([(letter("name", "A"), keeps("Ann", "Bob", "Hal")), (letter("line", "B"), drops("Hal"))], 2))
        self.assertIsNone(walk([(letter("name", "A"), keeps("Ann", "Bob", "Hal")), (letter("line", "B"), drops("Hal"))], 1))
        self.assertEqual(sorted(walk([(letter("name", "A"), keeps("Ann", "Bob", "Gus", "Hal")),
                                      (letter("line", "B"), drops("Gus", "Hal"))], 2)), [0, 1])
        # nor one that strikes every witness of a clue taken before it
        self.assertIsNone(walk([(letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), keeps("Ann", "Bob"))], 2))
        # nor one that leaves a clue taken before it no witness but the victim
        self.assertIsNone(walk([(letter("name", "A"), drops("Gus", "Hal")), (letter("line", "B"), keeps("Ann", "Bob", "Hal"))], 2))
        # a clue's witnesses are those no later clue strikes either: here the first loses Dee to the second and Cal to the
        # third, in whatever order they come
        three = [(letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), drops("Dee", "Eve", "Fay")),
                 (letter("page", "C"), drops("Cal", "Gus", "Hal"))]
        for seed in range(16):
            self.assertIsNone(walk(three, 3, seed), seed)

    def test_the_riddle_quota_holds(self):
        # on a chapter, two riddle clues owed at once seldom finish (a riddle clue strikes eight at most): see the hand-made
        # walks below for two
        for riddles in ((1, 2), (1, 1), (1, 3)):
            done = finished_walks(k=7, riddles=riddles, seeds=range(1, 4), tries=40)
            self.assertGreater(len(done), 2, riddles)
            for setup, rules, _, chosen in done:
                about = [rules[at] for at in chosen if rules[at].match == "is"]
                self.assertTrue(riddles[0] <= len(about) <= riddles[1], (riddles, about))
                for rule in about:
                    self.assertNotEqual(rule.value, setup.decoy)
                    self.assertIn(rule.scope, clues.RIDDLE_SCOPES)
        # by hand: three clues that finish, one of them a riddle clue about Cal, and one about the arrested person
        cal, bob = engine.Rule("near", "is", "Cal", False), engine.Rule("near", "is", "Bob", False)
        a, b = (letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), drops("Eve", "Fay"))
        for seed in range(8):
            self.assertIsNone(walk([a, b, (letter("page", "C"), drops("Gus", "Hal"))], 3, seed, riddles=(1, 2)))   # none owed is given
            self.assertEqual(sorted(walk([a, b, (cal, drops("Gus", "Hal"))], 3, seed, riddles=(1, 2))), [0, 1, 2])
            self.assertIsNone(walk([a, b, (bob, drops("Gus", "Hal"))], 3, seed, riddles=(1, 2)))               # never the arrested person
            self.assertEqual(sorted(walk([a, b, (letter("page", "C"), drops("Gus", "Hal"))], 3, seed)), [0, 1, 2])
            # one riddle clue too many
            two = [(engine.Rule("line", "is", "Dee", True), drops("Cal", "Dee")), b, (cal, drops("Gus", "Hal"))]
            self.assertIsNone(walk(two, 3, seed, riddles=(1, 1)))
            self.assertEqual(sorted(walk(two, 3, seed, riddles=(1, 2))), [0, 1, 2])
            self.assertEqual(sorted(walk(two, 3, seed, riddles=(2, 2))), [0, 1, 2])
            self.assertIsNone(walk(two, 3, seed, riddles=(3, 3)))
            # a riddle clue is no crime word, before or after one
            help_ = (letter("name", "HELP"), drops("Cal", "Dee"))
            self.assertEqual(sorted(walk([help_, b, (cal, drops("Gus", "Hal"))], 3, seed, riddles=(1, 2))), [0, 1, 2])
            self.assertEqual(sorted(walk([help_, b, (cal, drops("Gus", "Hal"))], 3, seed, riddles=(0, 1))), [0, 1, 2])

    def test_the_caps_hold(self):
        for setup, rules, _, chosen in finished_walks(k=7, seeds=range(1, 4), tries=40):
            picked = [rules[at] for at in chosen]
            for scope in engine.SCOPES:
                self.assertLessEqual(sum(rule.scope == scope for rule in picked), 2, picked)
            self.assertLessEqual(sum(rule.value in clues.CRIME_WORDS for rule in picked), 1, picked)
            self.assertEqual(len({(rule.match, rule.value) for rule in picked}), len(picked), picked)
        # by hand: three clues needed, each striking two
        hands = (drops("Cal", "Dee"), drops("Eve", "Fay"), drops("Gus", "Hal"))
        for seed in range(8):
            def three(*rules):
                return walk(list(zip(rules, hands)), 3, seed)
            self.assertEqual(sorted(three(letter("name", "A"), letter("name", "B"), letter("line", "C"))), [0, 1, 2])
            self.assertIsNone(three(letter("name", "A"), letter("name", "B"), letter("name", "C")))     # three of one scope
            self.assertIsNone(three(letter("name", "A"), letter("line", "A", False), letter("page", "C")))     # one letter and match twice
            self.assertEqual(sorted(three(letter("name", "A"), engine.Rule("line", "begins", "A"), letter("page", "C"))), [0, 1, 2])
            self.assertIsNone(three(letter("name", "HELP"), letter("line", "CLUE"), letter("page", "C")))     # two crime words
            self.assertEqual(sorted(three(letter("name", "HELP"), letter("line", "B"), letter("page", "C"))), [0, 1, 2])

    def test_the_best_few_are_drawn_from_and_a_clue_for_is_preferred(self):
        # nine clues that each finish alone: eight against, then one for; the clue for is among the best eight, and the
        # last clue against is not
        pairs = [(letter("name", value, False), keeps("Ann", "Bob")) for value in "ABCDEFGH"]
        pairs.append((letter("line", "I"), keeps("Ann", "Bob")))
        taken = {walk(pairs, 1, seed)[0] for seed in range(64)}
        self.assertEqual(taken, {0, 1, 2, 3, 4, 5, 6, 8})
        # a clue far from the curve's aim is never drawn while one near it is there: of eight, the aim after one clue of
        # two is four left
        near, far = (letter("name", "A"), keeps("Ann", "Bob", "Cal", "Dee")), (letter("line", "B"), drops("Eve"))
        last = (letter("page", "C"), drops("Cal", "Dee"))
        three = (letter("chapter", "D"), keeps("Ann", "Bob", "Cal"))       # leaves three, against an aim of four
        for seed in range(32):
            self.assertEqual(walk([near, far, last], 2, seed), [0, 2], seed)
            self.assertEqual(walk([near, three, last], 2, seed), [0, 2], seed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
