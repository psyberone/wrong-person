"""Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v"""
import collections
import contextlib
import dataclasses
import importlib
import inspect
import io
import itertools
import json
import os
import pkgutil
import random
import subprocess
import sys
import tempfile
import types
import unicodedata
import unittest
import unittest.mock
from pathlib import Path

import wrong_person
from wrong_person import builder, casefile, cli, clues
from wrong_person import engine as e
from wrong_person import wording

# A 12-name board: 1 chapter, 2 pages, 2 lines per page, 3 names per line.
#
#   PAGE 1                        PAGE 2
#   Michael  Maxwell  Amber       Linda   Simon  Dennis
#   Carrie   Edith    Oscar       Holly   Jack   Ruth
NAMES = "Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split()
SHAPE = (1, 2, 2, 3)

# A complete case on that board: Maxwell did it, and Michael is the decoy.
CASE = [
    e.Rule("page", "begins", "L", False),      # page 2 is out
    e.Rule("next_to", "contains", "A", True),  # leaves Michael, Maxwell, Amber, Edith
    e.Rule("name", "begins", "A", False),      # Amber is out
    e.Rule("near", "begins", "HELP", True),    # Edith is out (her own E doesn't count)
    e.Rule("name", "is", "Michael", False),    # the decoy falls
]
RIDDLE = "the singer of Thriller"              # how Michael is named on a page
SRC = str(Path(wording.__file__).parents[1])   # so a child process can import the package


def who(board, indices):
    return [board.names[i] for i in indices]


class Geometry(unittest.TestCase):
    def setUp(self):
        self.b = e.Board(NAMES, SHAPE)

    def cells(self, scope, name):
        return who(self.b, self.b.cells(scope, self.b.index(name)))

    def test_containers_include_the_suspect(self):
        self.assertEqual(self.cells("name", "Edith"), ["Edith"])
        self.assertEqual(self.cells("line", "Edith"), ["Carrie", "Edith", "Oscar"])
        self.assertEqual(self.cells("page", "Edith"), NAMES[:6])
        self.assertEqual(self.cells("chapter", "Edith"), NAMES)

    def test_neighbours_exclude_the_suspect(self):
        self.assertEqual(self.cells("next_to", "Edith"), ["Carrie", "Oscar"])
        self.assertEqual(self.cells("next_to", "Michael"), ["Maxwell"])        # end of a line
        self.assertEqual(self.cells("near", "Edith"),
                         ["Michael", "Maxwell", "Amber", "Carrie", "Oscar"])
        self.assertEqual(self.cells("near", "Michael"), ["Maxwell", "Carrie", "Edith"])

    def test_neighbours_never_cross_a_page(self):
        # Amber ends a line of page 1. Simon and Dennis sit level with her on page 2.
        self.assertEqual(self.cells("next_to", "Amber"), ["Maxwell"])
        self.assertEqual(self.cells("near", "Amber"), ["Maxwell", "Edith", "Oscar"])

    def test_chapters_are_separate(self):
        #   CHAPTER 1          CHAPTER 2
        #   Ann  Bob  Cat      Dan  Eve  Fay
        two = e.Board("Ann Bob Cat Dan Eve Fay".split(), (2, 1, 1, 3))
        cells = lambda scope, name: who(two, two.cells(scope, two.index(name)))
        self.assertEqual(cells("chapter", "Cat"), ["Ann", "Bob", "Cat"])
        self.assertEqual(cells("page", "Dan"), ["Dan", "Eve", "Fay"])
        self.assertEqual(cells("line", "Cat"), ["Ann", "Bob", "Cat"])
        self.assertEqual(cells("next_to", "Ann"), ["Bob"])
        self.assertEqual(cells("near", "Cat"), ["Bob"])

    def test_a_board_knows_how_many_names_it_holds(self):
        self.assertEqual(len(self.b), 12)

    def test_a_name_is_found_whatever_its_case(self):
        self.assertEqual(self.b.index("ruth"), 11)
        self.assertEqual(self.b.index("MICHAEL"), 0)

    def test_a_board_keeps_its_own_copy_of_the_names(self):
        names = list(NAMES)
        board = e.Board(names, SHAPE)
        names[0] = "Zed"
        self.assertEqual(board.names[0], "Michael")
        self.assertEqual(board.index("Michael"), 0)

    def test_the_names_a_rule_looks_at_cannot_be_edited(self):
        for scope in e.SCOPES:
            self.assertIsInstance(self.b.cells(scope, 0), tuple, scope)
            with self.assertRaises(TypeError, msg=scope):
                self.b._scopes[scope][0] = (5,)           # nor can a suspect's whole row be swapped

    def test_bad_boards_are_refused(self):
        with self.assertRaisesRegex(ValueError, r"^shape \(1, 2, 2, 3\) needs 12 names, got 11$"):
            e.Board(NAMES[:-1], SHAPE)
        with self.assertRaisesRegex(ValueError, "^names on a board must be unique$"):
            e.Board(NAMES[:-1] + ["michael"], SHAPE)          # duplicate, any case

    def test_a_name_that_is_not_all_letters_is_refused(self):
        with self.assertRaisesRegex(ValueError, "^names must be letters only$"):
            e.Board(NAMES[:-1] + ["R2D2"], SHAPE)

    def test_a_name_that_is_not_text_is_refused(self):
        for name in (None, 5, b"Ruth", ["Ruth"]):
            with self.assertRaisesRegex(ValueError, "^names must be letters only$", msg=repr(name)):
                e.Board(NAMES[:-1] + [name], SHAPE)

    def test_a_shape_is_four_positive_whole_numbers(self):
        with self.assertRaisesRegex(ValueError, r"^shape must be four positive whole numbers "
                                                r"\(chapters, pages, lines, names per line\), got \(-1, -2, 2, 3\)$"):
            e.Board(NAMES, (-1, -2, 2, 3))            # the sizes still multiply to twelve
        for shape, names in (((0, 2, 2, 3), []), ((1, 0, 2, 3), []), ((1, 2, 0, 3), []), ((1, 2, 2, 0), []),
                             ((1, 2, -2, -3), NAMES), ((1, 2, 2), NAMES[:4]), ((1, 2, 2, 3, 1), NAMES),
                             ((1.0, 2, 2, 3), NAMES), ((1, 2, 2, 3.0), NAMES), (("1", "2", "2", "3"), NAMES),
                             ((True, 2, 2, 3), NAMES), ((1, 2, 2, False), [])):
            with self.assertRaisesRegex(ValueError, "^shape must be four positive whole numbers", msg=shape):
                e.Board(names, shape)

    def test_a_shape_that_is_not_a_list_at_all_gets_the_same_refusal(self):
        for shape in (12, None):
            with self.assertRaises(ValueError) as refused:
                e.Board(NAMES, shape)
            self.assertEqual(str(refused.exception), "shape must be four positive whole numbers "
                                                     f"(chapters, pages, lines, names per line), got {shape!r}")

    def test_names_and_shape_may_each_be_read_only_once(self):
        board = e.Board(iter(NAMES), iter(SHAPE))
        self.assertEqual((list(board.names), board.shape), (NAMES, SHAPE))
        again, _ = e.case_from_json(e.case_to_json(board, CASE))
        self.assertEqual((again.names, again.shape), (board.names, board.shape))

    def test_a_boards_names_cannot_be_edited_in_place(self):
        for held in (self.b.names, self.b.upper, self.b.where):
            self.assertIsInstance(held, tuple)

    def test_near_reaches_one_line_up_or_down_and_no_further(self):
        #   Ann Bob Cat
        #   Dan Eve Fay
        #   Gus Hal Ivy
        tall = e.Board("Ann Bob Cat Dan Eve Fay Gus Hal Ivy".split(), (1, 1, 3, 3))
        near_bob = [tall.names[j] for j in tall.cells("near", tall.index("Bob"))]
        self.assertEqual(near_bob, ["Ann", "Cat", "Dan", "Eve", "Fay"])


class Semantics(unittest.TestCase):
    def setUp(self):
        self.b = e.Board(NAMES, SHAPE)

    def holds(self, name, *rule):
        return e.holds(e.Rule(*rule), self.b, self.b.index(name))

    def test_own_name_counts_in_a_container(self):
        # Ruth is the only R on her page: the page rule is still true of her.
        self.assertTrue(self.holds("Ruth", "page", "begins", "R", True))
        self.assertTrue(self.holds("Holly", "page", "begins", "R", True))
        self.assertFalse(self.holds("Edith", "page", "begins", "R", True))

    def test_own_name_does_not_count_for_neighbours(self):
        self.assertFalse(self.holds("Ruth", "next_to", "begins", "R", True))
        self.assertFalse(self.holds("Ruth", "near", "begins", "R", True))
        self.assertTrue(self.holds("Jack", "next_to", "begins", "R", True))

    def test_negative_is_the_exact_opposite(self):
        for rule in e.rule_space(self.b, ["A", "HELP"], ["Michael"]):
            if rule.positive:
                flipped = e.Rule(rule.scope, rule.match, rule.value, False)
                for i in range(len(self.b)):
                    self.assertNotEqual(e.holds(rule, self.b, i), e.holds(flipped, self.b, i))

    def test_letter_sets_mean_any_one(self):
        self.assertTrue(self.holds("Holly", "name", "begins", "HELP", True))
        self.assertTrue(self.holds("Linda", "name", "begins", "HELP", True))
        self.assertFalse(self.holds("Simon", "name", "begins", "HELP", True))
        self.assertTrue(self.holds("Ruth", "name", "ends", "HELP", True))

    def test_a_letter_list_means_any_one_for_contains_too(self):
        # No name has both an X and a K; Maxwell has the X and Jack has the K.
        rule = e.Rule("name", "contains", "XK")
        self.assertEqual(who(self.b, e.survivors([rule], self.b)), ["Maxwell", "Jack"])

    def test_is_means_the_whole_name(self):
        board = e.Board("Fred Freddie Bert Albert".split(), (1, 1, 2, 2))
        self.assertEqual(who(board, e.survivors([e.Rule("name", "is", "Fred")], board)), ["Fred"])
        self.assertEqual(who(board, e.survivors([e.Rule("name", "is", "Bert")], board)), ["Bert"])

    def test_case_does_not_matter(self):
        self.assertTrue(self.holds("Amber", "name", "contains", "a", True))
        self.assertTrue(self.holds("Maxwell", "next_to", "is", "MICHAEL", True))

    def test_is_rules(self):
        self.assertFalse(self.holds("Michael", "name", "is", "Michael", False))   # "not Michael"
        self.assertTrue(self.holds("Maxwell", "name", "is", "Michael", False))
        self.assertTrue(self.holds("Michael", "page", "is", "Michael", True))     # own name counts
        self.assertFalse(self.holds("Michael", "next_to", "is", "Michael", True))

    def test_bad_rules_are_refused(self):
        for bad in [("street", "contains", "A"), ("page", "rhymes", "A"),
                    ("page", "contains", ""), ("page", "contains", "AA"), ("page", "contains", "A1")]:
            with self.assertRaises(ValueError):
                e.Rule(*bad)

    def test_a_letter_may_not_repeat_in_another_case(self):
        with self.assertRaisesRegex(ValueError, "^letter set repeats a letter: 'Aa'$"):
            e.Rule("page", "contains", "Aa")

    def test_a_rule_cannot_be_changed_once_made(self):
        rule = e.Rule("page", "begins", "L", False)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rule.positive = True
        self.assertEqual(len({rule, e.Rule("page", "begins", "L", False)}), 1)   # and can sit in a set

    def test_the_rule_space_is_the_whole_vocabulary(self):
        rules = list(e.rule_space(self.b, ["A", "HELP"], ["Michael", "Carrie"]))
        expected = {e.Rule(scope, match, value, positive)
                    for scope in ("name", "line", "page", "chapter", "next_to", "near")
                    for match, values in (("contains", ("A", "HELP")), ("begins", ("A", "HELP")),
                                          ("ends", ("A", "HELP")), ("is", ("Michael", "Carrie")))
                    for value in values
                    for positive in (True, False)}
        expected -= {e.Rule("name", "is", "Michael"), e.Rule("name", "is", "Carrie")}   # never the killer outright
        self.assertEqual(len(expected), 94)       # 6 places x 4 matches x 2 values x 2 ways, less those two
        self.assertEqual(set(rules), expected)
        self.assertEqual(len(rules), 94)          # and nothing comes out twice

    def test_a_rule_is_for_or_against_and_nothing_else(self):
        for scope, match, value in (("page", "begins", "L"), ("line", "is", "Michael")):
            for positive in (None, "false", 0, 1, 2):
                with self.assertRaises(ValueError) as refused:
                    e.Rule(scope, match, value, positive)
                self.assertEqual(str(refused.exception), f"positive must be True or False, got {positive!r}")

    def test_a_value_that_is_not_text_is_refused(self):
        for match in ("contains", "is"):
            for value in (5, None, ["L", "M"], b"L"):
                with self.assertRaises(ValueError) as refused:
                    e.Rule("page", match, value)
                self.assertEqual(str(refused.exception), f"value must be letters, got {value!r}")

    def test_named_people_come_in_the_order_given(self):
        given = ["Ruth", "Michael", "Holly", "Carrie"]
        rules = list(e.rule_space(self.b, [], given))
        self.assertEqual([r.value for r in rules if r.scope == "near" and r.positive], given)

    def test_an_unknown_match_is_refused_by_matches_too(self):
        with self.assertRaisesRegex(ValueError, "^unknown match 'rhymes'$"):
            e.matches("rhymes", "A", "AMBER")


