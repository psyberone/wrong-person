"""Clue selection: the clues a case may use, the walk that picks them, the proof, and a whole case from a seed (#10, #9, #2).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import dataclasses
import hashlib
import json
import os
import random
import string
import unittest
from unittest import mock

from wrong_person import builder, clues, engine, wording
import per_mutant


@per_mutant.cache
def shipped_table():
    """The shipped riddle table, read when a test first asks and not when this file is imported, so a broken table fails
    the tests that read it and leaves the rest of this file to run."""
    return wording.load_riddles()


@per_mutant.cache
def chapter():
    """Seed 1's chapter, built when a test first asks."""
    return builder.build_board(shipped_table(), 1)


def chapter_named():
    return [name for name, _ in chapter().riddles]


# The board of the engine's worked example
SMALL = engine.Board("Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split(), (1, 2, 2, 3))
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


def own_name_decides(rule, board, i):
    """This file's own reading of what a made case keeps to, written apart from clues.py: does suspect i's own name
    decide `rule`, or seem to? So for a letter clue next to or near them that their own name fits as well, and for a
    letter clue for (not against) on their line, page or chapter that no other name there meets. Never for a clue on
    the name itself, a clue against on a line, page or chapter, or a clue about a person named by riddle."""
    if rule.match == "is" or rule.scope == "name":
        return False
    if rule.scope in ("next_to", "near"):
        return engine.matches(rule.match, rule.value, board.upper[i])
    return rule.positive and not any(engine.matches(rule.match, rule.value, board.upper[j])
                                     for j in board.cells(rule.scope, i) if j != i)


def finished_walks(k=5, riddles=(1, 2), seeds=range(1, 7), tries=60):
    """Every walk that finished on the chapters of these seeds: (setup, rules, masks, positions chosen)."""
    done = []
    for seed in seeds:
        setup = builder.build_board(shipped_table(), seed)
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
        for board, named in ((SMALL, ["Michael", "Ruth"]), (chapter().board, chapter_named()), (SMALL, [])):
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
        for board, named in ((SMALL, ["Michael", "Ruth"]), (chapter().board, chapter_named())):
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


# A case made by hand on the small board: Maxwell did it, Amber is the victim, Michael is arrested, and one clue is about Holly
R = engine.Rule
NOTE = R("name", "is", "Michael", False)
HAND_RULES = (R("line", "is", "Holly", False),        # Holly's line is out: Holly, Jack, Ruth
              R("name", "ends", "SLAY", True),        # Amber, Edith and Simon are out, and Holly would be
              R("next_to", "ends", "NIGHT", False),   # Linda and Dennis are out, and Holly would be
              NOTE)
AMBER, MICHAEL, HOLLY = (wording.Riddle("the light between red and green"), wording.Riddle("the singer of Thriller"),
                         wording.Riddle("the plant that decks the halls"))
HAND_CASE = clues.Case(SMALL, HAND_RULES, "Maxwell", "Amber", "Michael",
                       (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", HOLLY)), 0)


def changed(**fields):
    return dataclasses.replace(HAND_CASE, **fields)


class Proof(unittest.TestCase):
    """prove: a case is handed over only when the engine and the wording prove it, whatever made it (#9, #2)."""

    def refused(self, case, message):
        with self.assertRaises(ValueError) as refused:
            clues.prove(case)
        self.assertEqual(str(refused.exception), message)

    def test_a_proved_case_is_returned_as_it_came(self):
        self.assertIs(clues.prove(HAND_CASE), HAND_CASE)
        self.assertEqual(engine.audit(HAND_RULES, SMALL).killer, SMALL.index("Maxwell"))
        # a riddle clue may be about the victim (decision 18), whose riddle is then listed once
        ruth = changed(rules=(R("line", "is", "Ruth", False),) + HAND_RULES[1:], victim="Ruth",
                       riddles=(("Ruth", HOLLY), ("Michael", MICHAEL)))
        self.assertIs(clues.prove(ruth), ruth)
        with self.assertRaises(AttributeError):          # a record, not to be changed
            HAND_CASE.killer = "Amber"

    def test_a_case_with_two_answers_is_refused(self):
        self.refused(changed(rules=HAND_RULES[:1] + HAND_RULES[2:]), "the case has 4 answers; it must have one")
        self.refused(changed(rules=HAND_RULES[:1] + (R("name", "contains", "Q"),) + HAND_RULES[2:]), "the case has 0 answers; it must have one")
        self.refused(changed(killer="Edith"), "the case's answer is 'Maxwell', not the killer 'Edith'")

    def test_a_droppable_clue_is_refused(self):
        self.refused(changed(rules=HAND_RULES[:2] + (R("name", "contains", "Z", False),) + HAND_RULES[2:]),
                     "rule 3 can be dropped, and the case still has one answer")

    def test_clues_needed_only_for_the_victim_are_refused(self):
        self.refused(changed(victim="Holly", riddles=(("Holly", HOLLY), ("Michael", MICHAEL))),
                     "rule 1 is needed only to strike the victim, whom a solver strikes for free")

    def test_a_clue_needed_only_for_the_victim_is_refused_wherever_it_stands(self):
        holly = {"victim": "Holly", "riddles": (("Holly", HOLLY), ("Michael", MICHAEL))}
        self.refused(changed(rules=(HAND_RULES[1], HAND_RULES[0], HAND_RULES[2], NOTE), **holly),
                     "rule 2 is needed only to strike the victim, whom a solver strikes for free")
        self.refused(changed(rules=(HAND_RULES[1], HAND_RULES[2], HAND_RULES[0], NOTE), **holly),
                     "rule 3 is needed only to strike the victim, whom a solver strikes for free")

    def test_a_case_with_two_notes_is_refused(self):
        self.refused(changed(rules=HAND_RULES[:3] + (R("name", "is", "Jack", False), NOTE)),
                     "the case holds 2 notes; it must hold one, as its last rule")
        self.refused(changed(rules=HAND_RULES[:3]), "the case holds 0 notes; it must hold one, as its last rule")

    def test_a_note_not_last_is_refused(self):
        self.refused(changed(rules=(NOTE,) + HAND_RULES[:3]), "the note is rule 1 of 4; it must be the last")

    def test_a_note_about_someone_else_is_refused(self):
        self.refused(changed(decoy="Edith", riddles=(("Amber", AMBER), ("Edith", MICHAEL), ("Holly", HOLLY))),
                     "the note strikes 'Michael', not the arrested person 'Edith'")

    def test_a_riddle_holding_the_name_is_refused(self):
        holly = (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", wording.Riddle("the plant Holly is named for")))
        self.refused(changed(riddles=holly), "rule 1 cannot be printed: the riddle 'the plant Holly is named for' gives the name away")
        michael = (("Amber", AMBER), ("Michael", wording.Riddle("Michael of the moonwalk")), ("Holly", HOLLY))
        self.refused(changed(riddles=michael), "the arrest cannot be printed: the riddle 'Michael of the moonwalk' gives the name away")
        amber = (("Amber", wording.Riddle("AMBER, the light")), ("Michael", MICHAEL), ("Holly", HOLLY))
        self.refused(changed(riddles=amber), "the victim's riddle cannot be printed: the riddle 'AMBER, the light' gives the name away")
        for blank in ("", "  "):
            self.refused(changed(riddles=(("Amber", AMBER), ("Michael", wording.Riddle(blank)), ("Holly", HOLLY))),
                         "the arrest cannot be printed: a named person is only ever printed as a riddle, and none was given")

    def test_a_named_person_without_a_riddle_is_refused(self):
        self.refused(changed(riddles=(("Amber", AMBER), ("Michael", MICHAEL))), "rule 1 is about 'Holly', who has no riddle in the case")
        self.refused(changed(riddles=(("Michael", MICHAEL), ("Holly", HOLLY))), "the victim, 'Amber', has no riddle in the case")
        self.refused(changed(riddles=(("Amber", AMBER), ("Holly", HOLLY))), "the arrested person, 'Michael', has no riddle in the case")
        # the riddles come in order: the victim's, the arrested person's, then those of the people the clues are about
        self.refused(changed(riddles=(("Michael", MICHAEL), ("Amber", AMBER), ("Holly", HOLLY))),
                     "the riddles must be for 'Amber', 'Michael', 'Holly', in that order; got 'Michael', 'Amber', 'Holly'")
        self.refused(changed(riddles=(("Amber", AMBER), ("Michael", MICHAEL), ("Holly", HOLLY), ("Ruth", HOLLY))),
                     "the riddles must be for 'Amber', 'Michael', 'Holly', in that order; got 'Amber', 'Michael', 'Holly', 'Ruth'")

    def test_the_victim_as_killer_is_refused(self):
        self.refused(changed(victim="Maxwell"), "the victim is the killer")
        self.refused(changed(victim="Michael"), "the victim is the arrested person")
        self.refused(changed(decoy="Maxwell"), "the arrested person is the killer")
        self.refused(changed(victim="Zed"), "the victim, 'Zed', is not on the board")
        self.refused(changed(killer="Zed"), "the killer, 'Zed', is not on the board")
        self.refused(changed(decoy="Zed"), "the arrested person, 'Zed', is not on the board")

    def test_a_riddle_clue_breaking_its_rules_is_refused(self):
        page = (R("page", "is", "Holly", False),) + HAND_RULES[1:]
        self.refused(changed(rules=page), "rule 1 points a riddle at the killer's page; a riddle clue is about the killer's line, or who is next to or near the killer")
        self.refused(changed(rules=(R("near", "is", "Michael", False),) + HAND_RULES[1:]),
                     "rule 1 is about the arrested person, whose riddle only the arrest prints")

    def test_a_riddle_clue_is_judged_on_every_scope_and_in_every_letter_case(self):
        about_holly = "rule 1 points a riddle at the killer's {}; a riddle clue is about the killer's line, or who is next to or near the killer"
        for scope, positive in (("page", True), ("page", False), ("chapter", True), ("chapter", False), ("name", True)):
            self.refused(changed(rules=(R(scope, "is", "Holly", positive),) + HAND_RULES[1:]), about_holly.format(scope))
        # next to and near pass that check: these two fail later, for an answer too many
        for scope in ("next_to", "near"):
            self.refused(changed(rules=(R(scope, "is", "Holly", False),) + HAND_RULES[1:]), "the case has 2 answers; it must have one")
        for michael in ("MICHAEL", "michael", "Michael"):
            for scope in ("line", "near"):
                self.refused(changed(rules=(R(scope, "is", michael, False),) + HAND_RULES[1:]),
                             "rule 1 is about the arrested person, whose riddle only the arrest prints")

    def test_names_are_matched_in_any_letter_case(self):
        for case in (changed(killer="MAXWELL"), changed(victim="amber"), changed(decoy="MICHAEL"),
                     changed(riddles=(("amber", AMBER), ("MICHAEL", MICHAEL), ("holly", HOLLY))),
                     changed(rules=(R("line", "is", "HOLLY", False),) + HAND_RULES[1:])):
            self.assertIs(clues.prove(case), case)

    def test_what_the_board_builder_keeps_to_about_riddles_is_checked_again(self):
        """A case made by hand is held to what build_board keeps to: the killer is never named by riddle, the victim's
        riddle may name a victim, the arrested person's riddle may name the arrested person, a riddle's kept-off names
        are off the board, and no one on it is a near-twin of a
        person named by riddle."""
        for maxwell in ("Maxwell", "maxwell"):
            for at in (0, 2):
                rules = list(HAND_RULES)
                rules[at] = R("near", "is", maxwell, True)
                self.refused(changed(rules=tuple(rules), riddles=HAND_CASE.riddles + (("Maxwell", HOLLY),)),
                             f"rule {at + 1} is about the killer, who is never named by riddle")
            self.refused(changed(riddles=HAND_CASE.riddles + ((maxwell.upper(), HOLLY),)),
                         "the killer, 'Maxwell', has a riddle in the case; the killer is never named by riddle")
        unmarked = wording.Riddle(AMBER.text, victim=False)
        for victim in (unmarked, wording.Riddle(AMBER.text, victim=1)):
            self.refused(changed(riddles=(("Amber", victim), ("Michael", MICHAEL), ("Holly", HOLLY))),
                         "the victim's riddle, for 'Amber', is not marked as one that may name a victim")
        # the arrested person's and a clue's riddle may be ones that may not name a victim
        for riddles in ((("Amber", AMBER), ("Michael", wording.Riddle(MICHAEL.text, victim=False)), ("Holly", HOLLY)),
                        (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", wording.Riddle(HOLLY.text, victim=False)))):
            case = changed(riddles=riddles)
            self.assertIs(clues.prove(case), case)
        for arrested in (wording.Riddle(MICHAEL.text, arrested=False), wording.Riddle(MICHAEL.text, arrested=1)):
            self.refused(changed(riddles=(("Amber", AMBER), ("Michael", arrested), ("Holly", HOLLY))),
                         "the arrested person's riddle, for 'Michael', is not marked as one that may name the arrested person")
        # and so in a case of two riddles, the victim's and the arrested person's
        two = clues.make_case(TINY_TABLE, 3, **TINY)
        (victim, theirs), (decoy, chosen) = two.riddles
        self.refused(dataclasses.replace(two, riddles=((victim, theirs), (decoy, dataclasses.replace(chosen, arrested=False)))),
                     f"the arrested person's riddle, for {decoy!r}, is not marked as one that may name the arrested person")
        # the victim's riddle is checked first
        self.refused(changed(riddles=(("Amber", unmarked), ("Michael", wording.Riddle(MICHAEL.text, arrested=False)),
                                      ("Holly", HOLLY))),
                     "the victim's riddle, for 'Amber', is not marked as one that may name a victim")
        # the victim's and a clue's riddle may be ones that may not name the arrested person
        for riddles in ((("Amber", wording.Riddle(AMBER.text, arrested=False)), ("Michael", MICHAEL), ("Holly", HOLLY)),
                        (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", wording.Riddle(HOLLY.text, arrested=False)))):
            case = changed(riddles=riddles)
            self.assertIs(clues.prove(case), case)
        # a kept-off name on the board, in any letter case, on any person's riddle
        for at, off, on in ((2, "JACK", "Jack"), (0, "ruth", "Ruth"), (1, "Oscar", "Oscar")):
            riddles = list(HAND_CASE.riddles)
            name, riddle = riddles[at]
            riddles[at] = (name, wording.Riddle(riddle.text, keep_off=("Zed", off)))
            self.refused(changed(riddles=tuple(riddles)), f"the riddle for {name!r} keeps {off!r} off the board, and {on!r} is on it")
        kept_off = (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", wording.Riddle(HOLLY.text, keep_off=("Zed", "Hollie"))))
        case = changed(riddles=kept_off)
        self.assertIs(clues.prove(case), case)
        for kept in (["Jack"], "Jack", (5,)):
            riddles = (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", wording.Riddle(HOLLY.text, keep_off=kept)))
            got = type(kept).__name__ if not isinstance(kept, tuple) else "int in it"
            self.refused(changed(riddles=riddles), f"the riddle for 'Holly' must keep off a tuple of names, got {got}")
        # a near-twin of a person named by riddle on the board: of a clue's person, of the arrested person, of the victim
        for twin, of in (("Holli", "Holly"), ("Michel", "Michael"), ("Ambers", "Amber")):
            names = list(SMALL.names)
            names[names.index("Oscar")] = twin
            self.refused(changed(board=engine.Board(names, SMALL.shape)),
                         f"{of!r}, named by riddle, is a near-twin of {twin!r}, who is on the board as well")

    def test_parts_of_the_wrong_kind_are_refused(self):
        self.refused(HAND_RULES, "case must be a clues.Case, got tuple")
        self.refused(changed(board=list(SMALL.names)), "the board must be an engine.Board, got list")
        self.refused(changed(rules=list(HAND_RULES)), "the rules must be a tuple of engine.Rule, got list")
        self.refused(changed(rules=HAND_RULES[:3] + (["name", "is", "Michael", False],)), "the rules must be a tuple of engine.Rule, got list in it")
        for what, field in (("killer", "killer"), ("victim", "victim"), ("arrested person", "decoy")):
            self.refused(changed(**{field: 5}), f"the {what} must be a name, got int")
        for seed in (-1, True, "0"):
            got = seed if type(seed) is int else type(seed).__name__
            self.refused(changed(seed=seed), f"the seed must be a whole number 0 or more, got {got}")
        # the message names the kind that came: the whole's, or the first wrong pair's, or the wrong part's of it
        for riddles, got in (([("Amber", AMBER)], "list"), (None, "NoneType"), ((("Amber", AMBER), ["Holly", HOLLY]), "list in it"),
                             ((("Amber",),), "a tuple of 1 in it"), ((("Amber", AMBER, AMBER),), "a tuple of 3 in it"),
                             (((5, AMBER),), "int as a name in it"), ((("Amber", "the light"),), "str as a riddle in it")):
            self.refused(changed(riddles=riddles), f"the riddles must be a tuple of (name, wording.Riddle) pairs, got {got}")


def digest(case):
    """The SHA-256 of what a case prints and proves: the names, the rules, the three people and each riddle's text."""
    parts = [list(case.board.names), [rule.to_list() for rule in case.rules], case.killer, case.victim, case.decoy,
             [[name, riddle.text] for name, riddle in case.riddles]]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def again(case):
    """The case made again from its own parts, so prove sees a record nothing else has touched."""
    return clues.Case(case.board, case.rules, case.killer, case.victim, case.decoy, case.riddles, case.seed)


# Seed 1's case at the defaults, the same on every Python the package supports. It moved for #56: the victim is drawn
# among 42 riddles, not 80
SEED_1_DIGEST = "5a5235cfb24f12fbb164381e0c8da45a1e3259f426a5cc95e532b7cb4db32c8e"


def sweep(seeds):
    """The seeds a sweep of make_case builds: every one of them in an ordinary run, and a tenth under mutmut.

    Under mutmut the tests that reach a mutant run again for each one, and every mutant in the board builder, the
    engine or the wording reaches make_case. The whole sweep, 200 seeds and 80 more with options, there overran the
    mutation job's limit, 20 minutes then. A mutant is still killed by the cheaper tests and by the seeds left; the whole sweep
    holds in every ordinary run, on each Python the tests run on. mutmut 3 sets MUTANT_UNDER_TEST through the whole
    of its run, and no ordinary run sets it."""
    return range(seeds // 10 if "MUTANT_UNDER_TEST" in os.environ else seeds)


@per_mutant.cache
def seed_1():
    """Seed 1's case at the defaults, made once, in the first test that asks: a fault that stops make_case fails that test."""
    return clues.make_case(shipped_table(), 1)


class MakeCase(unittest.TestCase):
    """make_case: a chapter's case from a seed, proved in the same call, the same on every Python (#10, #9, #2)."""

    @property
    def case(self):
        return seed_1()

    def refused(self, message, *args, **options):
        with self.assertRaises(ValueError) as refused:
            clues.make_case(*args, **options)
        self.assertEqual(str(refused.exception), message)

    def test_a_chapter_case_is_proved_and_whole(self):
        case = self.case
        self.assertIsInstance(case, clues.Case)
        self.assertEqual(len(case.rules), 6)
        self.assertEqual(case.rules[-1], engine.Rule("name", "is", case.decoy, False))
        self.assertIn(sum(rule.match == "is" for rule in case.rules[:-1]), (1, 2))
        self.assertEqual(len(case.board), 192)
        self.assertEqual(case.seed, 1)
        self.assertEqual([name for name, _ in case.riddles][:2], [case.victim, case.decoy])
        self.assertIs(clues.prove(case), case)
        made = again(case)
        self.assertIs(clues.prove(made), made)

    def test_the_same_seed_gives_the_same_case_on_every_python(self):
        self.assertEqual(clues.make_case(shipped_table(), 1), self.case)
        self.assertEqual(digest(self.case), SEED_1_DIGEST)
        # twenty seeds, twenty cases: on a board of 48, which is quick enough for every mutant that reaches this test
        self.assertEqual(len({digest(clues.make_case(shipped_table(), seed, shape=(1, 2, 6, 4))) for seed in range(1, 21)}), 20)

    def test_the_sweep_is_whole_in_every_ordinary_run(self):
        # mutmut 3.6.0 sets MUTANT_UNDER_TEST through the whole of its run: "stats" while it learns which tests reach
        # which code, "" for the clean run, "fail" for the forced failure, then each mutant's name. No ordinary run does.
        with mock.patch.dict(os.environ):
            os.environ.pop("MUTANT_UNDER_TEST", None)
            self.assertEqual((sweep(200), sweep(20)), (range(200), range(20)))
            for under in ("stats", "", "fail", "wrong_person.clues.x_make_case__mutmut_1"):
                os.environ["MUTANT_UNDER_TEST"] = under
                self.assertEqual((sweep(200), sweep(20)), (range(20), range(2)), under)

    def test_no_cached_result_is_carried_from_one_mutant_to_another(self):
        # mutmut forks each mutant's run from the run that filled the caches: a result kept under one mutant, or under
        # none, is made again under another
        made = []
        counted = per_mutant.cache(lambda seed: made.append(seed) or len(made))
        with mock.patch.dict(os.environ):
            os.environ.pop("MUTANT_UNDER_TEST", None)
            self.assertEqual((counted(1), counted(1)), (1, 1))
            for under in ("stats", "wrong_person.clues.x_make_case__mutmut_1", "wrong_person.clues.x_make_case__mutmut_2"):
                os.environ["MUTANT_UNDER_TEST"] = under
                self.assertEqual((counted(1), counted(1)), (len(made), len(made)), under)
        self.assertEqual(made, [1, 1, 1, 1])
        for cached in (shipped_table, chapter, seed_1):     # this file's caches are all kept so
            self.assertTrue(hasattr(cached, "__wrapped__") and cached.__module__ == __name__ and
                            cached.__code__ is per_mutant.cache(lambda: 0).__code__, cached.__name__)

    def test_every_seed_builds_a_proved_case(self):
        for options in ({"shape": (1, 2, 6, 4)}, {"shape": (2, 2, 6, 4)}, {"clues": 4}, {"clues": 7}):
            for seed in sweep(20):
                case = clues.make_case(shipped_table(), seed, **options)
                self.assertEqual(len(case.rules), options.get("clues", 5) + 1, (options, seed))
                self.assertEqual(len(case.board), {(1, 2, 6, 4): 48, (2, 2, 6, 4): 96}.get(options.get("shape"), 192))
                clues.prove(again(case))
        for seed in sweep(200):
            case = clues.make_case(shipped_table(), seed)
            self.assertEqual((len(case.rules), case.seed), (6, seed))
            self.assertIn(sum(rule.match == "is" for rule in case.rules[:-1]), (1, 2), seed)
            clues.prove(again(case))
            for who in (case.killer, case.decoy):        # no clue is decided by the killer's or the arrested person's own name
                self.assertEqual([rule for rule in case.rules[:-1] if own_name_decides(rule, case.board, case.board.index(who))],
                                 [], (seed, who))

    def test_an_unproved_case_cannot_be_returned(self):
        # a walk that hands back clues one of which can be dropped: prove refuses them, and nothing is returned
        with mock.patch.object(clues, "_walk", lambda setup, rules, masks, k, rng, riddles: list(range(k))):
            with self.assertRaises(ValueError):
                clues.make_case(shipped_table(), 1)

    def test_supplied_names_hold(self):
        off = self.case.board.names[0]
        case = clues.make_case(shipped_table(), 1, include=["Zinnia"], exclude=[off], killer="Quentin")
        self.assertEqual(case.killer, "Quentin")
        self.assertIn("Zinnia", case.board.names)
        self.assertNotIn(off, case.board.names)
        self.assertTrue(clues.make_case(shipped_table(), 1, killer_initial="j").killer.startswith("J"))
        # a pool of names fills the board: every name on it is from the pool, or a person named by riddle
        pool = sorted(builder.load_names())[:250]
        self.assertEqual([name for name in clues.make_case(shipped_table(), 1, names=pool).board.names
                          if name not in pool and name not in shipped_table()], [])
        self.assertTrue([name for name in self.case.board.names if name not in pool and name not in shipped_table()])

    def test_the_tries_go_on_to_the_last_walk_and_the_next_board(self):
        # walks that fail as often as asked, then walk as before: seed 3 on this board finishes on its first walk (since #52
        # left out the clues the killer's and the arrested person's own names decide, seed 1 needs more; seed 7, used
        # here until #56 marked 38 riddles never the victim, no longer finishes on its first, nor seed 4, used until #63
        # drew the arrested person only among riddles that may name them: it now takes 6)
        def failing(times):
            calls, real = [], clues._walk

            def walk(*args, **options):
                calls.append(None)
                return None if len(calls) <= times else real(*args, **options)
            return walk
        first = clues.make_case(shipped_table(), 3, shape=(1, 2, 6, 4))
        with mock.patch.object(clues, "_walk", failing(clues.WALKS - 1)):
            self.assertEqual(clues.make_case(shipped_table(), 3, shape=(1, 2, 6, 4)).board, first.board)     # the last walk
        with mock.patch.object(clues, "_walk", failing(clues.WALKS)):
            second = clues.make_case(shipped_table(), 3, shape=(1, 2, 6, 4))                                 # the next board
        self.assertNotEqual(second.board, first.board)
        made = again(second)
        self.assertIs(clues.prove(made), made)
        with mock.patch.object(clues, "_walk", failing(clues.WALKS * (clues.BOARDS - 1))):
            clues.make_case(shipped_table(), 3, shape=(1, 2, 6, 4))                                          # the last board
        with mock.patch.object(clues, "_walk", failing(clues.WALKS * clues.BOARDS)):
            with self.assertRaises(ValueError):
                clues.make_case(shipped_table(), 3, shape=(1, 2, 6, 4))
        self.assertEqual((clues.BOARDS, clues.WALKS), (30, 200))

    def test_wrong_input_is_refused(self):
        for seed, got in ((-1, "-1"), (True, "bool"), ("1", "str")):
            self.refused(f"seed must be a whole number 0 or more, got {got}", shipped_table(), seed)
        for count, got in ((2, "2"), (10, "10"), (True, "bool"), (5.0, "float")):
            self.refused(f"clues must be a whole number from 3 to 9, got {got}", shipped_table(), 1, clues=count)
        for quota in ((0, 1), (2, 1), (1, 5)):
            self.refused(f"riddles must be a pair of whole numbers with 0 < low <= high <= 4 (one less than the clues), "
                         f"got {quota}", shipped_table(), 1, riddles=quota)
        # the message names the kind that came: the whole's, or the wrong end's
        for quota, got in (([1, 2], "list"), (None, "NoneType"), ((1,), "a tuple of 1"), ((1, 2, 3), "a tuple of 3"),
                           ((1, "2"), "str in it"), ((True, 1), "bool in it"), ((1, 2.0), "float in it")):
            self.refused(f"riddles must be a pair of whole numbers, low and high, got {got}", shipped_table(), 1, riddles=quota)
        # a board option is refused as build_board refuses it, in its own words
        for option in ({"shape": (1, 1, 1, 2)}, {"place": "Mars"}, {"level": "tricky"}, {"killer": 5}):
            with self.assertRaises(ValueError) as built:
                builder.build_board(shipped_table(), 0, **option)
            self.refused(str(built.exception), shipped_table(), 1, **option)

    def test_a_board_whose_draw_falls_short_is_passed_over(self):
        # seven people, of whom Mark is a near-twin of Marks and of Mart: some draws find only five who can share a board
        people = ("Mark", "Marks", "Mart", "Holly", "Simon", "Dennis", "Linda")
        table = {name: [wording.Riddle(f"the one known as person {at}")] for at, name in enumerate(people)}
        seeds, real = [], builder.build_board

        def counted(table, seed, **options):
            seeds.append(seed)
            return real(table, seed, **options)
        with mock.patch.object(builder, "build_board", counted):
            case = clues.make_case(table, 0)
        self.assertGreater(len(seeds), 1)
        with self.assertRaises(ValueError) as short:
            real(table, seeds[0])
        self.assertTrue(str(short.exception).startswith(f"seed {seeds[0]}'s draw found only 5 of the 6 people"))
        self.assertEqual(case.board, real(table, seeds[-1]).board)
        made = again(case)
        self.assertIs(clues.prove(made), made)
        # Ann, Anna, Anne and Anny are near-twins of each other: every draw finds at most four of the six people needed,
        # so no board is built and no walk runs, and the error says so, with the caller's seed and the last draw's count
        twins = {name: [wording.Riddle(f"the one known as person {at}")]
                 for at, name in enumerate(("Ann", "Anna", "Anne", "Anny", "Bob", "Cal", "Dee"))}
        seeds.clear()
        with mock.patch.object(builder, "build_board", counted), self.assertRaises(ValueError) as none:
            clues.make_case(twins, 0)
        self.assertEqual(len(seeds), 30)
        with self.assertRaises(ValueError) as last:
            real(twins, seeds[-1])
        found = str(last.exception).split("'s draw ", 1)[1].split("; ", 1)[0]
        self.assertTrue(found.startswith("found only "), found)
        self.assertEqual(str(none.exception), "seed 0: on all 30 boards the riddle table gave too few people who can "
                         f"share a board, and no board was built; the last draw {found}")
        # anything else build_board refuses is refused at once, in its words
        for option, words in (({"level": "tricky"}, "level must be 'easy', 'medium' or 'hard', got 'tricky'"),
                              ({"names": ["Ann"] * 3}, None)):
            seeds.clear()
            with mock.patch.object(builder, "build_board", counted), self.assertRaises(ValueError) as refused:
                clues.make_case(table, 0, **option)
            self.assertEqual(len(seeds), 1, option)
            if words is not None:
                self.assertEqual(str(refused.exception), words)

    def test_every_way_to_no_case_says_what_was_tried(self):
        # the words name the boards really built: all of them, all but one, some (the others' draws falling short), or
        # none, and then the last short draw's own count, whichever draw that was. Two boards are built for real, once
        # each, and handed out again, so the test is quick under mutmut and in an ordinary run alike
        small = builder.build_board(shipped_table(), 0, shape=(1, 1, 2, 4))
        quota = builder.build_board(shipped_table(), 0, shape=(1, 2, 6, 4))

        def falls_short(setup, shorts):
            calls = []

            def stand_in(table, seed, **options):
                calls.append(seed)
                if len(calls) not in shorts:
                    return setup
                raise ValueError(f"seed {seed}'s draw found only {len(calls) % 6} of the 6 people needed from the riddle "
                                 "table for US at easy who can share a board; the draw does not search, so another seed may "
                                 "build one, or none may")
            return stand_in
        nothing = mock.patch.object(clues, "_walk", lambda *args, **options: None)
        for shorts, words in (((), "seed 2: no case was found on 30 boards with 200 walks on each"),
                              ((7,), "seed 2: no case was found on 29 boards with 200 walks on each, and the draws for the "
                                     "other 1 found too few people from the riddle table who can share a board"),
                              ({n for n in range(1, 31) if n % 3}, "seed 2: no case was found on 10 boards with 200 walks "
                               "on each, and the draws for the other 20 found too few people from the riddle table who can "
                               "share a board"),
                              (range(1, 31), "seed 2: on all 30 boards the riddle table gave too few people who can share "
                               "a board, and no board was built; the last draw found only 0 of the 6 people needed from the "
                               "riddle table for US at easy who can share a board")):
            with mock.patch.object(builder, "build_board", falls_short(small, set(shorts))), nothing:
                self.refused(words, shipped_table(), 2)
        # a quota no board can meet is told on the first board built, however many draws fell short before it
        with mock.patch.object(builder, "build_board", falls_short(quota, {1, 2, 3})):
            self.refused("riddles asks for at least 6 riddle clues, and a board names 5 people a clue may be about",
                         shipped_table(), 1, clues=7, riddles=(6, 6), shape=(1, 2, 6, 4))

    def test_no_case_ends_in_a_plain_error(self):
        # a board of eight holds five people besides the killer, the arrested person and the victim: six clues cannot each
        # strike a witness of their own (the walk's five riddle clues, owed first, end each walk early: 3 s on a loaded Mac)
        self.refused("seed 3: no case was found on 30 boards with 200 walks on each", shipped_table(), 3, clues=6, riddles=(5, 5),
                     shape=(1, 1, 2, 4))
        # a board names five people a clue may be about, and no two clues are about one person
        self.refused("riddles asks for at least 6 riddle clues, and a board names 5 people a clue may be about",
                     shipped_table(), 1, clues=7, riddles=(6, 6), shape=(1, 2, 6, 4))

    def test_each_end_of_the_clue_count_builds(self):
        # seeds that build quickly at each end: 3 clues on seed 1, 9 on seed 2 (seed 0 until #56, now 49 walks to seed 2's 1)
        for count, seed in ((3, 1), (9, 2)):
            case = clues.make_case(shipped_table(), seed, clues=count)
            self.assertEqual(len(case.rules), count + 1)
            made = again(case)
            self.assertIs(clues.prove(made), made)

    def test_the_high_end_of_the_riddle_quota_is_kept(self):
        # seed 173 at nine clues on a small board: allowed up to eight riddle clues, the walk takes two; held to one, one.
        # Seed 20 until #56, which made it 203 walks; seed 173 takes 38
        options = {"clues": 9, "shape": (1, 2, 6, 4)}
        for quota, held in (((1, 8), 2), ((1, 1), 1)):
            case = clues.make_case(shipped_table(), 173, riddles=quota, **options)
            self.assertEqual(sum(rule.match == "is" for rule in case.rules[:-1]), held, quota)
            made = again(case)
            self.assertIs(clues.prove(made), made)

    def test_the_riddle_quota_is_met(self):
        # at the defaults a case holds one riddle clue; asked for two, it holds two. Seeds that find two quickly: 25 walks
        # in all, where seeds 1, 2 and 3, used until #56, took 1743, and seeds 14, 71 and 72, used until #63 drew the
        # arrested person only among riddles that may name them, now take 550
        for seed in (98, 100, 112):
            case = clues.make_case(shipped_table(), seed, riddles=(2, 2))
            self.assertEqual(sum(rule.match == "is" for rule in case.rules[:-1]), 2, seed)
            made = again(case)
            self.assertIs(clues.prove(made), made)


# A board of sixteen for walks given by hand: Ann did it, Bob is arrested, the last is the victim
SIXTEEN = engine.Board([f"N{chr(65 + i)}" for i in range(16)], (1, 1, 1, 16))


def sixteen(*at):
    return sum(1 << i for i in at)


# A riddle table and a name pool made by hand, for cases on a board of twelve that take a few thousandths of a second
TINY_TABLE = {name: [wording.Riddle(f"the one called number {at}")]
              for at, name in enumerate("Amos Bert Cora Dina Ezra Finn Gail Hugo".split())}
TINY_POOL = "Nell Otto Pia Quin Rosa Saul Tess Umar Vera Wade Xena Yuri Zane".split()
TINY = {"clues": 3, "riddles": (1, 1), "shape": (1, 1, 3, 4), "names": TINY_POOL}
# Seed 0 of the tiny table, by digest(). It moved with #52, though the case before held no clue that the killer's or the
# arrested person's own name decides: the walk is now handed fewer rules, so its draws fall otherwise.
TINY_0_DIGEST = "e1af1657d4eddd810aabe5d3fc3436ddd64b2649c69be6e92c51c658c1992890"


def tiny(seed, **options):
    return clues.make_case(TINY_TABLE, seed, **dict(TINY, **options))


class ByHand(unittest.TestCase):
    """The walk, the fit and the shuffle on small things made by hand: quick, so they are the first a fault meets."""

    def test_a_tiny_case_is_the_same_on_every_python(self):
        case = tiny(0)
        self.assertEqual(digest(case), TINY_0_DIGEST)
        made = again(case)
        self.assertIs(clues.prove(made), made)

    def test_a_riddle_marked_never_arrested_may_name_the_victim_or_be_in_a_clue(self):
        # every riddle but Hugo's is marked never the arrested person (#63), and Hugo's never the victim: Hugo is
        # arrested in every case, and the victim and each person a clue is about have a riddle marked so
        table = {name: [dataclasses.replace(riddle, arrested=name == "Hugo", victim=name != "Hugo")]
                 for name, (riddle,) in TINY_TABLE.items()}
        in_a_clue = 0
        for seed in range(5):
            case = clues.make_case(table, seed, **TINY)
            self.assertEqual(case.decoy, "Hugo", seed)
            self.assertEqual([chosen.arrested for _, chosen in case.riddles], [False, True] + [False] * (len(case.riddles) - 2))
            in_a_clue += len(case.riddles) - 2
            made = again(case)
            self.assertIs(clues.prove(made), made)
        self.assertGreater(in_a_clue, 0)

    def test_the_walks_by_hand_of_the_slower_tests(self):
        # the walks by hand of the tests above that first walk whole chapters, on their own
        cal = engine.Rule("near", "is", "Cal", False)
        a, b = (letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), drops("Eve", "Fay"))
        two = [(engine.Rule("line", "is", "Dee", True), drops("Cal", "Dee")), b, (cal, drops("Gus", "Hal"))]
        help_ = (letter("name", "HELP"), drops("Cal", "Dee"))
        hands = (drops("Cal", "Dee"), drops("Eve", "Fay"), drops("Gus", "Hal"))
        for seed in range(4):
            self.assertIsNone(walk(two, 3, seed, riddles=(1, 1)))
            self.assertEqual(sorted(walk(two, 3, seed, riddles=(2, 2))), [0, 1, 2])
            self.assertEqual(sorted(walk([help_, b, (cal, drops("Gus", "Hal"))], 3, seed, riddles=(0, 1))), [0, 1, 2])
            self.assertEqual(sorted(walk([a, b, (cal, drops("Gus", "Hal"))], 3, seed, riddles=(1, 2))), [0, 1, 2])

            def three(*rules):
                return walk(list(zip(rules, hands)), 3, seed)
            self.assertEqual(sorted(three(letter("name", "A"), letter("name", "B"), letter("line", "C"))), [0, 1, 2])
            self.assertIsNone(three(letter("name", "A"), letter("name", "B"), letter("name", "C")))
            self.assertIsNone(three(letter("name", "A"), letter("line", "A", False), letter("page", "C")))
            self.assertIsNone(walk([(letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), keeps("Ann", "Bob"))], 2, seed))
            self.assertIsNone(walk([(letter("name", "A"), drops("Gus", "Hal")), (letter("line", "B"), keeps("Ann", "Bob", "Hal"))], 2, seed))
            # the second clue keeps Cal, whom the first struck: the third need not strike Cal again
            self.assertEqual(sorted(walk([(letter("name", "A"), drops("Cal", "Dee")), (letter("line", "B"), drops("Dee", "Eve")),
                                          (letter("page", "C"), drops("Dee", "Fay", "Gus", "Hal"))], 3, seed)), [0, 1, 2])

    def test_a_fit_is_a_whole_number_rounded_down(self):
        # 3 kept of 10 with 2 to go: 3 ** 2 against 2 * 10, so the ratio is 20 / 9, and no exact fraction
        self.assertEqual(clues._fit(3, 10, 2, False), 20 * clues._SCALE // 9)
        self.assertIs(type(clues._fit(3, 10, 2, False)), int)
        self.assertEqual(clues._fit(3, 10, 2, True), 20 * 4 ** 2 * clues._SCALE // (9 * 5 ** 2))

    def test_a_clue_at_the_edge_of_the_best_is_among_them(self):
        # 16 suspects, 2 clues to go: keeping 7 fits best; keeping 9 is (9 / 7) ** 2 off it, which is WITHIN exactly
        setup = builder.Setup(SIXTEEN, "NA", "NP", "NB", (), 0)
        seven = (letter("name", "A", False), sixteen(*range(7)))         # clues against: no bonus to round
        nine = (letter("line", "B", False), sixteen(*range(9)))
        last = (letter("page", "C", False), sixteen(0, 1, *range(9, 15)))
        self.assertEqual(clues._fit(9, 16, 2, False) * clues.WITHIN[1] ** 2, clues._fit(7, 16, 2, False) * clues.WITHIN[0] ** 2)
        rules, masks = zip(seven, nine, last)
        firsts = {clues._walk(setup, rules, masks, 2, random.Random(seed), riddles=(0, 0))[0] for seed in range(32)}
        self.assertIn(1, firsts)

    def test_a_clue_that_strikes_only_the_victim_is_never_taken(self):
        # on a board of three, the clue that leaves the killer and the arrested person strikes the victim alone
        setup = builder.Setup(engine.Board(["Ann", "Bob", "Hal"], (1, 1, 1, 3)), "Ann", "Hal", "Bob", (), 0)
        rule = letter("name", "A")
        for k in (1, 2):
            self.assertIsNone(clues._walk(setup, (rule,), (0b011,), k, random.Random(0), riddles=(0, 0)))

    def test_one_crime_word_of_two_letters_or_more_at_most(self):
        an, be = engine.Rule("name", "contains", "AN"), engine.Rule("line", "contains", "BE")
        a, b = letter("name", "A"), letter("line", "B")
        strikes = (drops("Cal", "Dee", "Eve"), drops("Fay", "Gus", "Hal"))
        for seed in range(8):
            self.assertIsNone(walk(list(zip((an, be), strikes)), 2, seed), seed)
            self.assertEqual(sorted(walk(list(zip((an, b), strikes)), 2, seed)), [0, 1])
            self.assertEqual(sorted(walk(list(zip((a, be), strikes)), 2, seed)), [0, 1])
        # nor after a clue of one letter between them
        three = [(an, drops("Cal", "Dee")), (letter("page", "C"), drops("Eve", "Fay")), (be, drops("Gus", "Hal"))]
        for seed in range(8):
            self.assertIsNone(walk(three, 3, seed), seed)

    def test_a_riddle_clue_about_the_arrested_person_is_never_taken(self):
        for value in ("Bob", "bob", "BOB"):
            self.assertIsNone(walk([(engine.Rule("near", "is", value, False), keeps("Ann", "Bob"))], 1, riddles=(0, 1)))
        self.assertEqual(walk([(engine.Rule("near", "is", "Cal", False), keeps("Ann", "Bob"))], 1, riddles=(0, 1)), [0])

    def test_a_mask_holds_the_board_and_no_more(self):
        rules = clues.candidates(SMALL, [])
        masks = clues._masks(SMALL, rules)
        everyone = (1 << len(SMALL)) - 1
        for rule, mask in zip(rules, masks):
            self.assertEqual(mask & ~everyone, 0, rule)
            self.assertGreaterEqual(mask, 0, rule)
        of = dict(zip(rules, masks))
        for rule, mask in of.items():
            if not rule.positive:
                self.assertEqual(mask, everyone & ~of[dataclasses.replace(rule, positive=True)], rule)


class Spied(unittest.TestCase):
    """make_case seen from inside: what it hands the walk, and how it shuffles what the walk gives back."""

    def spy(self, seed):
        walks, real = [], clues._walk

        def watched(setup, rules, masks, k, rng, **options):
            chosen = real(setup, rules, masks, k, rng, **options)
            walks.append((setup, rules, masks, None if chosen is None else list(chosen), rng.getstate()))
            return chosen
        with mock.patch.object(clues, "_walk", watched):
            case = tiny(seed)
        return case, walks

    def test_the_walk_is_handed_only_rules_true_of_the_killer_and_the_arrested_person(self):
        case, walks = self.spy(1)
        self.assertEqual(len(case.rules), 4)            # three clues: the low end of the count, built
        for setup, rules, masks, _, _ in walks:
            both = 1 << setup.board.index(setup.killer) | 1 << setup.board.index(setup.decoy)
            self.assertTrue(all(mask & both == both for mask in masks))
            everyone = clues.candidates(setup.board, [name for name, _ in setup.riddles if name != setup.decoy])
            whole = clues._masks(setup.board, everyone)
            killer, decoy = setup.board.index(setup.killer), setup.board.index(setup.decoy)
            self.assertEqual(rules, tuple(rule for rule, mask in zip(everyone, whole) if mask & both == both
                                          and not own_name_decides(rule, setup.board, killer)
                                          and not own_name_decides(rule, setup.board, decoy)))
            self.assertLess(len(rules), sum(mask & both == both for mask in whole))     # some were left out for it

    def test_the_clues_are_shuffled_with_the_same_random(self):
        moved = 0
        for seed in range(10):
            case, walks = self.spy(seed)
            _, rules, _, chosen, state = walks[-1]
            rng = random.Random()
            rng.setstate(state)
            order = list(chosen)
            for at in range(len(order) - 1, 0, -1):
                other = builder._below(rng, at + 1)
                order[at], order[other] = order[other], order[at]
            self.assertEqual(case.rules[:-1], tuple(rules[at] for at in order), seed)
            moved += order[:2] != chosen[:2]
        self.assertGreater(moved, 0)

    def test_every_way_to_no_case_on_a_tiny_board(self):
        # MakeCase's test of the same name, on boards of the tiny table
        small = builder.build_board(TINY_TABLE, 0, shape=(1, 1, 3, 4), names=TINY_POOL)

        def falls_short(shorts):
            calls = []

            def stand_in(table, seed, **options):
                calls.append(seed)
                if len(calls) not in shorts:
                    return small
                raise ValueError(f"seed {seed}'s draw found only {len(calls) % 6} of the 6 people needed from the riddle "
                                 "table for US at easy who can share a board; the draw does not search, so another seed may "
                                 "build one, or none may")
            return stand_in
        nothing = mock.patch.object(clues, "_walk", lambda *args, **options: None)
        no_rules = mock.patch.object(clues, "candidates", lambda *args: ())      # nothing to walk on, quickly
        for shorts, words in (((), "seed 2: no case was found on 30 boards with 200 walks on each"),
                              ((7,), "seed 2: no case was found on 29 boards with 200 walks on each, and the draws for the "
                                     "other 1 found too few people from the riddle table who can share a board"),
                              (range(1, 31), "seed 2: on all 30 boards the riddle table gave too few people who can share "
                               "a board, and no board was built; the last draw found only 0 of the 6 people needed from the "
                               "riddle table for US at easy who can share a board")):
            with mock.patch.object(builder, "build_board", falls_short(set(shorts))), nothing, no_rules:
                with self.assertRaises(ValueError) as refused:
                    tiny(2)
                self.assertEqual(str(refused.exception), words)
        with self.assertRaises(ValueError) as refused:
            tiny(1, clues=7, riddles=(6, 6))
        self.assertEqual(str(refused.exception), "riddles asks for at least 6 riddle clues, and a board names 5 people a "
                         "clue may be about")


# The board of the tiny table's seed 0, by hand: Pia did it, Cora is arrested, Gail is the victim. Two clues fixed, and a
# third that varies: with the note, the three prove the case unless the third is decided by Pia's or Cora's own name.
#     Umar Hugo Zane Cora
#     Gail Ezra Bert Xena
#     Quin Finn Yuri Pia
@per_mutant.cache
def tiny_setup():
    return builder.build_board(TINY_TABLE, 0, shape=(1, 1, 3, 4), names=TINY_POOL)


TWO = (R("near", "is", "Hugo", False), R("name", "contains", "A", True))
FAIR = (R("near", "contains", "X", True),           # Xena is near both, and neither name holds an X
        R("line", "contains", "U", True),           # Quin and Yuri on Pia's line, Umar and Hugo on Cora's
        R("line", "contains", "B", False),          # a clue against on a line is never met through one's own name
        R("next_to", "begins", "B", False))
# each third clue that one's own name decides, and the words prove refuses it in
UNFAIR = ((R("near", "contains", "P", False), "rule 3 is about who is near the killer, and the killer's own name, 'Pia', fits it too"),
          (R("near", "contains", "C", False), "rule 3 is about who is near the arrested person, and the arrested person's own "
                                              "name, 'Cora', fits it too"),
          (R("next_to", "contains", "JAIL", True), "rule 3 is about who is next to the killer, and the killer's own name, 'Pia', "
                                                   "fits it too"),
          (R("line", "contains", "COP", True), "rule 3 is met on the killer's line only by the killer's own name, 'Pia'"),
          (R("line", "begins", "CRYPT", True), "rule 3 is met on the arrested person's line only by the arrested person's own "
                                               "name, 'Cora'"))


def tiny_hand(third):
    """The tiny board's case with TWO and `third` for clues, made by hand as make_case would make it."""
    setup = tiny_setup()
    said = dict(setup.riddles)
    return clues.Case(setup.board, TWO + (third, R("name", "is", "Cora", False)), "Pia", "Gail", "Cora",
                      tuple((name, said[name]) for name in ("Gail", "Cora", "Hugo")), 0)


class OwnName(unittest.TestCase):
    """No clue of a made case is met, or seems met, through the killer's or the arrested person's own name (#52)."""

    def test_which_clues_one_s_own_name_decides(self):
        board = tiny_setup().board
        pia, quin, xena = (board.index(name) for name in ("Pia", "Quin", "Xena"))
        for rule, at, decides in (
                # next to and near: decided whenever one's own name fits, for or against, whatever the others hold
                (R("next_to", "contains", "P", True), pia, True), (R("next_to", "begins", "P", False), pia, True),
                (R("next_to", "ends", "A", True), pia, True), (R("near", "contains", "I", False), pia, True),
                (R("next_to", "contains", "Y", True), pia, False), (R("near", "ends", "I", True), pia, False),
                (R("near", "begins", "PROWL", False), pia, True), (R("near", "begins", "GUN", False), pia, False),
                # a line, page or chapter, for: decided when no other name there meets it
                (R("line", "contains", "P", True), pia, True), (R("line", "contains", "I", True), pia, False),
                (R("page", "contains", "Q", True), quin, True), (R("page", "contains", "Q", True), pia, False),
                (R("chapter", "begins", "X", True), xena, True), (R("chapter", "ends", "N", True), quin, False),
                (R("line", "ends", "A", True), xena, False), (R("line", "ends", "A", True), pia, True),
                # against on a line, page or chapter; a clue on the name itself; a clue about a person named by riddle
                (R("line", "begins", "P", False), pia, False), (R("page", "contains", "Q", False), quin, False),
                (R("name", "contains", "P", True), pia, False), (R("name", "begins", "P", False), pia, False),
                (R("next_to", "is", "Pia", False), pia, False), (R("line", "is", "Pia", True), pia, False),
                (R("near", "is", "Yuri", True), pia, False)):
            self.assertIs(clues._own_name_decides(rule, board, at), decides, (rule, board.names[at]))
            self.assertIs(own_name_decides(rule, board, at), decides, (rule, board.names[at]))

    def test_a_case_whose_clue_one_s_own_name_decides_is_refused(self):
        for third in FAIR:
            case = tiny_hand(third)
            self.assertIs(clues.prove(case), case)
        for third, words in UNFAIR:
            with self.assertRaises(ValueError) as refused:
                clues.prove(tiny_hand(third))
            self.assertEqual(str(refused.exception), words)
        # wherever the clue stands, in any letter case of the names; the killer is named when both own names decide it
        jail = tiny_hand(R("next_to", "contains", "JAIL", True))
        for case, words in ((dataclasses.replace(jail, rules=jail.rules[2:3] + jail.rules[:2] + jail.rules[3:]),
                             "rule 1 is about who is next to the killer, and the killer's own name, 'Pia', fits it too"),
                            (dataclasses.replace(jail, killer="PIA"),
                             "rule 3 is about who is next to the killer, and the killer's own name, 'Pia', fits it too"),
                            (dataclasses.replace(tiny_hand(UNFAIR[1][0]), decoy="cora"), UNFAIR[1][1])):
            with self.assertRaises(ValueError) as refused:
                clues.prove(case)
            self.assertEqual(str(refused.exception), words)
        # on the engine's worked example: next to a name containing A, as Maxwell's and Michael's own names do; on
        # Michael's line, a name containing C, which only Michael's own name holds there
        for rule, words in ((R("next_to", "contains", "A", True), "rule 3 is about who is next to the killer, and the "
                             "killer's own name, 'Maxwell', fits it too"),
                            (R("line", "contains", "C", True), "rule 3 is met on the arrested person's line only by the "
                             "arrested person's own name, 'Michael'")):
            with self.assertRaises(ValueError) as refused:
                clues.prove(changed(rules=HAND_RULES[:2] + (rule, NOTE)))
            self.assertEqual(str(refused.exception), words)
        line_r = changed(rules=HAND_RULES[:2] + (R("line", "contains", "R", True), NOTE))     # Amber's R, on their line
        self.assertIs(clues.prove(line_r), line_r)

    def test_a_page_or_chapter_clue_one_s_own_name_decides_is_refused_in_its_own_words(self):
        # tiny cases on a board of two chapters, each of two pages of one line: their first clue swapped for a clue on a
        # page or a chapter, one that another name there meets (proved), or one only the killer's or the arrested
        # person's own name meets (refused, the place named as it is)
        #     seed 7:  Vera Amos Hugo | Xena Yuri Zane || Ezra Otto Nell | Gail Cora Dina      Otto did it, Ezra is arrested
        #     seed 14: Nell Yuri Bert | Finn Umar Gail || Wade Pia Cora | Dina Vera Hugo        Vera did it, Hugo is arrested
        for seed, first, words in (
                (14, R("page", "ends", "A", True), None), (14, R("chapter", "contains", "W", True), None),
                (7, R("page", "ends", "O", True), "rule 1 is met on the killer's page only by the killer's own name, 'Otto'"),
                (14, R("page", "contains", "O", True), "rule 1 is met on the arrested person's page only by the arrested "
                                                       "person's own name, 'Hugo'"),
                (14, R("chapter", "contains", "V", True), "rule 1 is met on the killer's chapter only by the killer's own "
                                                          "name, 'Vera'"),
                (14, R("chapter", "contains", "H", True), "rule 1 is met on the arrested person's chapter only by the "
                                                          "arrested person's own name, 'Hugo'")):
            made = tiny(seed, shape=(2, 2, 1, 3))
            self.assertNotEqual(made.rules[0].match, "is", seed)
            case = dataclasses.replace(made, rules=(first,) + made.rules[1:])
            if words is None:
                self.assertIs(clues.prove(case), case)
                continue
            with self.assertRaises(ValueError) as refused:
                clues.prove(case)
            self.assertEqual(str(refused.exception), words)

    def test_make_case_never_takes_a_clue_one_s_own_name_decides(self):
        # make_case on the tiny board, handed the two clues and a third: it takes a fair third, and with an unfair one
        # no walk can finish, as when no case is found (prove's refusal would be other words)
        setup = tiny_setup()
        for third in FAIR + tuple(rule for rule, _ in UNFAIR):
            with mock.patch.object(builder, "build_board", lambda table, seed, **options: setup), \
                    mock.patch.object(clues, "candidates", lambda *args: TWO + (third,)):
                if third in FAIR:
                    case = tiny(0)
                    self.assertEqual(case, dataclasses.replace(tiny_hand(third), rules=case.rules), third)
                    self.assertEqual(set(case.rules[:-1]), set(TWO + (third,)), third)
                else:
                    with self.assertRaises(ValueError) as refused:
                        tiny(0)
                    self.assertEqual(str(refused.exception), "seed 0: no case was found on 30 boards with 200 walks on each")

    def test_no_tiny_case_has_a_clue_one_s_own_name_decides(self):
        # quick enough to run whole under mutmut: the sweep of chapters in MakeCase holds the same on the shipped table
        for seed in range(30):
            case = tiny(seed)
            for who in (case.killer, case.decoy):
                at = case.board.index(who)
                self.assertEqual([rule for rule in case.rules[:-1] if own_name_decides(rule, case.board, at)], [], (seed, who))


if __name__ == "__main__":
    unittest.main(verbosity=2)