class TheRuleSpace(unittest.TestCase):
    """What rule_space takes and what it turns away (issue #3)."""

    def setUp(self):
        self.b = e.Board(NAMES, SHAPE)

    def test_the_space_is_a_tuple(self):
        space = e.rule_space(self.b, ["A", "HELP"], ["Michael"])
        self.assertIsInstance(space, tuple)
        self.assertEqual(len(space), 72 + 11)     # 6 places x 3 matches x 2 sets x 2 ways, and 11 about Michael

    def test_a_tuple_is_taken_as_a_list_is(self):
        self.assertEqual(e.rule_space(self.b, ("A", "HELP"), ("Michael",)),
                         e.rule_space(self.b, ["A", "HELP"], ["Michael"]))

    def test_a_kind_of_list_or_of_tuple_is_taken_too(self):
        class Shortlist(list):
            pass
        Pair = collections.namedtuple("Pair", "first second")
        self.assertEqual(e.rule_space(self.b, Shortlist(["A", "HELP"]), Shortlist(["Michael"])),
                         e.rule_space(self.b, ["A", "HELP"], ["Michael"]))
        self.assertEqual(e.rule_space(self.b, Pair("A", "HELP"), Pair("Michael", "Ruth")),
                         e.rule_space(self.b, ["A", "HELP"], ["Michael", "Ruth"]))

    def test_nothing_given_is_an_empty_space(self):
        self.assertEqual(e.rule_space(self.b, []), ())
        self.assertEqual(e.rule_space(self.b, [], []), ())

    def test_the_killer_is_never_named_outright(self):
        space = e.rule_space(self.b, ["A"], ["Michael", "Carrie"])
        self.assertEqual([r for r in space if r.scope == "name" and r.match == "is"],
                         [e.Rule("name", "is", "Michael", False), e.Rule("name", "is", "Carrie", False)])

    def test_a_named_person_must_be_on_the_board(self):
        with self.assertRaises(ValueError) as refused:
            e.rule_space(self.b, ["A"], ["Michael", "Zebedee"])
        self.assertEqual(str(refused.exception), "'Zebedee' is named but is not on the board")

    def test_part_of_a_name_on_the_board_is_not_on_it_and_nor_is_more_than_one(self):
        # Maxwell, Michael, Ruth and Jack are on the board. "Max" begins one of them, "Well" ends
        # it, "Ich" is in the middle of another, and "Ruthie" and "Jackson" each hold one whole.
        for name in ("Max", "Well", "Ich", "Ruthie", "Jackson"):
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, [], [name])
            self.assertEqual(str(refused.exception), f"{name!r} is named but is not on the board")

    def test_a_named_person_is_found_whatever_the_case_and_kept_as_given(self):
        space = e.rule_space(self.b, [], ["ruth", "MICHAEL"])
        self.assertEqual([r.value for r in space if r.scope == "near" and r.positive], ["ruth", "MICHAEL"])

    def test_a_named_person_is_found_however_the_board_writes_its_names(self):
        in_capitals = e.Board([name.upper() for name in NAMES], SHAPE)
        space = e.rule_space(in_capitals, [], ["Ruth", "michael"])
        self.assertEqual([r.value for r in space if r.scope == "near" and r.positive], ["Ruth", "michael"])
        with_a_capital_inside = e.Board(["McCoy" if name == "Ruth" else name for name in NAMES], SHAPE)
        space = e.rule_space(with_a_capital_inside, [], ["Mccoy", "MCCOY"])
        self.assertEqual([r.value for r in space if r.scope == "near" and r.positive], ["Mccoy", "MCCOY"])

    def test_a_letter_set_is_kept_as_given(self):
        self.assertEqual({r.value for r in e.rule_space(self.b, ["help", "A", "Clue"])}, {"help", "A", "Clue"})

    def test_one_piece_of_text_is_not_a_list(self):
        for given in ("HELP", "A", "", b"HELP"):
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, given)
            self.assertEqual(str(refused.exception), f"letter sets must be a list or a tuple, got {given!r}")
        for given in ("Ruth", "", b"Ruth"):
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, ["A"], given)
            self.assertEqual(str(refused.exception), f"named people must be a list or a tuple, got {given!r}")

    def test_only_a_list_or_a_tuple_is_taken(self):
        def givens():
            return (None, 5, {"A", "E"}, frozenset({"A"}), {"A": 1}, iter(["A"]), (x for x in ["A"]),
                    range(3), collections.deque(["A"]), bytearray(b"HELP"), collections.UserList(["A"]))
        for given in givens():
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, given)
            self.assertEqual(str(refused.exception), f"letter sets must be a list or a tuple, got {given!r}")
        for given in givens():
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, ["A"], given)
            self.assertEqual(str(refused.exception), f"named people must be a list or a tuple, got {given!r}")

    def test_what_is_wrong_is_refused_at_the_call(self):
        for letter_sets, named, said in ((["A", "A1"], [], "value must be letters, got 'A1'"),
                                         (["A", "LL"], [], "letter set repeats a letter: 'LL'"),
                                         (["A", 5], [], "value must be letters, got 5"),
                                         (["A"], ["Ruth", 5], "value must be letters, got 5"),
                                         (["A"], ["Ruth", "R2"], "value must be letters, got 'R2'")):
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, letter_sets, named)      # not walked: the call itself refuses
            self.assertEqual(str(refused.exception), said)

    def test_the_first_thing_wrong_is_the_one_named(self):
        for letter_sets, named, said in (("A", "Ruth", "letter sets must be a list or a tuple, got 'A'"),
                                         (["A1"], "Ruth", "named people must be a list or a tuple, got 'Ruth'"),
                                         (["A", "A1"], ["Zebedee"], "value must be letters, got 'A1'"),
                                         (["A", "LL"], ["Zebedee"], "letter set repeats a letter: 'LL'"),
                                         (["A"], ["Zebedee", "R2"], "'Zebedee' is named but is not on the board"),
                                         (["A1", "LL"], [], "value must be letters, got 'A1'"),
                                         (["LL", "A1"], [], "letter set repeats a letter: 'LL'"),
                                         (["A"], ["R2", "Zebedee"], "value must be letters, got 'R2'"),
                                         # a list cannot go in a set, so these two say nothing was made one
                                         (["A", ["H", "E"]], [], "value must be letters, got ['H', 'E']"),
                                         (["A"], ["Ruth", ["Jack"]], "value must be letters, got ['Jack']")):
            with self.assertRaises(ValueError) as refused:
                e.rule_space(self.b, letter_sets, named)
            self.assertEqual(str(refused.exception), said)

    def test_the_rules_come_in_one_order(self):
        letter_sets, named = ["HELP", "A", "CLUE"], ["Michael", "Ruth", "Carrie"]      # in neither alphabetical order nor order of length, either way
        space = e.rule_space(self.b, letter_sets, named)
        self.assertEqual([scope for scope, _ in itertools.groupby(rule.scope for rule in space)],
                         ["name", "line", "page", "chapter", "next_to", "near"])
        on_a_line = [(r.match, r.value, r.positive) for r in space if r.scope == "line"]
        self.assertEqual(on_a_line, [
            ("contains", "HELP", True), ("contains", "HELP", False), ("contains", "A", True), ("contains", "A", False),
            ("contains", "CLUE", True), ("contains", "CLUE", False),
            ("begins", "HELP", True), ("begins", "HELP", False), ("begins", "A", True), ("begins", "A", False),
            ("begins", "CLUE", True), ("begins", "CLUE", False),
            ("ends", "HELP", True), ("ends", "HELP", False), ("ends", "A", True), ("ends", "A", False),
            ("ends", "CLUE", True), ("ends", "CLUE", False),
            ("is", "Michael", True), ("is", "Michael", False), ("is", "Ruth", True), ("is", "Ruth", False),
            ("is", "Carrie", True), ("is", "Carrie", False)])
        self.assertEqual((letter_sets, named), (["HELP", "A", "CLUE"], ["Michael", "Ruth", "Carrie"]))   # and are left so
        for scope in ("page", "chapter", "next_to", "near"):
            self.assertEqual([(r.match, r.value, r.positive) for r in space if r.scope == scope], on_a_line)
        self.assertEqual([(r.match, r.value, r.positive) for r in space if r.scope == "name"],
                         [rule for rule in on_a_line if rule[0] != "is" or not rule[2]])   # the same, less the killer's own

    def test_each_list_is_copied_once_so_what_was_checked_is_what_is_used(self):
        def shifty(kind, at_first, later):
            """A list or a tuple that holds something else each time it is walked after the first."""
            class Shifty(kind):
                walks = 0

                def __iter__(self):
                    self.walks += 1
                    return super().__iter__() if self.walks == 1 else iter(later)

            return Shifty(at_first)

        for kind in (list, tuple):
            named = shifty(kind, ["Ruth"], ["Zebedee"])
            self.assertEqual(e.rule_space(self.b, [], named), e.rule_space(self.b, [], ["Ruth"]))
            letter_sets = shifty(kind, ["A"], ["HELP"])
            self.assertEqual(e.rule_space(self.b, letter_sets, []), e.rule_space(self.b, ["A"], []))
            self.assertEqual((named.walks, letter_sets.walks), (1, 1))

    def test_what_is_given_twice_comes_out_twice(self):
        self.assertEqual(len(e.rule_space(self.b, ["A", "A"])), 72)
        self.assertEqual(len(e.rule_space(self.b, [], ["Ruth", "Ruth"])), 22)


class Properties(unittest.TestCase):
    """Things that must be true on any board, checked on random ones."""

    POOL = ("Aaron Beth Carl Dawn Evan Faye Gus Hope Ian Jade Kyle Lena Max Nora Owen Pia "
            "Quin Rae Seth Tess Uma Vic Wade Xena Yuri Zane Abel Bree Cody Dee Eli Fern "
            "Glen Hal Iris Joy Kai Lou Mae Ned Opal Paz Remy Sky Ty Val Wes Zoe").split()

    def boards(self):
        rng = random.Random(2026)
        for _ in range(25):
            names = rng.sample(self.POOL, 48)
            yield e.Board(names, (2, 2, 3, 4)), rng

    def test_scopes_nest(self):
        # found in a smaller scope => found in every scope that contains it
        wider = {"name": ["line"], "line": ["page"], "page": ["chapter"],
                 "next_to": ["line", "near"], "near": ["page"]}
        for board, rng in self.boards():
            for _ in range(40):
                match = rng.choice(("contains", "begins", "ends"))
                value = rng.choice("AEIORSTLN")
                for small, bigs in wider.items():
                    for i in range(len(board)):
                        if e.holds(e.Rule(small, match, value), board, i):
                            for big in bigs:
                                self.assertTrue(e.holds(e.Rule(big, match, value), board, i))

    def test_container_rules_cannot_split_a_container(self):
        for board, rng in self.boards():
            for scope in ("line", "page", "chapter"):
                rule = e.Rule(scope, rng.choice(("contains", "begins", "ends")), rng.choice("AEIORST"))
                for i in range(len(board)):
                    verdicts = {e.holds(rule, board, j) for j in board.cells(scope, i)}
                    self.assertEqual(len(verdicts), 1)

    def test_same_inputs_same_answer_in_every_run(self):
        # Python walks a set of words in a different order from one run to the next
        # (PYTHONHASHSEED), so code that leaned on a set's order would change its answer.
        script = ("from wrong_person import engine as e\n"
                  "names = 'Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth'.split()\n"
                  "board = e.Board(names, (1, 2, 2, 3))\n"
                  "rules = list(e.rule_space(board, ['A', 'HELP'], ['Michael', 'Carrie', 'Holly', 'Ruth']))\n"
                  "print([r.to_list() for r in rules])\n"
                  "print([e.survivors([r], board) for r in rules])\n"
                  "print(e.audit(rules[:5], board), e.case_to_json(board, rules[:3]))\n"
                  "open_case = [e.Rule('page', 'begins', 'L', False), e.Rule('name', 'is', 'Michael', False)]\n"
                  "print(e.decoys(open_case, board, 1))\n")       # five decoys: an order to get wrong
        runs = set()
        for seed in ("1", "2", "3"):
            run = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60,
                                 env={**os.environ, "PYTHONPATH": SRC, "PYTHONHASHSEED": seed})
            self.assertEqual(run.returncode, 0, run.stderr)
            runs.add(run.stdout)
        self.assertEqual(len(runs), 1)


class WholeCase(unittest.TestCase):
    def setUp(self):
        self.b = e.Board(NAMES, SHAPE)

    def test_the_worked_example_step_by_step(self):
        steps = [who(self.b, e.survivors(CASE[:k], self.b)) for k in range(1, 6)]
        self.assertEqual(steps[0], NAMES[:6])
        self.assertEqual(steps[1], ["Michael", "Maxwell", "Amber", "Edith"])
        self.assertEqual(steps[2], ["Michael", "Maxwell", "Edith"])
        self.assertEqual(steps[3], ["Michael", "Maxwell"])
        self.assertEqual(steps[4], ["Maxwell"])

    def test_it_is_sound_and_ends_on_the_decoy(self):
        report = e.audit(CASE, self.b)
        self.assertTrue(report.sound)
        self.assertEqual(self.b.names[report.killer], "Maxwell")
        self.assertEqual(who(self.b, e.decoys(CASE, self.b, report.killer)), ["Michael"])

    def test_clue_order_does_not_matter(self):
        rng = random.Random(1)
        for _ in range(20):
            shuffled = CASE[:]
            rng.shuffle(shuffled)
            self.assertEqual(e.survivors(shuffled, self.b), e.survivors(CASE, self.b))

    def test_audit_catches_a_rule_that_does_no_work(self):
        padded = CASE + [e.Rule("chapter", "contains", "A")]
        report = e.audit(padded, self.b)
        self.assertFalse(report.sound)
        self.assertEqual(report.redundant, (5,))

    def test_audit_catches_a_rule_that_does_no_work_wherever_it_sits(self):
        padded = CASE[:1] + [e.Rule("chapter", "contains", "A")] + CASE[1:]
        self.assertEqual(e.audit(padded, self.b).redundant, (1,))

    def test_audit_catches_a_wasted_first_clue(self):
        report = e.audit([e.Rule("chapter", "contains", "A")] + CASE, self.b)
        self.assertEqual(report.redundant, (0,))
        self.assertFalse(report.sound)

    def test_the_last_name_on_the_board_can_be_the_answer(self):
        self.assertEqual(who(self.b, e.survivors([e.Rule("name", "begins", "R")], self.b)), ["Ruth"])
        report = e.audit([e.Rule("name", "begins", "R")], self.b)
        self.assertTrue(report.sound)
        self.assertEqual(self.b.names[report.killer], "Ruth")

    def test_audit_catches_more_than_one_answer(self):
        report = e.audit(CASE[:-1], self.b)
        self.assertFalse(report.sound)
        self.assertIsNone(report.killer)
        self.assertEqual(who(self.b, report.survivors), ["Michael", "Maxwell"])

    def test_audit_catches_no_answer(self):
        report = e.audit(CASE + [e.Rule("name", "is", "Maxwell", False)], self.b)
        self.assertEqual(report.survivors, ())
        self.assertFalse(report.sound)
        self.assertIsNone(report.killer)

    def test_an_audit_cannot_be_changed_once_made(self):
        report = e.audit(CASE[:-1], self.b)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            report.survivors = (1,)

    def test_a_saved_case_has_a_fixed_form(self):
        saved = json.loads(e.case_to_json(self.b, CASE[:2]))
        self.assertEqual(saved, {"shape": [1, 2, 2, 3], "names": NAMES,
                                 "rules": [["page", "begins", "L", False],
                                           ["next_to", "contains", "A", True]]})

    def test_a_case_written_by_hand_is_read(self):
        board, rules = e.case_from_json(
            '{"shape": [1, 1, 1, 2], "names": ["Ann", "Bob"], "rules": [["name", "begins", "B", true]]}')
        self.assertEqual((list(board.names), board.shape), (["Ann", "Bob"], (1, 1, 1, 2)))
        self.assertEqual(rules, [e.Rule("name", "begins", "B", True)])
        self.assertEqual(who(board, e.survivors(rules, board)), ["Bob"])

    def test_rules_may_arrive_one_at_a_time(self):
        # A generator can be walked only once. The answer must not depend on that.
        self.assertEqual(e.survivors(iter(CASE), self.b), e.survivors(CASE, self.b))
        self.assertEqual(e.audit(iter(CASE), self.b), e.audit(CASE, self.b))
        self.assertEqual(e.decoys(iter(CASE), self.b, 1), e.decoys(CASE, self.b, 1))
        padded = CASE + [e.Rule("chapter", "contains", "A")]
        self.assertEqual(e.audit(iter(padded), self.b).redundant, (5,))     # the wasted clue is still seen

    def test_decoys_come_back_in_board_order(self):
        open_case = [e.Rule("page", "begins", "L", False), e.Rule("name", "is", "Michael", False)]
        self.assertEqual(who(self.b, e.decoys(open_case, self.b, 1)), ["Michael", "Amber", "Carrie", "Edith", "Oscar"])

    def test_a_saved_rule_may_be_a_list_or_a_tuple(self):
        for item in (["name", "is", "Michael", False], ("name", "is", "Michael", False)):
            self.assertEqual(e.Rule.from_list(item), CASE[4])

    def test_a_saved_rule_has_four_parts(self):
        for item in (["name", "is", "Michael"], ["name", "is", "Michael", False, "extra"], None, "name"):
            with self.assertRaises(ValueError) as refused:
                e.Rule.from_list(item)
            self.assertEqual(str(refused.exception),
                             f"a saved rule is [scope, match, value, positive], got {item!r}")

    def test_a_broken_saved_case_is_refused(self):
        good = json.loads(e.case_to_json(self.b, CASE))
        saved = lambda **changes: json.dumps({**good, **changes})
        no_case = "^a saved case is a JSON object with shape, names and rules$"
        no_list = "^the shape, names and rules of a saved case must each be a list$"
        broken = {
            "this is not JSON": "^a saved case must be JSON: ",
            "[]": no_case, "null": no_case, "42": no_case,
            json.dumps({"shape": good["shape"], "names": good["names"]}): no_case,
            json.dumps({"shape": good["shape"], "rules": good["rules"]}): no_case,
            json.dumps({"names": good["names"], "rules": good["rules"]}): no_case,
            saved(rules=None): no_list, saved(shape=12): no_list, saved(names="Michael"): no_list,
            saved(shape=[-1, -2, 2, 3]): "^shape must be four positive whole numbers",
            saved(shape=[True, 2, 2, 3]): "^shape must be four positive whole numbers",
            "[" * 100000: "^a saved case must be JSON: ",          # nested too deeply to read
            saved(names=good["names"][:-1] + [None]): "^names must be letters only$",
            saved(rules=[["name", "is", "Michael"]]): "^a saved rule is ",
            saved(rules=[["page", "begins", "L", "false"]]): "^positive must be True or False, got 'false'$",
            saved(rules=[["page", "begins", 5, True]]): "^value must be letters, got 5$",
            saved(rules=[["street", "begins", "L", True]]): "^unknown scope 'street'$",
        }
        for text, message in broken.items():
            with self.assertRaisesRegex(ValueError, message, msg=text[:70]):
                e.case_from_json(text)

    def test_a_saved_case_in_bytes_that_are_not_text_is_refused_as_not_json(self):
        with self.assertRaisesRegex(ValueError, "^a saved case must be JSON: "):
            e.case_from_json(b'{"shape": "\xff"}')

    def test_a_saved_case_holds_each_key_once(self):
        text = e.case_to_json(self.b, CASE)
        more = lambda extra: text.rstrip()[:-1] + ", " + extra + "}"
        self.assertEqual(json.loads(more('"rules": []'))["rules"], [])      # JSON itself keeps the last and says nothing
        for key, extra in (("rules", '"rules": []'), ("names", '"names": []'), ("shape", '"shape": [1, 2, 2, 3]'),
                           ("killer", '"killer": "Maxwell", "killer": "Michael"'),
                           ("shape", '"rules": [], "shape": [1, 2, 2, 3]')):    # two at once: the one the file gives first
            with self.assertRaises(ValueError) as refused:
                e.case_from_json(more(extra))
            self.assertEqual(str(refused.exception), f"a saved case holds each key once, got {key!r} twice")

    def test_a_key_may_repeat_inside_what_another_key_holds(self):
        text = e.case_to_json(self.b, CASE)
        board, rules = e.case_from_json(text.rstrip()[:-1] + ', "note": {"shape": 1, "shape": 2}}')
        self.assertEqual((list(board.names), rules), (NAMES, CASE))

    def test_a_saved_case_may_carry_other_keys(self):
        good = json.loads(e.case_to_json(self.b, CASE))
        board, rules = e.case_from_json(json.dumps({**good, "killer": "Maxwell", "note": "for Tuesday"}))
        self.assertEqual((list(board.names), rules), (NAMES, CASE))

    def test_a_case_survives_a_round_trip_through_json(self):
        board, rules = e.case_from_json(e.case_to_json(self.b, CASE))
        self.assertEqual(rules, CASE)
        self.assertEqual(e.audit(rules, board), e.audit(CASE, self.b))


class Wording(unittest.TestCase):
    RULE = ("must be one word of at most 9 letters, A to Z with or without accents, "
            "starting with a capital and not all capitals")
    RIDDLE_OK = "the cat who chases Jerry"
    PAGE = "a character that cannot go on a page"
    # Unicode's "default ignorable" code points, as its file DerivedCoreProperties.txt 16.0.0 lists them
    IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
                 (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
                 (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
                 (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))

    def refusal(self, name, odd=None):
        """How a name that breaks the rule is refused; `odd` is the first character, as written in it,
        that is not a letter A to Z with or without accents."""
        return f"{name!r} {self.RULE}" + ("" if odd is None else f": {odd!r} (U+{ord(odd):04X}) is not a letter A to Z")

    def refusal_for_a_mark(self, name, code):
        """How a name whose first character is a mark that comes off whole is refused: by the mark's code."""
        return f"{name!r} {self.RULE}: it starts with an accent or other mark, U+{code}, before any letter"

    def test_sentences(self):
        say = wording.sentence
        self.assertEqual(say(CASE[0]), "There is no name beginning with L on the killer's page.")
        self.assertEqual(say(CASE[1]), "The killer is next to a name containing A.")
        self.assertEqual(say(CASE[2]), "The killer's name does not begin with A.")
        self.assertEqual(say(CASE[3]), "The killer is near a name beginning with H, E, L or P.")
        self.assertEqual(say(CASE[4], RIDDLE), "The police arrested the wrong person.")
        self.assertEqual(say(e.Rule("line", "is", "Carrie"), "Stephen King's prom queen"),
                         "Stephen King's prom queen is on the killer's line.")
        self.assertEqual(say(e.Rule("near", "is", "Michael", False), RIDDLE),
                         "The singer of Thriller is not near the killer.")
        self.assertEqual(say(e.Rule("next_to", "is", "Michael"), RIDDLE),
                         "The singer of Thriller is next to the killer.")
        self.assertEqual(say(e.Rule("chapter", "ends", "D")),
                         "There is a name ending in D in the killer's chapter.")

    def test_every_letter_clue_reads_as_its_rule_means(self):
        # All 36: six places, three matches, both ways. Two sentences swapped would
        # still be two different sentences, so each one is written out.
        expected = {
            ("name", "contains", True): "The killer's name contains E.",
            ("name", "contains", False): "The killer's name does not contain E.",
            ("name", "begins", True): "The killer's name begins with E.",
            ("name", "begins", False): "The killer's name does not begin with E.",
            ("name", "ends", True): "The killer's name ends in E.",
            ("name", "ends", False): "The killer's name does not end in E.",
            ("line", "contains", True): "There is a name containing E on the killer's line.",
            ("line", "contains", False): "There is no name containing E on the killer's line.",
            ("line", "begins", True): "There is a name beginning with E on the killer's line.",
            ("line", "begins", False): "There is no name beginning with E on the killer's line.",
            ("line", "ends", True): "There is a name ending in E on the killer's line.",
            ("line", "ends", False): "There is no name ending in E on the killer's line.",
            ("page", "contains", True): "There is a name containing E on the killer's page.",
            ("page", "contains", False): "There is no name containing E on the killer's page.",
            ("page", "begins", True): "There is a name beginning with E on the killer's page.",
            ("page", "begins", False): "There is no name beginning with E on the killer's page.",
            ("page", "ends", True): "There is a name ending in E on the killer's page.",
            ("page", "ends", False): "There is no name ending in E on the killer's page.",
            ("chapter", "contains", True): "There is a name containing E in the killer's chapter.",
            ("chapter", "contains", False): "There is no name containing E in the killer's chapter.",
            ("chapter", "begins", True): "There is a name beginning with E in the killer's chapter.",
            ("chapter", "begins", False): "There is no name beginning with E in the killer's chapter.",
            ("chapter", "ends", True): "There is a name ending in E in the killer's chapter.",
            ("chapter", "ends", False): "There is no name ending in E in the killer's chapter.",
            ("next_to", "contains", True): "The killer is next to a name containing E.",
            ("next_to", "contains", False): "The killer is not next to any name containing E.",
            ("next_to", "begins", True): "The killer is next to a name beginning with E.",
            ("next_to", "begins", False): "The killer is not next to any name beginning with E.",
            ("next_to", "ends", True): "The killer is next to a name ending in E.",
            ("next_to", "ends", False): "The killer is not next to any name ending in E.",
            ("near", "contains", True): "The killer is near a name containing E.",
            ("near", "contains", False): "The killer is not near any name containing E.",
            ("near", "begins", True): "The killer is near a name beginning with E.",
            ("near", "begins", False): "The killer is not near any name beginning with E.",
            ("near", "ends", True): "The killer is near a name ending in E.",
            ("near", "ends", False): "The killer is not near any name ending in E.",
        }
        self.assertEqual(len(expected), 36)
        for (scope, match, positive), text in expected.items():
            self.assertEqual(wording.sentence(e.Rule(scope, match, "E", positive)), text)

    def test_a_letter_is_printed_as_a_capital(self):
        self.assertEqual(wording.sentence(e.Rule("name", "contains", "a")), "The killer's name contains A.")
        self.assertEqual(wording.letters("help"), "H, E, L or P")

    def test_the_last_clue_is_the_note(self):
        self.assertEqual(wording.NOTE, "The police arrested the wrong person.")
        self.assertEqual(wording.sentence(CASE[4]), wording.NOTE)           # needs no riddle
        self.assertEqual(wording.sentence(CASE[4], RIDDLE), wording.NOTE)   # and never prints one
        self.assertEqual(wording.sentence(CASE[4], "Michael"), wording.NOTE)   # whatever it holds

    def test_the_arrest_names_the_arrested_person_by_riddle(self):
        self.assertEqual(wording.arrest(RIDDLE), "Police have arrested the singer of Thriller.")

    def test_an_arrest_without_a_riddle_is_refused(self):
        for riddle in (None, "", "   "):
            with self.assertRaisesRegex(ValueError, "^a named person is only ever printed as a riddle, and none was given$"):
                wording.arrest(riddle)

    def test_a_clue_never_names_the_killer_outright(self):
        with self.assertRaisesRegex(ValueError, "^a clue never names the killer outright$"):
            wording.sentence(e.Rule("name", "is", "Michael"), RIDDLE)

    def test_a_named_person_is_never_printed_without_a_riddle(self):
        for scope in ("line", "page", "chapter", "next_to", "near"):
            for riddle in (None, "", "   "):
                with self.assertRaisesRegex(ValueError, "^a named person is only ever printed as a riddle, and none was given$"):
                    wording.sentence(e.Rule(scope, "is", "Michael"), riddle)

    def test_a_riddle_that_holds_the_name_is_refused(self):
        for scope in ("line", "page", "chapter", "next_to", "near"):
            for riddle in ("Michael", "michael, the singer of Thriller", "the singer Michael's sister adores"):
                for positive in (True, False):
                    with self.assertRaises(ValueError) as refused:
                        wording.sentence(e.Rule(scope, "is", "Michael", positive), riddle)
                    self.assertEqual(str(refused.exception), f"the riddle {riddle!r} gives the name away")

    def test_a_name_with_an_accent_is_guarded_like_any_other(self):
        zoe = "Zo\u00eb"                               # one letter outside a to z
        riddle = f"{zoe} Kravitz's first name"
        self.assertEqual(wording.check_riddles({zoe: [riddle]}), [f"{zoe}: {riddle!r} gives the name away"])
        with self.assertRaisesRegex(ValueError, "gives the name away$"):
            wording.sentence(e.Rule("near", "is", zoe, False), riddle)
        self.assertEqual(wording.check_riddles({zoe: ["the daughter of Lenny Kravitz"]}), [])

    def test_the_name_is_found_in_its_riddle_in_plain_letters(self):
        # an accent on either side, written as a mark of its own, or under the letter, does not hide the name
        cases = [("Zo\u00eb", "the actress Zoe Kravitz"), ("Zoe", "the actress Zo\u00eb Kravitz"),
                 ("Zo\u00eb", "the actress Zoe\u0308 Kravitz"), ("Zoe\u0308", "the actress Zo\u00eb Kravitz"),
                 ("Francois", "the singer Fran\u00e7ois Hardy")]
        for name, riddle in cases:
            self.assertEqual(wording.check_riddles({name: [riddle]}), [f"{name}: {riddle!r} gives the name away"], riddle)
        for name, riddle in cases[:3] + cases[4:]:      # the engine's own Rule takes no name with a mark of its own
            with self.assertRaisesRegex(ValueError, "gives the name away$"):
                wording.sentence(e.Rule("near", "is", name, False), riddle)

    def test_a_riddle_that_cannot_go_on_a_page_is_refused_wherever_it_is_printed(self):
        # inside the riddle, or at either end of it, where a check of the trimmed riddle would miss it
        for riddle, code in (("the cat called To\u200bm", 0x200B), ("the singer\u034f of Thriller", 0x034F),
                             ("the singer of\nThriller", 0x000A), ("the singer of Thriller\n", 0x000A),
                             ("\tthe singer of Thriller", 0x0009), ("the singer of Thriller\u2028", 0x2028)):
            message = f"the riddle {riddle!r} holds U+{code:04X}, {self.PAGE}"
            with self.assertRaises(ValueError) as refused:
                wording.arrest(riddle)
            self.assertEqual(str(refused.exception), message)
            for positive in (True, False):
                with self.assertRaises(ValueError) as refused:
                    wording.sentence(e.Rule("near", "is", "Tom", positive), riddle)
                self.assertEqual(str(refused.exception), message)

    def test_a_riddle_may_hold_somebody_elses_name(self):
        self.assertEqual(wording.sentence(e.Rule("line", "is", "Homer"), "Bart Simpson's father"),
                         "Bart Simpson's father is on the killer's line.")

    def test_a_riddle_that_is_not_text_is_refused(self):
        table = {"Michael": ["the singer of Thriller"]}
        with self.assertRaisesRegex(ValueError, r"^a riddle is one piece of text, got \['the singer of Thriller'\]$"):
            wording.sentence(e.Rule("near", "is", "Michael"), table["Michael"])   # the whole list, by mistake
        with self.assertRaisesRegex(ValueError, "^a riddle is one piece of text, got b'the singer of Thriller'$"):
            wording.arrest(b"the singer of Thriller")
        for riddle in (5, 0, [], b""):
            with self.assertRaises(ValueError) as refused:
                wording.arrest(riddle)
            self.assertEqual(str(refused.exception), f"a riddle is one piece of text, got {riddle!r}")

    def test_a_riddle_always_opens_its_clue(self):
        board = e.Board(NAMES, SHAPE)
        for rule in e.rule_space(board, ["A"], ["Michael"]):
            if rule.match == "is" and rule.scope != "name":
                text = wording.sentence(rule, RIDDLE)
                self.assertTrue(text.startswith("The singer of Thriller is "), text)

    def test_the_printed_rules_say_what_solvers_had_to_guess(self):
        # Blind test solves (2026-11-20): the page never said these two things, and a
        # solver who guesses the other way gets a different answer in most cases.
        rules = wording.RULES_TEXT
        self.assertIn("its capital first letter included", rules)   # "contains" counts the initial
        self.assertIn("never the killer's own", rules)              # neighbours leave the killer out
        self.assertIn("count the killer's own name too", rules)     # containers still count it
        self.assertIn("same line, never above or below", rules)     # next to is never a name above or below (#52)

    def test_the_printed_rules_in_full(self):
        self.assertEqual(wording.RULES_TEXT,
                         "Every clue is true of the killer. A list of letters means any one of them. "
                         "A name contains a letter wherever it appears, its capital first letter included. "
                         "Clues about a line, page or chapter count the killer's own name too. "
                         "Next to: immediately left or right on the same line, never above or below. Near: "
                         "touching in any direction, diagonals included, on the same page. "
                         "Next to and near clues are about other names, never the killer's own.")

    def test_every_rule_in_the_space_has_a_sentence(self):
        board = e.Board(NAMES, SHAPE)
        seen = set()
        for rule in e.rule_space(board, ["A", "HELP"], ["Michael"]):
            text = wording.sentence(rule, RIDDLE)
            self.assertTrue(text.endswith(".") and text[0].isupper())
            self.assertNotIn(text, seen)          # no two rules read the same, while only one
            #                                       person is named: every "name is X, negative"
            #                                       rule prints as the note
            seen.add(text)

    def test_the_riddle_table_is_clean(self):
        path = Path(wording.__file__).with_name("riddles.json")
        entries = {name: lines for name, lines in json.loads(path.read_text(encoding="utf-8")).items()
                   if not name.startswith("_")}
        self.assertEqual(wording.check_riddles(entries), [])
        self.assertIn("the singer of Thriller", [riddle.text for riddle in wording.load_riddles()["Michael"]])

    def test_the_riddle_table_quotes_sentences_the_code_prints(self):
        path = Path(wording.__file__).with_name("riddles.json")
        notes = " ".join(json.loads(path.read_text(encoding="utf-8"))["_rules"])
        self.assertIn(wording.arrest("___").rstrip("."), notes)
        self.assertIn(wording.sentence(e.Rule("next_to", "is", "Michael"), "___").rstrip("."), notes)
        self.assertNotIn("The killer is", notes)

    def test_the_checker_catches_bad_entries(self):
        bad = {"Michael": ["the singer of Thriller"], "Janet": ["the singer of thriller"],
               "Mary Ann": ["x"], "Bob": ["Bob the Builder"], "Sue": []}
        problems = " ".join(wording.check_riddles(bad))
        for expected in ("under both", "Mary Ann", "gives the name away", "at least one"):
            self.assertIn(expected, problems)

    def test_a_name_may_have_nine_letters_and_no_more(self):
        self.assertEqual(wording.check_riddles({"Elizabeth": ["the longest-reigning British queen"]}), [])
        self.assertEqual(wording.check_riddles({"Maximilian": ["the emperor of Mexico shot in 1867"]}),
                         [f"'Maximilian' {self.RULE}"])

    def test_a_name_in_the_table_starts_with_a_capital(self):
        self.assertEqual(wording.check_riddles({"tom": ["the cat who chases Jerry"]}),
                         [f"'tom' {self.RULE}"])

    def test_a_name_that_starts_with_an_accent_is_refused(self):
        # "starting with a capital" is read as written, so an accent before the first letter breaks it;
        # the accent draws on the quote before the name, so the refusal says what it is, by its code. U+0F73
        # has no class of its own but comes off whole; U+0341 is given by its own code, not by U+0301's
        for name, code in (("\u0301Tom", "0301"), ("\u0308Zo\u00eb", "0308"), ("\u0f73Tom", "0F73"),
                           ("\u0341Tom", "0341")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal_for_a_mark(name, code)],
                             ascii(name))
        # the accent comes first, so it is named before a later letter that has no plain form
        name = "\u0301S\u00f8ren"
        self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal_for_a_mark(name, "0301")])
        # only a mark that comes off whole gets that ending: a hidden character, an enclosing circle, a mark newer
        # than Unicode 3.2, and a space before an accent are named first as any other character is
        for name, odd in (("\u200bTom", "\u200b"), ("\u20ddTom", "\u20dd"), ("\u1dc4Tom", "\u1dc4"),
                          (" \u0301Tom", " ")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], ascii(name))

    def test_only_a_mark_that_comes_off_whole_gets_the_ending(self):
        # the owner chose that only a name starting with one of the 330 marks that come off whole gets the ending:
        # those Unicode 3.2 gives a combining class, and three Tibetan vowel signs made of such marks alone. Every
        # code point is tried first, before Tom and before an accent and Tom, so that no other character gets it and
        # nothing written first is looked past. The sweep gives each name no riddle, which keeps it to seconds
        comes_off = {point for point in range(0x110000) if unicodedata.ucd_3_2_0.combining(chr(point))}
        comes_off |= {0x0F73, 0x0F75, 0x0F81}
        self.assertEqual(len(comes_off), 330)
        hidden = "the c\u200bat"
        for point in sorted(comes_off):
            # after each mark the test tries an example of each reason the name rule gives, a tab and a hidden
            # character; riddles that are missing or not a list; and a table where a refused twin comes first and
            # the riddles hold each problem the check reports for a riddle. Whichever of these is also wrong, the
            # mark that comes first is named
            for rest in ("Tom", "\u0301Tom", "TOM", "tom", "Abcdefghij", " Tom", "T0m", "S\u00f8ren", "",
                         "Tom\t", "To\u200bm"):
                name = chr(point) + rest
                self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}),
                                 [self.refusal_for_a_mark(name, f"{point:04X}")], ascii(name))
            name = chr(point) + "Tom"
            for lines in ([], "the cat", None):
                self.assertEqual(wording.check_riddles({name: lines}),
                                 [self.refusal_for_a_mark(name, f"{point:04X}"),
                                  f"{name} needs a list with at least one riddle"], ascii(name))
            table = {"tom": [self.RIDDLE_OK],
                     name: [self.RIDDLE_OK, "", 5, "the dog.", "the dog.", "Tom ran", hidden]}
            self.assertEqual(wording.check_riddles(table),
                             [self.refusal("tom"), self.refusal_for_a_mark(name, f"{point:04X}"),
                              f"{name!r} and 'tom' are one name in plain letters",
                              f"{self.RIDDLE_OK!r} is under both tom and {name}",
                              f"{name}: '' is not a riddle", f"{name}: 5 is not a riddle",
                              f"{name}: 'the dog.' should have no outer spaces or full stop",
                              f"{name}: 'the dog.' is listed twice",
                              f"{name}: 'the dog.' should have no outer spaces or full stop",
                              f"{name}: 'Tom ran' gives the name away",
                              f"{name}: {hidden!r} holds U+200B, a character that cannot go on a page"], ascii(name))

        def get_the_ending(rest):
            return {point for point in range(0x110000)
                    if any("before any letter" in problem for problem in wording.check_riddles({chr(point) + rest: []}))}
        self.assertEqual(get_the_ending("Tom"), comes_off)
        self.assertEqual(get_the_ending("\u0301Tom"), comes_off)

    def test_a_name_in_all_capitals_is_refused(self):
        for name in ("JOHN", "A", "MCCOY"):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [f"{name!r} {self.RULE}"], name)

    def test_a_name_with_a_capital_inside_passes(self):
        for name in ("McCoy", "MacLeod", "LeBlanc", "DeShawn"):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [], name)

    def test_a_name_is_counted_in_its_plain_letters(self):
        # the accent written as its own mark makes ten characters, and still nine letters;
        # a mark comes off whether it is drawn over a letter, under it (a cedilla, a comma),
        # through it (a stroke) or at its upper right (the horn, as in Vietnamese)
        for name in ("Zo\u00eb", "Ren\u00e9e", "\u00c9lisabeth", "E\u0301lisabeth",
                     "Fran\u00e7ois", "\u015etefan", "\u0218tefan", "D\u01b0\u01a1ng", "Ma\u0335x"):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [], name)
        ten = "\u00c9lisabeths"
        self.assertEqual(wording.check_riddles({ten: [self.RIDDLE_OK]}), [f"{ten!r} {self.RULE}"])

    def test_a_name_with_letters_that_have_no_plain_form_is_refused(self):
        for name, odd in (("\u03a3\u03bf\u03c6\u03af\u03b1", "\u03a3"), ("S\u00f8ren", "\u00f8"), ("Stra\u00dfe", "\u00df")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], name)

    def test_the_refusal_of_a_name_names_the_character_as_written(self):
        # Unicode splits each of the first three in two, and the refusal names what was written, not a part
        # of it; the last is written in two, and the refusal names the letter, not the two joined
        for name, odd in (("\u0386nna", "\u0386"), ("\u0419van", "\u0419"), ("\uac00ra", "\uac00"),
                          ("\u0391\u0301nna", "\u0391")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], ascii(name))
        # an accent written apart from its letter is not named when the name breaks the rule another way
        ten = "E\u0301lisabeths"
        self.assertEqual(wording.check_riddles({ten: [self.RIDDLE_OK]}), [self.refusal(ten)])

    def test_two_names_that_are_one_in_plain_letters_are_refused(self):
        self.assertEqual(wording.check_riddles({"Zoe": ["the first riddle"], "Zo\u00eb": ["the second riddle"]}),
                         ["'Zo\u00eb' and 'Zoe' are one name in plain letters"])
        self.assertEqual(wording.check_riddles({"McCoy": ["the first riddle"], "Mccoy": ["the second riddle"]}),
                         ["'Mccoy' and 'McCoy' are one name in plain letters"])
        self.assertEqual(wording.check_riddles({"Zoe": ["the first riddle"], "Zak": ["the second riddle"]}), [])

    def test_the_refusal_names_the_first_character_that_is_not_a_letter_a_to_z(self):
        self.assertEqual(wording.check_riddles({"S\u00f8ren": [self.RIDDLE_OK]}),
                         [f"'S\u00f8ren' {self.RULE}: '\u00f8' (U+00F8) is not a letter A to Z"])
        self.assertEqual(wording.check_riddles({"Mary-Kate": [self.RIDDLE_OK]}),
                         [f"'Mary-Kate' {self.RULE}: '-' (U+002D) is not a letter A to Z"])
        self.assertEqual(wording.check_riddles({"To\u200bm": [self.RIDDLE_OK]}),
                         [f"'To\\u200bm' {self.RULE}: '\\u200b' (U+200B) is not a letter A to Z"])

    def test_a_name_with_a_digit_a_sign_or_a_space_is_refused(self):
        for name, odd in (("Jo3", "3"), ("Jo_e", "_"), ("Mary-Kate", "-"), ("Jo Ann", " "), ("O'Neil", "'"),
                          ("Tom ", " "), (" Tom", " "), ("Tom\n", "\n"), ("Tom\t", "\t")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], name)

    def test_a_name_with_a_hidden_character_is_refused(self):
        for name, odd in (("To\u200bm", "\u200b"), ("Tom\u202e", "\u202e"), ("To\u034fm", "\u034f"),
                          ("Tom\ufe0f", "\ufe0f")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], repr(name))

    def test_a_name_in_other_forms_of_letters_is_refused(self):
        # full width, a trade mark sign, a numero sign, circled letters, a Roman numeral, a ligature
        for name, odd in (("\uff2a\uff4f\uff48\uff4e", "\uff2a"), ("Jo\u2122", "\u2122"),
                          ("\u2116ah", "\u2116"), ("\u24c9\u24de\u24dc", "\u24c9"),
                          ("\u216cily", "\u216c"), ("So\ufb01e", "\ufb01")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], name)

    def test_accents_come_off_by_tables_every_python_holds_alike(self):
        # U+1DC4 is a mark Unicode added after 3.2, whose tables every Python holds: it stays on, everywhere
        name = "To\u1dc4m"
        self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, "\u1dc4")])

    def test_a_name_with_an_enclosing_or_spacing_mark_is_refused(self):
        # an enclosing circle, and a vowel sign that takes up room beside its letter (as in Hindi):
        # neither has a combining class, so neither comes off
        for name, odd in (("To\u20ddm", "\u20dd"), ("To\u093em", "\u093e")):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal(name, odd)], ascii(name))

    def test_a_name_of_nothing_or_of_marks_alone_is_refused(self):
        self.assertEqual(wording.check_riddles({"": [self.RIDDLE_OK]}), [self.refusal("")])
        for name in ("\u0301", "\u0301\u0308"):
            self.assertEqual(wording.check_riddles({name: [self.RIDDLE_OK]}), [self.refusal_for_a_mark(name, "0301")],
                             ascii(name))

    def test_a_name_that_breaks_the_rule_is_still_checked_against_the_others(self):
        self.assertEqual(wording.check_riddles({"Zoe": ["the first riddle"], "ZO\u00cb": ["the second riddle"]}),
                         [self.refusal("ZO\u00cb"), "'ZO\u00cb' and 'Zoe' are one name in plain letters"])

    def test_a_name_without_a_list_of_riddles_still_counts_as_a_name(self):
        self.assertEqual(wording.check_riddles({"Zoe": "the first riddle", "Zo\u00eb": ["the second riddle"]}),
                         ["Zoe needs a list with at least one riddle",
                          "'Zo\u00eb' and 'Zoe' are one name in plain letters"])

    def test_the_riddle_table_states_the_name_rule_the_checker_holds(self):
        path = Path(wording.__file__).with_name("riddles.json")
        notes = " ".join(json.loads(path.read_text(encoding="utf-8"))["_rules"])
        rule = wording.check_riddles({"tom": ["x"]})[0].split(" must be ", 1)[1]
        self.assertIn(rule, notes)

    def test_a_name_needs_a_list_even_for_one_riddle(self):
        self.assertEqual(wording.check_riddles({"Tom": "the cat who chases Jerry"}),
                         ["Tom needs a list with at least one riddle"])

    def test_a_riddle_gives_the_name_away_in_any_case(self):
        self.assertEqual(wording.check_riddles({"Tom": ["the cat his owner calls TOM"]}),
                         ["Tom: 'the cat his owner calls TOM' gives the name away"])

    def test_the_checker_keeps_going_after_a_name_with_no_riddles(self):
        self.assertEqual(wording.check_riddles({"Sue": [], "Bob": ["Bob the Builder"]}),
                         ["Sue needs a list with at least one riddle",
                          "Bob: 'Bob the Builder' gives the name away"])

    def test_a_riddle_under_two_names_is_reported_with_both(self):
        table = {"Michael": ["the singer of Thriller"], "Janet": ["the  singer of thriller"]}
        self.assertEqual(wording.check_riddles(table),
                         ["'the  singer of thriller' is under both Michael and Janet"])

    def test_a_riddle_gives_the_name_away_even_as_a_possessive(self):
        self.assertEqual(wording.check_riddles({"Bob": ["the man in Bob's your uncle"]}),
                         ["Bob: \"the man in Bob's your uncle\" gives the name away"])

    def test_a_riddle_gives_the_name_away_whatever_touches_it(self):
        for line in ("Tom, the cat who chases Jerry", "the cat called Tom!", "the cat in Tom\u2019s house",
                     "the cat (Tom) who chases Jerry", "the cat in Tom-and-Jerry", 'the cat in "Tom and Jerry"',
                     "the cat in Tom_and_Jerry", "the cat called Tom2"):
            self.assertEqual(wording.check_riddles({"Tom": [line]}),
                             [f"Tom: {line!r} gives the name away"], line)

    def test_a_name_inside_a_longer_word_gives_nothing_away(self):
        self.assertEqual(wording.check_riddles({"Ken": ["the colonel of Kentucky Fried Chicken"]}), [])
        self.assertEqual(wording.check_riddles({"Tom": ["the town of Toms River", "the tomcat on the fence"]}), [])
        # a letter with no plain form is still a letter of its word
        self.assertEqual(wording.check_riddles({"Micha": ["the town of Micha\u0142owo"]}), [])

    def test_an_empty_riddle_is_reported(self):
        self.assertEqual(wording.check_riddles({"Tom": [""]}), ["Tom: '' is not a riddle"])
        self.assertEqual(wording.check_riddles({"Tom": ["  "]}), ["Tom: '  ' is not a riddle"])

    def test_a_riddle_that_is_not_text_is_reported_and_the_check_goes_on(self):
        self.assertEqual(wording.check_riddles({"Tom": [5, "Tom the cat"], "Sue": [None]}),
                         ["Tom: 5 is not a riddle", "Tom: 'Tom the cat' gives the name away",
                          "Sue: None is not a riddle"])

    def test_the_same_riddle_twice_under_one_name_is_reported(self):
        table = {"Tom": ["the cat who chases Jerry", "The cat who  chases Jerry"]}
        self.assertEqual(wording.check_riddles(table), ["Tom: 'The cat who  chases Jerry' is listed twice"])

    def test_the_checker_catches_a_stray_space_and_a_full_stop(self):
        for line in (" the orphan with red hair", "the orphan with red hair ", "the orphan with red hair."):
            problems = wording.check_riddles({"Ann": [line]})
            self.assertEqual(len(problems), 1, line)
            self.assertIn("outer spaces or full stop", problems[0])

    def test_a_riddle_with_a_character_that_cannot_go_on_a_page_is_refused(self):
        # a control (six of them), a format (three), a surrogate, a private use, a line and a paragraph separator
        for code in (0x09, 0x0A, 0x0D, 0x00, 0x7F, 0x85, 0x200B, 0x00AD, 0x202E, 0xD800, 0xE000, 0x2028, 0x2029):
            line = "the cat who" + chr(code) + "chases Jerry"
            self.assertEqual(wording.check_riddles({"Tom": [line]}),
                             [f"Tom: {line!r} holds U+{code:04X}, {self.PAGE}"], hex(code))

    def test_only_the_first_such_character_is_named(self):
        line = "the cat\nwho\tchases Jerry"                # the first, U+000A, and not the lowest, U+0009
        self.assertEqual(wording.check_riddles({"Tom": [line]}), [f"Tom: {line!r} holds U+000A, {self.PAGE}"])
        line = "the cat\u034fwho\nnaps"                    # the first, U+034F, though U+000A is of the six kinds
        self.assertEqual(wording.check_riddles({"Tom": [line]}), [f"Tom: {line!r} holds U+034F, {self.PAGE}"])

    def test_every_character_unicode_draws_as_nothing_is_refused_in_a_riddle(self):
        for low, high in self.IGNORABLE:
            for code in range(low, high + 1):
                line = "the cat who" + chr(code) + "chases Jerry"
                self.assertEqual(wording.check_riddles({"Tom": [line]}),
                                 [f"Tom: {line!r} holds U+{code:04X}, {self.PAGE}"], hex(code))

    def test_the_characters_beside_those_may_go_on_a_page(self):
        # one before and one after each range of IGNORABLE, unless another rule refuses that one
        for code in (0x00AC, 0x00AE, 0x034E, 0x0350, 0x061B, 0x061D, 0x115E, 0x1161, 0x17B3, 0x17B6, 0x180A, 0x1810,
                     0x200A, 0x2010, 0x202F, 0x205F, 0x2070, 0x3163, 0x3165, 0xFDFF, 0xFE10, 0xFEFE, 0xFF00,
                     0xFF9F, 0xFFA1, 0xFFEF, 0x1BC9F, 0x1BCA4, 0x1D172, 0x1D17B, 0xDFFFF, 0xE1000):
            line = "the cat who" + chr(code) + "chases Jerry"
            self.assertEqual(wording.check_riddles({"Tom": [line]}), [], hex(code))

    def test_a_hidden_character_is_found_in_any_of_a_names_riddles(self):
        lines = ["the cat who chases Jerry", "the cat who\u200bnaps", "the grey cat"]
        self.assertEqual(wording.check_riddles({"Tom": lines}), [f"Tom: {lines[1]!r} holds U+200B, {self.PAGE}"])

    def test_every_problem_with_a_riddle_is_reported(self):
        line = " the cat called Tom\u200b"
        self.assertEqual(wording.check_riddles({"Tom": [line]}),
                         [f"Tom: {line!r} should have no outer spaces or full stop",
                          f"Tom: {line!r} holds U+200B, {self.PAGE}", f"Tom: {line!r} gives the name away"])

    def test_a_hidden_character_at_either_end_of_a_riddle_is_named_too(self):
        for line, code in (("the cat who chases Jerry\n", 0x000A), ("\tthe cat who chases Jerry", 0x0009)):
            self.assertEqual(wording.check_riddles({"Tom": [line]}),
                             [f"Tom: {line!r} should have no outer spaces or full stop",
                              f"Tom: {line!r} holds U+{code:04X}, {self.PAGE}"], line)

    def test_a_riddle_may_hold_accents_written_either_way(self):
        self.assertEqual(wording.check_riddles({"Tom": ["the cat in the caf\u00e9", "the cat by the cafe\u0301"]}), [])

    def test_a_riddle_may_hold_a_character_unicode_has_not_assigned(self):
        self.assertEqual(unicodedata.category("\u0378"), "Cn")     # unassigned, and not one Unicode draws as nothing
        self.assertEqual(wording.check_riddles({"Tom": ["the cat who\u0378chases Jerry"]}), [])

    def test_a_zero_width_space_cannot_hide_the_name(self):
        line = "the cat called To\u200bm"                # reads as Tom; the give-away check sees To and m
        self.assertEqual(wording.check_riddles({"Tom": [line]}), [f"Tom: {line!r} holds U+200B, {self.PAGE}"])

    def test_a_riddle_of_nothing_but_a_zero_width_space_is_refused(self):
        self.assertEqual(wording.check_riddles({"Tom": ["\u200b"]}), [f"Tom: '\\u200b' holds U+200B, {self.PAGE}"])

    def test_markup_ampersands_and_spaces_are_left_to_the_page(self):
        lines = ["the duo Simon & Garfunkel", "the singer in <b>bold</b>", "the singer of Rock &amp; Roll",
                 "the cat who\u00a0chases Jerry"]
        self.assertEqual(wording.check_riddles({"Sue": lines}), [])

    def test_a_riddle_file_of_ones_own_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text('{"_note": "skipped", "Tom": ["the cat who chases Jerry"]}', encoding="utf-8")
            self.assertEqual(wording.load_riddles(path), {"Tom": [wording.Riddle("the cat who chases Jerry")]})

    def test_a_riddle_file_may_hold_letters_outside_ascii(self):
        table = {"Zo\u00eb": ["the heroine of a French novel"], "Ren\u00e9e": ["the star of Bridget Jones\u2019s Diary"]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_bytes(json.dumps(table, ensure_ascii=False).encode("utf-8"))
            self.assertEqual(wording.load_riddles(path),
                             {name: [wording.Riddle(line) for line in lines] for name, lines in table.items()})

    def test_a_riddle_file_with_a_line_break_in_a_riddle_is_refused(self):
        line = "the cat who\nchases Jerry"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text('{"Tom": ["the cat who\\nchases Jerry"]}', encoding="utf-8")
            with self.assertRaises(ValueError) as refused:
                wording.load_riddles(path)
            self.assertEqual(str(refused.exception), f"mine.json: Tom: {line!r} holds U+000A, {self.PAGE}")

    def test_a_name_listed_twice_in_a_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text('{"Peter": ["the boy who never grew up"], "Wendy": ["the girl who flew to Neverland"], '
                            '"Peter": ["the first pope"]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"^mine\.json: Peter is listed twice$"):
                wording.load_riddles(path)

    def test_a_name_listed_twice_is_reported_once_whatever_else_is_true(self):
        files = {
            # the same riddles both times: nothing would be lost, and it is still a slip
            '{"Jack": ["the lad with the beanstalk"], "Jack": ["the lad with the beanstalk"]}':
                "mine.json: Jack is listed twice",
            # three times is one report, not two
            '{"Jack": ["the lad with the beanstalk"], "Jack": ["the giant killer"], "Jack": ["the nimble one"]}':
                "mine.json: Jack is listed twice",
            # two names listed twice are both reported, in the order the file first gives them
            '{"Jill": ["the girl on the hill"], "Jack": ["the lad with the beanstalk"], '
            '"Jack": ["the giant killer"], "Jill": ["the one who came tumbling after"]}':
                "mine.json: Jill is listed twice; Jack is listed twice",
            # and another fault in the file does not hide it
            '{"Jack": ["the lad with the beanstalk"], "Jack": ["the giant killer"], "jill": ["the girl on the hill"]}':
                f"mine.json: Jack is listed twice; 'jill' {self.RULE}",
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            for content, message in files.items():
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError) as refused:
                    wording.load_riddles(path)
                self.assertEqual(str(refused.exception), message)

    def test_notes_may_repeat_and_what_they_hold_is_not_read(self):
        table = {"Carrie": [wording.Riddle("the prom queen in the film of 1976")],
                 "Nancy": [wording.Riddle("the teenage detective Miss Drew")]}
        files = ('{"_": "horror", "Carrie": ["the prom queen in the film of 1976"], '
                 '"_": "detectives", "Nancy": ["the teenage detective Miss Drew"]}',
                 '{"_about": {"by": "me", "by": "you", "Nancy": 1, "Nancy": 2}, '
                 '"Carrie": ["the prom queen in the film of 1976"], "Nancy": ["the teenage detective Miss Drew"]}')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            for content in files:
                path.write_text(content, encoding="utf-8")
                self.assertEqual(wording.load_riddles(path), table, content)

    def test_every_refusal_of_a_file_starts_with_its_name(self):
        broken = {"not JSON": b"this is not JSON",
                  "not UTF-8": b'{"Zo\xeb": ["the heroine of a French novel"]}',
                  "a byte-order mark": b'\xef\xbb\xbf{"Tom": ["the cat who chases Jerry"]}',
                  "a list at the top": b'[["Tom", ["the cat who chases Jerry"]]]',
                  "nested too deeply to read": b"[" * 100000,
                  "a riddle that is a number": b'{"Tom": [5]}'}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            for what, content in broken.items():
                path.write_bytes(content)
                with self.assertRaisesRegex(ValueError, r"^mine\.json: ", msg=what):
                    wording.load_riddles(path)

    def test_a_file_that_is_not_a_table_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            for content in ('[["Tom", ["the cat who chases Jerry"]]]', "null", '"the cat who chases Jerry"', "42"):
                path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(
                        ValueError, r"^mine\.json: a riddle table is a JSON object of names, each with a list of riddles$"):
                    wording.load_riddles(path)

    def test_an_empty_path_is_not_the_shipped_table(self):
        with self.assertRaises(OSError):
            wording.load_riddles("")

    def test_the_riddle_table_is_read_as_utf8_whatever_the_machine_prefers(self):
        # -X warn_default_encoding makes Python complain when a file is opened without
        # naming its encoding, and -W error turns the complaint into a failure.
        check = subprocess.run(
            [sys.executable, "-X", "warn_default_encoding", "-W", "error::EncodingWarning",
             "-c", "from wrong_person import wording; print(len(wording.load_riddles()))"],
            env={**os.environ, "PYTHONPATH": SRC}, capture_output=True, text=True, timeout=60)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout.strip(), str(len(wording.load_riddles())))

    def test_a_broken_riddle_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text('{"Tom": ["the cat who chases Jerry."], "Sue": []}', encoding="utf-8")
            with self.assertRaises(ValueError) as broken:
                wording.load_riddles(path)
            self.assertEqual(str(broken.exception),
                             "mine.json: Tom: 'the cat who chases Jerry.' should have no outer spaces "
                             "or full stop; Sue needs a list with at least one riddle")
            path.write_text("this is not JSON", encoding="utf-8")
            with self.assertRaises(ValueError):
                wording.load_riddles(path)
            with self.assertRaises(FileNotFoundError):
                wording.load_riddles(Path(folder, "missing.json"))


class RiddleRecords(unittest.TestCase):
    """A riddle as an object with its places, victim mark, level, names kept off and a note on who it means (#15)."""

    def test_each_group_holds_known_places_only_and_each_once(self):
        for group, places in wording.GROUPS.items():
            self.assertLessEqual(set(places), wording.PLACES, group)
            self.assertFalse(set(places) & wording.GROUPS.keys(), group)
            self.assertEqual(len(set(places)), len(places), group)
        self.assertFalse(wording.PLACES & wording.GROUPS.keys())

    def test_the_union_and_great_britain_are_the_nations_they_should_be(self):
        self.assertEqual(wording.PLACES, {"US", "GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR"})
        self.assertEqual(wording.GROUPS, {"GB": ("GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR"),
                                          "GB-GBN": ("GB-ENG", "GB-SCT", "GB-WLS")})
        self.assertEqual(wording.LEVELS, ("easy", "medium", "hard"))
        self.assertEqual(wording.FIELDS, ("riddle", "places", "victim", "arrested", "level", "keep_off", "who"))

    def test_a_record_has_the_designs_defaults(self):
        self.assertEqual(wording.Riddle("x"), wording.Riddle("x", None, True, True, "easy", (), None))
        self.assertEqual([field.name for field in dataclasses.fields(wording.Riddle)],
                         ["text", "places", "victim", "arrested", "level", "keep_off", "who"])

    def test_a_record_cannot_be_changed(self):
        riddle = wording.Riddle("the cat who chases Jerry")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            riddle.text = "the dog"
        self.assertEqual(riddle.text, "the cat who chases Jerry")

    # ---- the object form, as check_riddles reads it from the file
    CAT = "the cat who chases Jerry"
    DOH = "the man who says D'oh"

    def check_one(self, name, entry):
        return wording.check_riddles({name: [entry]})

    def test_an_object_with_every_field_is_clean(self):
        whole = {"riddle": self.DOH, "places": ["US", "GB"], "victim": False, "level": "medium",
                 "keep_off": ["Marge"], "who": "the father in the cartoon"}
        self.assertEqual(wording.check_riddles({"Homer": ["Bart Simpson's father", whole]}), [])
        self.assertEqual(self.check_one("Homer", {"riddle": self.DOH, "places": ["GB", "GB-SCT"]}), [])
        self.assertEqual(self.check_one("Homer", {"riddle": self.DOH}), [])
        for code in sorted(wording.PLACES | wording.GROUPS.keys()):
            self.assertEqual(self.check_one("Homer", {"riddle": self.DOH, "places": [code]}), [], code)

    def test_an_object_without_a_riddle_or_with_a_stray_field_is_refused(self):
        self.assertEqual(self.check_one("Tom", {}), ["Tom: {} has no riddle"])
        self.assertEqual(self.check_one("Tom", {"places": ["US"]}), ["Tom: {'places': ['US']} has no riddle"])
        self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "Victim": False}),
                         [f"Tom: {self.CAT!r} has 'Victim', which is not a field of a riddle"])
        self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "kind": "x", "victim": False, "who ": "x"}),
                         [f"Tom: {self.CAT!r} has 'kind', which is not a field of a riddle",
                          f"Tom: {self.CAT!r} has 'who ', which is not a field of a riddle"])
        for value in (5, None, "", "  ", ["the cat"]):
            self.assertEqual(self.check_one("Tom", {"riddle": value}), [f"Tom: {value!r} is not a riddle"], repr(value))
        # with no riddle to quote, a problem with another field quotes the whole entry; nor is a missing riddle
        # counted as a riddle, so two objects without one are not the same riddle twice
        self.assertEqual(wording.check_riddles({"Tom": [{"level": "x"}, {}]}),
                         ["Tom: {'level': 'x'} has no riddle", "Tom: {'level': 'x'}: level must be easy, medium or hard, got 'x'",
                          "Tom: {} has no riddle"])
        entry = {"riddle": 5, "level": "x", "Places": []}
        self.assertEqual(self.check_one("Tom", entry),
                         ["Tom: 5 is not a riddle", f"Tom: {entry!r} has 'Places', which is not a field of a riddle",
                          f"Tom: {entry!r}: level must be easy, medium or hard, got 'x'"])

    def test_a_bad_places_is_refused(self):
        def check(places):
            return self.check_one("Tom", {"riddle": self.CAT, "places": places})
        for places in ("US", [], None, {"US": True}, ("US",)):
            self.assertEqual(check(places),
                             [f"Tom: {self.CAT!r}: places must be a list of codes; leave it out to count everywhere"],
                             repr(places))
        for code in (5, "FR", "us", "gb", "GB-UKM", "", None, ["US"]):
            self.assertEqual(check([code]), [f"Tom: {self.CAT!r}: {code!r} is not a known place or group"], repr(code))
        self.assertEqual(check(["UK"]), [f"Tom: {self.CAT!r}: 'UK' is not a code; write 'GB'"])
        self.assertEqual(check(["US", "US"]), [f"Tom: {self.CAT!r}: 'US' is listed twice in places"])
        self.assertEqual(check(["GB", "GB-SCT", "GB"]), [f"Tom: {self.CAT!r}: 'GB' is listed twice in places"])
        # each code is judged where it stands, and every problem is reported
        self.assertEqual(check(["FR", "US", "UK", "US", "FR"]),
                         [f"Tom: {self.CAT!r}: 'FR' is not a known place or group",
                          f"Tom: {self.CAT!r}: 'UK' is not a code; write 'GB'",
                          f"Tom: {self.CAT!r}: 'US' is listed twice in places",
                          f"Tom: {self.CAT!r}: 'FR' is not a known place or group"])

    def test_a_victim_mark_is_true_or_false_only(self):
        for value in (0, 1, "no", "false", None, 0.0, [False]):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "victim": value}),
                             [f"Tom: {self.CAT!r}: victim must be true or false, got {value!r}"], repr(value))
        for value in (True, False):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "victim": value}), [], value)

    def test_an_arrested_mark_is_true_or_false_only(self):
        for value in (0, 1, "no", "false", None, 0.0, [False]):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "arrested": value}),
                             [f"Tom: {self.CAT!r}: arrested must be true or false, got {value!r}"], repr(value))
        for value in (True, False):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "arrested": value}), [], value)
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "victim": value, "arrested": value}), [], value)

    def test_a_level_is_one_of_three_words(self):
        for value in ("Easy", "medium ", "HARD", "", 3, None, ["easy"]):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "level": value}),
                             [f"Tom: {self.CAT!r}: level must be easy, medium or hard, got {value!r}"], repr(value))
        for value in wording.LEVELS:
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "level": value}), [], value)

    def test_a_bad_keep_off_is_refused(self):
        rule = Wording.RULE
        def check(keep_off):
            return self.check_one("Homer", {"riddle": self.DOH, "keep_off": keep_off})
        for keep_off in ("Bart", [], None, {"Bart": True}):
            self.assertEqual(check(keep_off),
                             [f"Homer: {self.DOH!r}: keep_off must be a list of names; leave it out to keep no one off"],
                             repr(keep_off))
        for name, why in (("bart", ""), ("BART", ""), ("Maximilian", ""), (5, ""), (None, ""),
                          ("Mary Ann", ": ' ' (U+0020) is not a letter A to Z"),
                          ("\u0301Bart", ": it starts with an accent or other mark, U+0301, before any letter")):
            self.assertEqual(check([name]), [f"Homer: {self.DOH!r}: keep_off holds {name!r}, which {rule}{why}"], repr(name))
        # a name that is not text does not stop the check of the names after it
        self.assertEqual(check([5, "bart", None]), [f"Homer: {self.DOH!r}: keep_off holds 5, which {rule}",
                                                     f"Homer: {self.DOH!r}: keep_off holds 'bart', which {rule}",
                                                     f"Homer: {self.DOH!r}: keep_off holds None, which {rule}"])
        for own in ("Homer", "Hom\u00e8r", "Home\u0300r"):
            self.assertEqual(check([own]), [f"Homer: {self.DOH!r}: keep_off holds the riddle's own name"], ascii(own))
        # the own name written twice is the own name each time, and not also listed twice
        self.assertEqual(check(["Homer", "Homer"]), [f"Homer: {self.DOH!r}: keep_off holds the riddle's own name"] * 2)
        self.assertEqual(check(["Zo\u00eb", "Marge", "Zoe"]), [f"Homer: {self.DOH!r}: 'Zoe' is listed twice in keep_off"])
        self.assertEqual(check(["McCoy", "Mccoy"]), [f"Homer: {self.DOH!r}: 'Mccoy' is listed twice in keep_off"])
        self.assertEqual(check(["Marge", "Mona", "Zo\u00eb", "McCoy"]), [])

    def test_who_is_text_or_left_out(self):
        for value in (5, ["x"], None, False):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "who": value}),
                             [f"Tom: {self.CAT!r}: who must be text, got {value!r}"], repr(value))
        for value in ("", "the grey cat in the cartoons with Jerry", "Zo\u00eb"):
            self.assertEqual(self.check_one("Tom", {"riddle": self.CAT, "who": value}), [], value)

    def test_today_s_riddle_checks_apply_to_an_object_s_text(self):
        page = Wording.PAGE
        for text, problem in (("the cat who chases Jerry.", "should have no outer spaces or full stop"),
                              (" the cat who chases Jerry", "should have no outer spaces or full stop"),
                              ("the cat who chases Jerry ", "should have no outer spaces or full stop"),
                              ("the cat who\u200bchases Jerry", f"holds U+200B, {page}"),
                              ("the cat called TOM", "gives the name away")):
            self.assertEqual(self.check_one("Tom", {"riddle": text, "level": "hard"}), [f"Tom: {text!r} {problem}"], ascii(text))
        # the fields come first, in their order, then the checks of the text
        text = "Tom the cat."
        self.assertEqual(self.check_one("Tom", {"who": 5, "level": "x", "arrested": "no", "riddle": text, "victim": 0}),
                         [f"Tom: {text!r}: victim must be true or false, got 0",
                          f"Tom: {text!r}: arrested must be true or false, got 'no'",
                          f"Tom: {text!r}: level must be easy, medium or hard, got 'x'",
                          f"Tom: {text!r}: who must be text, got 5",
                          f"Tom: {text!r} should have no outer spaces or full stop",
                          f"Tom: {text!r} gives the name away"])

    def test_what_the_new_messages_quote_is_escaped(self):
        # a line break, an escape, a line a workflow log would read as its own, and a right-to-left override
        odd = "a\nb\x1b[31m\n##[error]x\u202e"
        cases = [{"riddle": self.CAT, odd: 1},                     # a stray field's name
                 {odd: 1},                                          # an object with no riddle
                 {"riddle": self.CAT, "places": [odd]},
                 {"riddle": self.CAT, "victim": odd},
                 {"riddle": self.CAT, "level": odd},
                 {"riddle": self.CAT, "who": [odd]},
                 {"riddle": self.CAT, "keep_off": [odd]},
                 {"riddle": self.CAT, "keep_off": [odd, odd]},      # bad, and listed twice
                 {"riddle": odd, "level": "x"}]                     # the riddle quoted in a field's message
        for entry in cases:
            problems = self.check_one("Tom", entry)
            self.assertTrue(problems, ascii(entry))
            for problem in problems:
                self.assertTrue(problem.isprintable(), ascii(problem))
            self.assertTrue(any(repr(odd) in problem for problem in problems), ascii(entry))
        twice = self.check_one("Tom", {"riddle": self.CAT, "keep_off": [odd, odd]})
        self.assertIn(f"Tom: {self.CAT!r}: {odd!r} is listed twice in keep_off", twice)

    def test_a_plain_line_and_an_object_with_the_same_text_are_listed_twice(self):
        check = wording.check_riddles
        self.assertEqual(check({"Tom": [self.CAT, {"riddle": "the cat who  chases jerry"}]}),
                         ["Tom: 'the cat who  chases jerry' is listed twice"])
        self.assertEqual(check({"Tom": [{"riddle": self.CAT}, self.CAT]}), [f"Tom: {self.CAT!r} is listed twice"])
        self.assertEqual(check({"Tom": [{"riddle": self.CAT}, {"riddle": self.CAT, "level": "hard"}]}),
                         [f"Tom: {self.CAT!r} is listed twice"])
        self.assertEqual(check({"Tom": [{"riddle": "the cartoon cat"}], "Felix": ["the cartoon cat"]}),
                         ["'the cartoon cat' is under both Tom and Felix"])
        self.assertEqual(check({"Tom": ["the cartoon cat"], "Felix": [{"riddle": "the Cartoon cat"}]}),
                         ["'the Cartoon cat' is under both Tom and Felix"])

    def test_a_riddle_given_as_a_record_is_not_a_riddle(self):
        riddle = wording.Riddle("the cat")
        self.assertEqual(wording.check_riddles({"Tom": [riddle]}), [f"Tom: {riddle!r} is not a riddle"])
        self.assertTrue(repr(riddle).startswith("Riddle("), repr(riddle))

    # ---- the records load_riddles gives
    def load(self, table):
        """The table written to a file of its own, and read back."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text(json.dumps(table), encoding="utf-8")
            return wording.load_riddles(path)

    def refusal(self, text):
        """The ValueError load_riddles gives for a file holding `text`, as written."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError) as refused:
                wording.load_riddles(path)
            return str(refused.exception)

    def test_a_field_written_twice_in_a_riddle_is_refused(self):
        cat = json.dumps(self.CAT)
        self.assertEqual(self.refusal('{"Tom": [{"riddle": %s, "victim": false, "victim": true}]}' % cat),
                         f"mine.json: Tom: {self.CAT!r} has 'victim' more than once")
        # the first value is not checked, so it is not let pass unseen either
        self.assertEqual(self.refusal('{"Tom": [{"riddle": %s, "places": ["UK"], "places": ["US"]}]}' % cat),
                         f"mine.json: Tom: {self.CAT!r} has 'places' more than once")
        self.assertEqual(self.refusal('{"Tom": [{"riddle": "the dog", "riddle": %s}]}' % cat),
                         f"mine.json: Tom: {self.CAT!r} has 'riddle' more than once")
        # three times is one report; two fields each written twice are reported in the order they come
        self.assertEqual(self.refusal('{"Tom": [{"riddle": %s, "level": "easy", "level": "hard", "level": "easy"}]}' % cat),
                         f"mine.json: Tom: {self.CAT!r} has 'level' more than once")
        self.assertEqual(self.refusal('{"Tom": ["the dog", {"riddle": %s, "who": "a", "level": "easy", '
                                      '"level": "hard", "who": "b"}]}' % cat),
                         f"mine.json: Tom: {self.CAT!r} has 'who' more than once; "
                         f"Tom: {self.CAT!r} has 'level' more than once")
        # with no riddle to quote, the object is quoted, as in the other messages; it comes after what the check finds
        self.assertEqual(self.refusal('{"Tom": [{"riddle": 5, "victim": true, "victim": false}]}'),
                         "mine.json: Tom: 5 is not a riddle; Tom: {'riddle': 5, 'victim': False} has 'victim' more than once")
        # a repeat is found under any name: the last of two, the first of two, and the middle one of three only
        twice = '{"riddle": %s, "victim": false, "victim": true}' % cat
        for text in ('{"Ann": ["the dog"], "Tom": [%s]}', '{"Tom": [%s], "Ann": ["the dog"]}',
                     '{"Ann": ["the dog"], "Tom": [%s], "Bob": ["the builder"]}'):
            self.assertEqual(self.refusal(text % twice), f"mine.json: Tom: {self.CAT!r} has 'victim' more than once", text)
        # a name that holds no list is refused by the check, naming the file, and not looked into for repeats
        self.assertEqual(self.refusal('{"Ann": 5, "Tom": [{"riddle": %s}]}' % cat), "mine.json: Ann needs a list with at least one riddle")
        # what the message quotes is escaped: written in the file as \u escapes, a line break, an escape, a line a
        # workflow log would read as its own, and a right-to-left override
        odd = "\\n\\u001b[31m\\n##[error]x\\u202e"
        message = self.refusal('{"Tom": [{"riddle": "the cat%s", "x%s": 1, "x%s": 2}]}' % (odd, odd, odd))
        riddle, field = json.loads('"the cat%s"' % odd), json.loads('"x%s"' % odd)
        self.assertTrue(message.startswith("mine.json: "), ascii(message))
        self.assertIn(f"Tom: {riddle!r} has {field!r} more than once", message)
        self.assertTrue(message.isprintable(), ascii(message))
        # a note may still repeat a key, inside an object or not
        table = self.load_text('{"_rules": [{"a": 1, "a": 2}], "_x": {"b": 1, "b": 2}, "Tom": [{"riddle": %s}]}' % cat)
        self.assertEqual(table, {"Tom": [wording.Riddle(self.CAT)]})

    def test_a_table_nested_too_deeply_to_check_is_refused_by_name(self):
        # how deep a value must be to overflow in the check depends on the Python and the computer, so it is made to
        with unittest.mock.patch.object(wording, "check_riddles", side_effect=RecursionError("too deep")):
            message = self.refusal('{"Tom": ["the cat"]}')
        self.assertEqual(message, "mine.json: the file is nested too deeply to check")

    def load_text(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "mine.json")
            path.write_text(text, encoding="utf-8")
            return wording.load_riddles(path)

    def test_a_plain_line_is_a_riddle_with_every_default(self):
        self.assertEqual(self.load({"Tom": ["the cat"]}), {"Tom": [wording.Riddle("the cat", None, True, True, "easy", (), None)]})
        self.assertEqual(self.load({"Tom": [{"riddle": "the cat"}]}),
                         {"Tom": [wording.Riddle("the cat", None, True, True, "easy", (), None)]})

    def test_an_object_is_read_with_every_mark(self):
        who = "the father in the cartoon"
        whole = {"riddle": self.DOH, "places": ["US", "GB"], "victim": False, "arrested": False, "level": "medium",
                 "keep_off": ["Marge"], "who": who}
        self.assertEqual(self.load({"Homer": [whole]})["Homer"],
                         [wording.Riddle(self.DOH, ("US", "GB"), False, False, "medium", ("Marge",), who)])
        # each mark is read on its own: one may be false while the other is left out, or true
        self.assertEqual(self.load({"Homer": [{"riddle": self.DOH, "arrested": False}]})["Homer"],
                         [wording.Riddle(self.DOH, None, True, False, "easy", (), None)])
        self.assertEqual(self.load({"Homer": [{"riddle": self.DOH, "victim": False, "arrested": True}]})["Homer"],
                         [wording.Riddle(self.DOH, None, False, True, "easy", (), None)])
        # the codes as written, in their order, a group and a place in it both kept
        self.assertEqual(self.load({"Homer": [{"riddle": self.DOH, "places": ["GB-SCT", "GB"], "level": "hard"}]})["Homer"],
                         [wording.Riddle(self.DOH, ("GB-SCT", "GB"), True, True, "hard", (), None)])
        self.assertEqual(self.load({"Homer": [{"riddle": self.DOH, "victim": True, "who": ""}]})["Homer"],
                         [wording.Riddle(self.DOH, None, True, True, "easy", (), "")])

    def test_a_printed_table_name_is_kept_off_by_itself(self):
        table = self.load({"Homer": ["Bart Simpson's father", {"riddle": "the man Bart calls Dad", "level": "hard"}],
                           "Bart": ["the boy with the slingshot"]})
        self.assertEqual([riddle.keep_off for riddle in table["Homer"]], [("Bart",), ("Bart",)])
        self.assertEqual(table["Bart"][0].keep_off, ())
        # in the order the riddle prints them, each once
        table = self.load({"Ann": ["the sister Tom and Bob and Tom share"], "Tom": ["the cat"], "Bob": ["the builder"]})
        self.assertEqual(table["Ann"][0].keep_off, ("Tom", "Bob"))

    def test_written_names_come_first_and_each_name_once(self):
        lisa = {"Lisa": ["the Simpson who plays the saxophone"]}
        mona = "the painter of the Mona Lisa"
        for written, kept in ((["Mona", "Lisa"], ("Mona", "Lisa")), (["Mona"], ("Mona", "Lisa")),
                              (["Lisa", "Mona"], ("Lisa", "Mona")), (["Lisa"], ("Lisa",))):
            table = self.load({"Leonardo": [{"riddle": mona, "keep_off": written}], **lisa})
            self.assertEqual(table["Leonardo"][0].keep_off, kept, written)
        # a written name is the same as a printed one in plain letters, in any case: it is kept as written
        table = self.load({"Tom": [{"riddle": "the twin of Zo\u00eb", "keep_off": ["Zoe"]}],
                           "Zo\u00eb": ["the heroine of a French novel"]})
        self.assertEqual(table["Tom"][0].keep_off, ("Zoe",))
        # and the other way round: written with its accent, printed without
        table = self.load({"Tom": [{"riddle": "the twin of Zoe", "keep_off": ["Zo\u00eb"]}],
                           "Zo\u00eb": ["the heroine of a French novel"]})
        self.assertEqual(table["Tom"][0].keep_off, ("Zo\u00eb",))

    def test_a_printed_name_is_found_whatever_its_case_or_accents(self):
        lines = ["ZOE's twin", "Zo\u00eb's twin brother", "Zoe\u0308's twin sister", "Zoe's twin cousin", "the twin of ZO\u00cb"]
        table = self.load({"Tom": lines, "Zo\u00eb": ["the heroine of a French novel"]})
        self.assertEqual([riddle.keep_off for riddle in table["Tom"]], [("Zo\u00eb",)] * len(lines))
        # and the table's own spelling is kept, whichever way the table writes it
        table = self.load({"Tom": ["Zo\u00eb's twin"], "Zoe\u0308": ["the heroine of a French novel"]})
        self.assertEqual(table["Tom"][0].keep_off, ("Zoe\u0308",))
        # an accent written apart inside the name does not split it in two
        table = self.load({"Tom": ["Rene\u0301e's brother"], "Ren\u00e9e": ["the star of a diary film"]})
        self.assertEqual(table["Tom"][0].keep_off, ("Ren\u00e9e",))

    def test_printed_names_are_found_alike_on_every_python(self):
        # U+A7C1 is a letter since Unicode 14 and unassigned in Unicode 3.2, so it ends the word on every Python
        table = self.load({"Homer": ["Bart\ua7c1 Simpson's father"], "Bart": ["the boy with the slingshot"]})
        self.assertEqual(table["Homer"][0].keep_off, ("Bart",))
        # U+0221 is a letter since Unicode 4.0, so every Python's own tables would join it to the name
        table = self.load({"Homer": ["Bart\u0221 Simpson's father"], "Bart": ["the boy with the slingshot"]})
        self.assertEqual(table["Homer"][0].keep_off, ("Bart",))
        # a digit ends a word; a modifier letter (U+02B0) or a letter with no case (U+05D0) is part of one
        table = self.load({"Homer": ["Bart2 Simpson's father", "Bart\u02b0 Simpson's father", "Bart\u05d0 Simpson's father"],
                           "Bart": ["the boy with the slingshot"]})
        self.assertEqual([riddle.keep_off for riddle in table["Homer"]], [("Bart",), (), ()])
        # a capital with its accent on starts a printed name, and one in small letters does not
        table = self.load({"Tom": ["\u00c9mile's twin", "the twin of \u00e9mile"], "\u00c9mile": ["the boy in the book"]})
        self.assertEqual([riddle.keep_off for riddle in table["Tom"]], [("\u00c9mile",), ()])

    # One character of each general category in Unicode 3.2, chosen by that category: a letter of any kind is part
    # of a word, so a name with one after it is not printed; anything else ends the word. U+0221 is unassigned in 3.2.
    EACH_CATEGORY = {"Lu": "\u00c6", "Ll": "\u00b5", "Lt": "\u01c5", "Lm": "\u02b0", "Lo": "\u01bb",
                     "Mn": "\u07a6", "Mc": "\u0903", "Me": "\u0488", "Nd": "\u0660", "Nl": "\u16ee", "No": "\u00b2",
                     "Pc": "\u203f", "Pd": "\u058a", "Ps": "\u0f3a", "Pe": "\u0f3b", "Pi": "\u00ab", "Pf": "\u00bb",
                     "Po": "\u00a1", "Sm": "\u00ac", "Sc": "\u00a2", "Sk": "\u00a8", "So": "\u00a6", "Zs": "\u00a0",
                     "Zl": "\u2028", "Zp": "\u2029", "Cc": "\u0080", "Cf": "\u06dd", "Cs": "\ud800", "Co": "\ue000",
                     "Cn": "\u0221"}

    def test_every_category_of_character_after_a_name_is_read_as_a_letter_or_not(self):
        old = unicodedata.ucd_3_2_0
        self.assertEqual(len(self.EACH_CATEGORY), 30)
        names = {"bart": "Bart"}
        for category, char in self.EACH_CATEGORY.items():
            # each sample is of its category, stays itself when made plain, and so reaches the word split as it is
            self.assertEqual(old.category(char), category, ascii(char))
            self.assertEqual(wording._plain(char), char, ascii(char))
            line = f"Bart{char} Simpson's father"
            kept = () if category[0] == "L" else ("Bart",)
            # a riddle the check refuses, for a character that cannot go on a page, is read by _record alone
            refused = category in ("Zl", "Zp", "Cc", "Cf", "Cs", "Co")
            self.assertEqual(bool(wording.check_riddles({"Homer": [line]})), refused, category)
            self.assertEqual(wording._record(line, names).keep_off, kept, category)
            if not refused:
                table = self.load({"Homer": [line], "Bart": ["the boy with the slingshot"]})
                self.assertEqual(table["Homer"][0].keep_off, kept, category)

    def test_a_character_whose_letter_status_changed_since_unicode_3_2_is_read_by_3_2(self):
        # every code point assigned in Unicode 3.2 and in this Python that is a letter in one and not the other:
        # what it does after a name is what Unicode 3.2 says, so the same table keeps the same names off on each Python
        old, names = unicodedata.ucd_3_2_0, {"bart": "Bart"}
        changed = [chr(point) for point in range(0x110000)
                   if old.category(chr(point)) != "Cn" and unicodedata.category(chr(point)) != "Cn"
                   and (old.category(chr(point))[0] == "L") != (unicodedata.category(chr(point))[0] == "L")
                   and wording._plain(chr(point)) == chr(point)]
        self.assertIn("\u02c8", changed)       # a modifier letter now, a modifier symbol in 3.2: it ends the word
        for char in changed:
            kept = () if old.category(char)[0] == "L" else ("Bart",)
            self.assertEqual(wording._record(f"Bart{char} Simpson's father", names).keep_off, kept, ascii(char))
        table = self.load({"Homer": ["Bart\u02c8 Simpson's father"], "Bart": ["the boy with the slingshot"]})
        self.assertEqual(table["Homer"][0].keep_off, ("Bart",))

    def test_a_word_in_small_letters_keeps_no_one_off(self):
        table = self.load({"Bob": ["the jack of all trades", "the man who knows jack"], "Jack": ["the lad with the beanstalk"]})
        self.assertEqual([riddle.keep_off for riddle in table["Bob"]], [(), ()])
        self.assertEqual(self.load({"Bob": ["the man Jack knows"], "Jack": ["the lad with the beanstalk"]})["Bob"][0].keep_off,
                         ("Jack",))

    def test_a_name_inside_a_longer_word_keeps_no_one_off(self):
        table = self.load({"Sanders": ["the Kentucky colonel"], "Ken": ["Barbie's boyfriend"]})
        self.assertEqual(table["Sanders"][0].keep_off, ())
        table = self.load({"Sanders": ["the Kentucky colonel Ken knows"], "Ken": ["Barbie's boyfriend"]})
        self.assertEqual(table["Sanders"][0].keep_off, ("Ken",))

    def test_the_shipped_table_keeps_off_the_eleven_printed_names(self):
        printed = [("Barbie", "Ken"), ("Bart", "Homer"), ("Ernie", "Bert"), ("Fred", "Wilma"), ("Homer", "Bart"),
                   ("Jack", "Rose"), ("Jerry", "Tom"), ("Ken", "Barbie"), ("Leonardo", "Lisa"), ("Romeo", "Juliet"),
                   ("Tom", "Jerry")]
        table = wording.load_riddles()
        kept = sorted((name, riddle.keep_off) for name, riddles in table.items() for riddle in riddles if riddle.keep_off)
        self.assertEqual(kept, [(owner, (name,)) for owner, name in printed])
        # no riddle in the table carries a mark but the victim and arrested ones: each is its text with the defaults, and
        # what it prints; 38 may never name the victim (#56) and 2 never the arrested person (#63; tests/test_builder.py
        # pins which)
        for name, riddles in table.items():
            for riddle in riddles:
                self.assertEqual(riddle, wording.Riddle(riddle.text, None, riddle.victim, riddle.arrested, "easy",
                                                        riddle.keep_off, None), name)
        self.assertEqual(sum(not riddle.victim for riddles in table.values() for riddle in riddles), 38)
        self.assertEqual(sum(not riddle.arrested for riddles in table.values() for riddle in riddles), 2)

    # ---- which riddles count for a place
    CODES = ("US", "GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR", "GB", "GB-GBN")

    def counted(self, places):
        """The codes a riddle with these places counts for."""
        riddle = wording.Riddle("the cat", places)
        return {code for code in self.CODES if wording.counts_for(riddle, code) is True}

    def test_a_riddle_with_no_places_counts_everywhere(self):
        self.assertEqual(sorted(self.CODES), sorted(wording.PLACES | wording.GROUPS.keys()))
        for code in self.CODES:
            self.assertIs(wording.counts_for(wording.Riddle("the cat"), code), True, code)

    def test_a_riddle_counts_for_a_place_it_names_or_a_group_holding_it(self):
        for code in self.CODES:
            self.assertIs(wording.counts_for(wording.Riddle("the cat", ("US",)), code), code == "US", code)
        self.assertEqual(self.counted(("US",)), {"US"})
        self.assertEqual(self.counted(("GB",)), {"GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR", "GB", "GB-GBN"})
        self.assertEqual(self.counted(("GB-GBN",)), {"GB-ENG", "GB-SCT", "GB-WLS", "GB-GBN"})
        self.assertEqual(self.counted(("GB-NIR",)), {"GB-NIR"})
        self.assertEqual(self.counted(("US", "GB-WLS")), {"US", "GB-WLS"})
        self.assertEqual(self.counted(("US", "GB")), set(self.CODES))

    def test_a_riddle_for_one_nation_does_not_count_for_the_union(self):
        self.assertEqual(self.counted(("GB-SCT",)), {"GB-SCT"})
        # a group counts when every place in it does, however the places are named
        self.assertEqual(self.counted(("GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR")),
                         {"GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR", "GB", "GB-GBN"})
        self.assertEqual(self.counted(("GB-WLS", "GB-ENG", "GB-SCT")), {"GB-ENG", "GB-SCT", "GB-WLS", "GB-GBN"})
        self.assertEqual(self.counted(("GB-GBN", "GB-NIR")), {"GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR", "GB", "GB-GBN"})
        self.assertEqual(self.counted(("GB-ENG", "GB-SCT", "GB-NIR")), {"GB-ENG", "GB-SCT", "GB-NIR"})

    def test_a_wrong_code_is_refused(self):
        table = {"Tom": [wording.Riddle("the cat")], "Bob": [wording.Riddle("the builder", ("US",))]}
        for code, message in (("UK", "'UK' is not a code; write 'GB'"), ("FR", "'FR' is not a known place or group"),
                              ("us", "'us' is not a known place or group"), ("", "'' is not a known place or group"),
                              (None, "None is not a known place or group"), (["US"], "['US'] is not a known place or group"),
                              (("US",), "('US',) is not a known place or group")):
            for riddle in table.values():
                with self.assertRaises(ValueError) as refused:
                    wording.counts_for(riddle[0], code)
                self.assertEqual(str(refused.exception), message, repr(code))
            for given in (table, {}):
                with self.assertRaises(ValueError) as refused:
                    wording.riddles_for(given, code)
                self.assertEqual(str(refused.exception), message, repr(code))

    def test_only_the_riddles_for_a_place_are_kept(self):
        everywhere, us, us_too, gb = (wording.Riddle("the cat"), wording.Riddle("the builder", ("US",)),
                                      wording.Riddle("the sister", ("US",)), wording.Riddle("the aunt", ("GB",)))
        table = {"Tom": [everywhere], "Bob": [us], "Ann": [us_too, gb]}
        as_given = {name: list(riddles) for name, riddles in table.items()}
        self.assertEqual(wording.riddles_for(table, "GB-ENG"), {"Tom": [everywhere], "Ann": [gb]})
        self.assertEqual(list(wording.riddles_for(table, "US")), ["Tom", "Bob", "Ann"])
        self.assertEqual(wording.riddles_for(table, "US"), {"Tom": [everywhere], "Bob": [us], "Ann": [us_too]})
        self.assertEqual(wording.riddles_for(table, "GB"), {"Tom": [everywhere], "Ann": [gb]})
        self.assertEqual(wording.riddles_for({}, "US"), {})
        kept = wording.riddles_for(table, "US")
        kept["Ann"].append(gb)
        self.assertEqual(table, as_given)
        # a list where every riddle counts is a new list too, not the table's own
        kept = wording.riddles_for(table, "US")
        self.assertIsNot(kept["Tom"], table["Tom"])
        kept["Tom"].append(gb)
        self.assertEqual(table, as_given)
        self.assertEqual(wording.riddles_for({"Bob": [us]}, "GB-NIR"), {})

    def test_the_riddle_table_describes_the_object_form(self):
        path = Path(wording.__file__).with_name("riddles.json")
        notes = " ".join(json.loads(path.read_text(encoding="utf-8"))["_rules"])
        for field in wording.FIELDS:
            self.assertRegex(notes, rf"\b{field}\b", field)
        for code in sorted(wording.PLACES | wording.GROUPS.keys()):
            self.assertRegex(notes, rf"(?<![\w-]){code}(?![\w-])", code)
        for level in wording.LEVELS:
            self.assertRegex(notes, rf"\b{level}\b", level)
        self.assertIn("kept off by itself", notes)
        self.assertIn("not UK", notes)


# ---- #37: every way in refuses what is not of its kind -------------------------------------------------------------

# One value of each kind. A way in is handed each, in each place, that is not of the kind the place takes.
WRONG = (None, 5, 2.5, True, b"Ab", object(), "Ab", [], {})
# Collections in no fixed order: where the order of what is given reaches what comes out, they are the wrong kind too.
UNORDERED = (set(), frozenset(), {"Ab"}, frozenset({"Ab"}), {"Ab": 1}, {}.keys(), {}.values(), {}.items(),
             {"Ab": 1}.keys(), {"Ab": 1}.values(), {"Ab": 1}.items())
WRONG += UNORDERED
# What each place takes, as a test of one of the values above.
KINDS = {
    "walked": lambda value: isinstance(value, list),                # anything walked in order that is not text
    "rules": lambda value: isinstance(value, list),                 # the same, and each thing in it an engine.Rule
    "list": lambda value: isinstance(value, list),                  # a list or a tuple
    "text": lambda value: isinstance(value, str),
    "text or bytes": lambda value: isinstance(value, (str, bytes)),
    "text or nothing": lambda value: value is None or isinstance(value, str),
    "list or nothing": lambda value: value is None or isinstance(value, list),
    "map": lambda value: isinstance(value, dict),
    "whole number": lambda value: type(value) is int,
    "true or false": lambda value: type(value) is bool,
    "none of these": lambda value: False,
}
BOARD = e.Board(NAMES, SHAPE)
SMALL_TABLE = {name: [wording.Riddle("the cat")] for name in ("Cal", "Dee", "Eve")}
# Each way in: its label, what to call, and for each place in turn the good value, what the place takes, how its message
# starts, and what else the message says of what came: its "type" (the kind's name, as #37 asks) or its "value" (a
# message older than #37, which quotes what came, and which the tests above pin word for word).
WAYS_IN = [
    ("Board", e.Board, [(NAMES, "walked", "names must be a list of names", "type"),
                        (SHAPE, "none of these", "shape must be four positive whole numbers", None)]),
    ("Rule", e.Rule, [("page", "text", "unknown scope", "value"), ("begins", "text", "unknown match", "value"),
                      ("L", "text", "value must be letters", "value"),
                      (False, "true or false", "positive must be True or False", "value")]),
    ("Rule.from_list", e.Rule.from_list, [(["page", "begins", "L", False], "none of these", "a saved rule is", "value")]),
    ("rule_space", e.rule_space, [(BOARD, "none of these", "board must be an engine.Board", "type"),
                                  (["A"], "list", "letter sets must be a list or a tuple", "value"),
                                  (["Ruth"], "list", "named people must be a list or a tuple", "value")]),
    ("survivors", e.survivors, [(CASE, "rules", "rules must be", "type"),
                                (BOARD, "none of these", "board must be an engine.Board", "type")]),
    ("audit", e.audit, [(CASE, "rules", "rules must be", "type"),
                        (BOARD, "none of these", "board must be an engine.Board", "type")]),
    ("decoys", e.decoys, [(CASE, "rules", "rules must be", "type"),
                          (BOARD, "none of these", "board must be an engine.Board", "type"),
                          (1, "whole number", "killer must be a whole number", "type")]),
    ("case_to_json", e.case_to_json, [(BOARD, "none of these", "board must be an engine.Board", "type"),
                                      (CASE, "rules", "rules must be", "type")]),
    # A saved case written out here, so that nothing in the package is called while this file is imported
    ("case_from_json", e.case_from_json, [(json.dumps({"shape": list(SHAPE), "names": NAMES, "rules": [
        ["page", "begins", "L", False], ["next_to", "contains", "A", True], ["name", "begins", "A", False],
        ["near", "begins", "HELP", True], ["name", "is", "Michael", False]]}), "text or bytes", "a saved case must be text", "type")]),
    # A path may be text or a path; None reads the shipped table.
    ("load_riddles", wording.load_riddles, [(None, "text or nothing", "a riddle table's path must be text or a path", "type")]),
    # A code that is not text is quoted, as test_a_wrong_code_is_refused pins it.
    ("counts_for", wording.counts_for, [(wording.Riddle("the cat"), "none of these", "riddle must be a wording.Riddle", "type"),
                                        ("US", "text", "", "value")]),
    ("riddles_for", wording.riddles_for, [({"Tom": [wording.Riddle("the cat")]}, "map", "the riddle table must map", "type"),
                                          ("US", "text", "", "value")]),
    # Nothing as a riddle is refused only where a riddle is needed, in its own words.
    ("sentence", wording.sentence, [(e.Rule("line", "is", "Michael"), "none of these", "rule must be an engine.Rule", "type"),
                                    (RIDDLE, "text or nothing", "a riddle is one piece of text", "value")]),
    ("arrest", wording.arrest, [(RIDDLE, "text or nothing", "a riddle is one piece of text", "value")]),
    ("name_problem", wording.name_problem, [("Zoe", "text", "a name must be text", "type")]),
    ("fold", wording.fold, [("Zo\u00eb", "text", "text to fold must be text", "type")]),
    ("load_names", builder.load_names, [(None, "text or nothing", "a name pool's path must be text or a path", "type")]),
    ("near_twins", builder.near_twins, [("Ann", "text", "names must be text", "type"), ("Anna", "text", "names must be text", "type")]),
    # Each keyword of build_board in turn, on a small board so the good call is quick. A shape is refused as Board refuses it.
    ("build_board", lambda table, seed, shape, place, level, include, exclude, killer, killer_initial, extras, names:
        builder.build_board(table, seed, shape=shape, place=place, level=level, include=include, exclude=exclude,
                            killer=killer, killer_initial=killer_initial, extras=extras, names=names),
     [(SMALL_TABLE, "map", "the riddle table must map", "type"), (1, "whole number", "seed must be a whole number", "type"),
      ((1, 1, 2, 4), "none of these", "shape must be four positive whole numbers", None),
      ("US", "text", "place must be text", "type"), ("easy", "text", "level must be", "type"),
      (["Ann"], "list", "include must be a list of names", "type"), (["Bob"], "list", "exclude must be a list of names", "type"),
      (None, "text or nothing", "killer must be a name or None", "type"),
      (None, "text or nothing", "killer_initial must be one letter A to Z", "type"),
      (1, "whole number", "extras must be a whole number 0 or more", "type"),
      (None, "list or nothing", "names must be a list of names", "type")]),
    ("candidates", clues.candidates, [(BOARD, "none of these", "board must be an engine.Board", "type"),
                                      (["Ruth"], "list", "named people must be a list or a tuple", "value")]),
    # The case of the worked example, with Ruth as its victim, and its clue next to a name containing A, which Maxwell's and
    # Michael's own names fit, swapped for one that strikes the same suspects and neither own name fits (#52)
    ("prove", clues.prove, [(clues.Case(BOARD, tuple(e.Rule("next_to", "ends", "NIGHT", False) if rule == e.Rule("next_to", "contains", "A")
                                                     else rule for rule in CASE), "Maxwell", "Ruth", "Michael",
                                        (("Ruth", wording.Riddle("the gleaner in the fields")), ("Michael", wording.Riddle(RIDDLE))), 0),
                             "none of these", "case must be a clues.Case", "type")]),
    # Each keyword of make_case in turn, on a small board so the good call is quick, with a riddle table made here, so that
    # no file is read while this file is imported. A board option is refused as build_board refuses it.
    ("make_case", lambda table, seed, count, riddles, shape, place, level, include, exclude, killer, killer_initial, names:
        clues.make_case(table, seed, clues=count, riddles=riddles, shape=shape, place=place, level=level, include=include,
                        exclude=exclude, killer=killer, killer_initial=killer_initial, names=names),
     [({name: [wording.Riddle(f"the one who {does}")] for name, does in (("Cal", "sings"), ("Dee", "dances"), ("Eve", "paints"),
                                                                        ("Fay", "sails"), ("Gus", "bakes"), ("Ivy", "climbs"))},
       "map", "the riddle table must map", "type"), (1, "whole number", "seed must be a whole number", "type"),
      (5, "whole number", "clues must be a whole number", "type"), ((1, 2), "none of these", "riddles must be a pair", "type"),
      ((1, 2, 6, 4), "none of these", "shape must be four positive whole numbers", None),
      ("US", "text", "place must be text", "type"), ("easy", "text", "level must be", "type"),
      (["Ann"], "list", "include must be a list of names", "type"), (["Bob"], "list", "exclude must be a list of names", "type"),
      (None, "text or nothing", "killer must be a name or None", "type"),
      (None, "text or nothing", "killer_initial must be one letter A to Z", "type"),
      (None, "list or nothing", "names must be a list of names", "type")]),
    # A case made by hand on the worked example's board, with one clue about Holly, as a record and as saved text written out
    # here, so that nothing in the package is called while this file is imported
    ("save", casefile.save, [(casefile.Saved(
        clues.Case(BOARD, (e.Rule("line", "is", "Holly", False), e.Rule("name", "ends", "SLAY"), e.Rule("next_to", "ends", "NIGHT", False),
                           e.Rule("name", "is", "Michael", False)), "Maxwell", "Amber", "Michael",
                   (("Amber", wording.Riddle("the light between red and green")), ("Michael", wording.Riddle(RIDDLE)),
                    ("Holly", wording.Riddle("the plant that decks the halls"))), 0),
        (("clues", 3), ("riddles", (1, 1)), ("shape", SHAPE), ("place", "US"), ("level", "easy"), ("include", ()), ("exclude", ()),
         ("killer", None), ("killer_initial", None)), (("riddles", "0" * 64), ("names", "0" * 64))),
        "none of these", "saved must be a casefile.Saved", "type")]),
    ("load", casefile.load, [(json.dumps({
        "format": 2, "shape": list(SHAPE), "names": NAMES, "rules": [["line", "is", "Holly", False], ["name", "ends", "SLAY", True],
                                                                     ["next_to", "ends", "NIGHT", False], ["name", "is", "Michael", False]],
        "killer": "Maxwell", "victim": "Amber", "decoy": "Michael",
        "riddles": [[name, {"text": text, "places": None, "victim": True, "arrested": True, "level": "easy", "keep_off": [],
                              "who": None}]
                    for name, text in (("Amber", "the light between red and green"), ("Michael", RIDDLE),
                                       ("Holly", "the plant that decks the halls"))],
        "seed": 0, "made_with": {"clues": 3, "riddles": [1, 1], "shape": list(SHAPE), "place": "US", "level": "easy", "include": [],
                                 "exclude": [], "killer": None, "killer_initial": None},
        "tables": {"riddles": "0" * 64, "names": "0" * 64}}), "text or bytes", "a saved case must be text or bytes", "type")]),
    ("digest", casefile.digest, [(b"Ab", "text or bytes", "data to digest must be bytes", "type")]),
    # The command, with what it prints caught: the good command line asks only for its help
    ("main", lambda argv: quiet(cli.main, argv), [(["--help"], "list or nothing", "argv must be a list of text", "type")]),
]
def quiet(call, *args):
    """call(*args) with what it prints to standard output and standard error caught and dropped."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return call(*args)


# Public, and taking what they are given as the ways in made it: they check little (REVIEW.md).
HELPERS = {"matches", "holds", "letters", "Board.index", "Board.cells"}
# Records the package makes and hands out.
RECORDS = {"Audit", "Riddle", "Setup", "Case", "Saved"}
# A riddle table in memory has its problems listed, not raised (REVIEW.md): test_a_table_of_the_wrong_kind_is_listed_not_raised.
LISTED = {"check_riddles"}
# Every module of the package, found in its folder, so a new module is held to a row for each public name without being listed.
MODULES = tuple(importlib.import_module(f"wrong_person.{found.name}") for found in pkgutil.iter_modules(wrong_person.__path__))


def public_callables(module):
    """Every public function and class the module defines, and each public method of those classes, by its name in the
    module. A method that takes nothing but what it is called on takes nothing in, so it is left out, and so are the copies
    of a function that mutmut makes beside it, whose names hold "__mutmut_"."""
    found = set()
    for name in dir(module):
        thing = getattr(module, name)
        if (name.startswith("_") or "__mutmut_" in name or not callable(thing)
                or getattr(thing, "__module__", None) != module.__name__):
            continue
        found.add(name)
        if isinstance(thing, type):
            for part in vars(thing):
                method = getattr(thing, part)
                if (not part.startswith("_") and "__mutmut_" not in part and callable(method)
                        and list(inspect.signature(method).parameters) != ["self"]):
                    found.add(f"{name}.{part}")
    return found


class WrongKinds(unittest.TestCase):
    """Every public way into the package refuses input of the wrong kind with a ValueError, and nothing else (#37)."""

    def refuse(self, label, call, args, start):
        with self.assertRaises(ValueError, msg=f"{label} {args!r}") as refused:
            call(*args)
        message = str(refused.exception)
        self.assertTrue(message.startswith(start), f"{label}: {message!r}")
        return message

    def test_every_way_in_refuses_the_wrong_kind_with_a_value_error(self):
        for label, call, places in WAYS_IN:
            good = [place[0] for place in places]
            call(*good)                                     # the good call is taken
            for at, (_, kind, start, says) in enumerate(places):
                for value in WRONG:
                    if KINDS[kind](value):
                        continue
                    args = good[:at] + [value] + good[at + 1:]
                    with self.subTest(label=label, at=at, value=value):
                        message = self.refuse(label, call, args, start)
                        if says == "type":
                            self.assertIn(type(value).__name__, message)
                        elif says == "value":
                            self.assertIn(repr(value), message)
                    if kind == "rules":                     # each thing in the rules is an engine.Rule
                        args = good[:at] + [[CASE[0], value]] + good[at + 1:]
                        with self.subTest(label=label, at=at, inside=value):
                            self.assertEqual(self.refuse(label, call, args, start),
                                             f"rules must be engine.Rule, got {type(value).__name__}")

    def test_every_public_name_has_a_row_or_is_a_helper(self):
        named = {label for label, _, _ in WAYS_IN} | HELPERS | RECORDS | LISTED
        self.assertLessEqual({e, wording, builder, clues}, set(MODULES))
        for module in MODULES:
            self.assertLessEqual(public_callables(module), named, module.__name__)
        self.assertEqual(public_callables(e), {"Audit", "Board", "Board.cells", "Board.index", "Rule", "Rule.from_list",
                                               "audit", "case_from_json", "case_to_json", "decoys", "holds", "matches",
                                               "rule_space", "survivors"})
        self.assertEqual(public_callables(wording), {"Riddle", "arrest", "check_riddles", "counts_for", "letters", "load_riddles",
                                                     "riddles_for", "sentence", "name_problem", "fold"})
        self.assertEqual(public_callables(builder), {"load_names", "near_twins", "build_board", "Setup"})
        self.assertEqual(public_callables(clues), {"candidates", "make_case", "prove", "Case"})

    def test_the_copies_mutmut_makes_are_not_ways_in(self):
        # mutmut, which the mutation job runs, puts each mutant of a function beside it, under a name with "__mutmut_" in it
        module = types.ModuleType("made_up")
        exec("def ask(x): pass\ndef x_ask__mutmut_1(x): pass\ndef x_ask__mutmut_orig(x): pass\n"
             "class Desk:\n    def ring(self, x): pass\n    def x\u01c1Desk\u01c1ring__mutmut_1(self, x): pass\n", vars(module))
        self.assertEqual(public_callables(module), {"ask", "Desk", "Desk.ring"})

    def test_a_board_refuses_text_as_its_names(self):
        for names in ("Ab", b"Ab", bytearray(b"Ab")):
            with self.assertRaises(ValueError) as refused:
                e.Board(names, (1, 1, 1, 2))
            self.assertEqual(str(refused.exception), f"names must be a list of names, not {type(names).__name__}")
        with self.assertRaises(ValueError) as refused:
            e.Board(5, (1, 1, 1, 2))
        self.assertEqual(str(refused.exception), "names must be a list of names, not int")
        self.assertEqual(e.Board(iter(["Ab", "Cd"]), (1, 1, 1, 2)).names, ("Ab", "Cd"))     # walked once, as before

    def test_names_and_rules_in_no_fixed_order_are_refused(self):
        # a set's order changes with Python's hash seed, so the same call could give another board or another case
        for given in UNORDERED:
            with self.subTest(given=given):
                with self.assertRaises(ValueError) as refused:
                    e.Board(given, (1, 1, 1, 2))
                self.assertEqual(str(refused.exception), f"names must be a list of names, not {type(given).__name__}")
                for call, args in ((e.survivors, (BOARD,)), (e.audit, (BOARD,)), (e.decoys, (BOARD, 1)),
                                   (e.case_to_json, None)):
                    with self.assertRaises(ValueError) as refused:
                        call(BOARD, given) if args is None else call(given, *args)
                    self.assertEqual(str(refused.exception), f"rules must be a list of engine.Rule, got {type(given).__name__}")
        self.assertEqual(e.Board(("Ab", "Cd"), (1, 1, 1, 2)).names, ("Ab", "Cd"))
        self.assertEqual(e.survivors(tuple(CASE), BOARD), e.survivors(CASE, BOARD))

    def test_decoys_refuses_a_killer_off_the_board(self):
        last = len(BOARD) - 1
        for killer in (-1, last + 1, 99, -len(BOARD)):
            with self.assertRaises(ValueError) as refused:
                e.decoys(CASE, BOARD, killer)
            self.assertEqual(str(refused.exception), f"killer must be from 0 to {last}, got {killer}")
        for killer in (0, last):
            self.assertIsInstance(e.decoys(CASE, BOARD, killer), list)

    def test_a_table_of_the_wrong_kind_is_listed_not_raised(self):
        for table in ([], None, "Tom", 5, (("Tom", ["the cat"]),)):
            self.assertEqual(wording.check_riddles(table),
                             [f"the riddle table must map names to lists of riddles, not {type(table).__name__}"])
        for name in (5, None, b"Tom", ("Tom",), 2.5, True):
            problems = wording.check_riddles({name: ["x"], "Tom": ["the cat"]})
            self.assertEqual(problems, [f"names in the table must be text, not {type(name).__name__}"], repr(name))
        # the names after one that is not text are still checked, each in its turn
        after = wording.check_riddles({"tom": ["the cat"], "Ann": ["the cat"]})
        self.assertEqual(len(after), 2)
        self.assertEqual(wording.check_riddles({5: ["x"], "tom": ["the cat"], None: [], "Ann": ["the cat"]}),
                         ["names in the table must be text, not int", after[0], "names in the table must be text, not NoneType", after[1]])

    def test_a_riddle_table_in_memory_of_the_wrong_kind_is_refused(self):
        cat = wording.Riddle("the cat")
        for table in ({"Tom": "the cat"}, {"Tom": None}, {"Tom": cat}, {"Tom": [cat], "Ann": 5}):
            with self.assertRaises(ValueError) as refused:
                wording.riddles_for(table, "US")
            kind = type(list(table.values())[-1]).__name__
            self.assertEqual(str(refused.exception), f"the riddle table must map names to lists of wording.Riddle, got {kind}")
        for riddle in ("the cat", None, {"riddle": "the cat"}):
            with self.assertRaises(ValueError) as refused:
                wording.riddles_for({"Tom": [cat, riddle]}, "US")
            self.assertEqual(str(refused.exception), f"riddle must be a wording.Riddle, got {type(riddle).__name__}")
        self.assertEqual(wording.riddles_for({"Tom": (cat,)}, "US"), {"Tom": [cat]})       # a tuple of riddles is taken

    def test_a_riddle_of_the_wrong_kind_is_refused_whatever_the_rule(self):
        for rule in (CASE[0], CASE[4], e.Rule("name", "contains", "A")):
            for riddle in (5, b"the cat", ["the cat"]):
                with self.assertRaises(ValueError) as refused:
                    wording.sentence(rule, riddle)
                self.assertEqual(str(refused.exception), f"a riddle is one piece of text, got {riddle!r}")
            self.assertEqual(wording.sentence(rule), wording.sentence(rule, "anything at all"))

    def test_rules_may_still_come_as_a_generator(self):
        for call in (e.survivors, e.audit):
            self.assertEqual(call((rule for rule in CASE), BOARD), call(CASE, BOARD))
        self.assertEqual(e.decoys((rule for rule in CASE), BOARD, 1), [0])
        self.assertEqual(e.case_to_json(BOARD, (rule for rule in CASE)), e.case_to_json(BOARD, CASE))


if __name__ == "__main__":
    unittest.main(verbosity=2)
