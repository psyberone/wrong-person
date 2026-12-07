"""The board builder and what it is built from: the name rule, the name pool and near-twins (#10).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import hashlib
import itertools
import json
import os
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wrong_person import builder, clues, engine, wording
import per_mutant


@per_mutant.cache
def shipped_table():
    """The shipped riddle table, read when a test first asks and not when this file is imported, so a broken table fails
    the tests that read it and leaves the rest of this file to run."""
    return wording.load_riddles()

# It moved for #56: the victim is drawn among 42 riddles, not 80
SEED_1 = "18e76a63a7d4d3ba28c22ae8e019b01347de7894c347f627e3ddc26229b5cc2f"       # SHA-256 of seed 1's board: its names in order, then the killer, the victim and the arrested person


def digest(setup):
    return hashlib.sha256("\n".join(setup.board.names + (setup.killer, setup.victim, setup.decoy)).encode()).hexdigest()


def as_tuple(setup):
    return (setup.board.names, setup.board.shape, setup.killer, setup.victim, setup.decoy, setup.riddles, setup.seed)


def plain(name):
    return wording.fold(name).upper()


def riddle(text, **marks):
    return wording.Riddle(text, **marks)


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

    def test_the_pool_is_clean(self):
        pool = builder.load_names()
        self.assertIsInstance(pool, tuple)
        self.assertEqual(len(pool), 302)
        self.assertEqual(list(pool), sorted(pool))
        for name in pool:
            self.assertIsNone(wording.name_problem(name), name)
            self.assertEqual(wording.fold(name), name, name)
        self.assertEqual(len({name.upper() for name in pool}), 302)
        # The private-word check, which runs on GitHub over every tracked file, holds the pool to the project's
        # list of words kept out of it; that list is a secret, so it is not repeated here.

    def write(self, text, name="mine.json"):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def refused(self, text):
        with self.assertRaises(ValueError) as refused:
            builder.load_names(self.write(text))
        return str(refused.exception)

    def test_a_pool_of_ones_own_is_checked(self):
        self.assertEqual(builder.load_names(self.write('{"names": ["Zo\\u00eb", "Ann"], "_note": 5}')), ("Zoe", "Ann"))
        self.assertEqual(builder.load_names(str(self.write('{"names": []}'))), ())
        # the file is read as UTF-8, whatever the machine's own encoding
        self.assertEqual(builder.load_names(self.write('{"names": ["Zo\u00eb", "Ren\u00e9e"]}'.encode("utf-8"))), ("Zoe", "Renee"))
        shape = 'mine.json: a name pool is a JSON object with a list of names under "names"'
        for text in ("[]", "{}", '{"names": "Ann"}', '{"names": null}', '{"Names": ["Ann"]}', '"Ann"'):
            self.assertEqual(self.refused(text), shape, text)
        for text in ("not JSON", b'{"names": ["\xff"]}', "[" * 100000, ""):
            self.assertTrue(self.refused(text).startswith("mine.json: "), text)
        self.assertEqual(self.refused('{"names": ["Ann"], "names": ["Bob"]}'), 'mine.json: "names" is written more than once')
        self.assertEqual(builder.load_names(self.write('{"_note": {"names": 1, "names": 2}, "names": ["Ann"]}')), ("Ann",))
        for value, kind in (("5", "int"), ("null", "NoneType"), ('["Ann"]', "list"), ("true", "bool"), ('{"a": 1}', "dict")):
            self.assertEqual(self.refused(f'{{"names": ["Ann", {value}, "Bob"]}}'), f"mine.json: names in the pool must be text, got {kind}")
        for bad in ("zoe", "ZOE", "Zoe Smith", "Bartholomew", ""):
            self.assertEqual(self.refused(json.dumps({"names": ["Ann", bad]})), f"mine.json: {bad!r} {wording.name_problem(bad)}")
        for twice in (["Ann", "Ann"], ["Zoe", "Zo\u00eb"], ["Zo\u00eb", "Bob", "Zoe"], ["McCoy", "Mccoy"]):
            self.assertEqual(self.refused(json.dumps({"names": twice})), f"mine.json: {twice[-1]!r} is listed twice in plain letters")
        # every problem is reported, in the pool's order, and a name refused by the rule is not counted twice
        self.assertEqual(self.refused(json.dumps({"names": ["Ann", 5, "zoe", "Ann", "zoe", None]})),
                         "mine.json: names in the pool must be text, got int; "
                         f"'zoe' {wording.name_problem('zoe')}; 'Ann' is listed twice in plain letters; "
                         f"'zoe' {wording.name_problem('zoe')}; names in the pool must be text, got NoneType")
        with self.assertRaises(OSError):            # a file that cannot be opened is Python's own error, as for a riddle table
            builder.load_names(Path(self.write("{}").parent, "nothing.json"))

    def test_near_twins_are_one_letter_apart(self):
        table = ((("Elvis", "Elvin"), True), (("Ann", "Anna"), True), (("Jon", "John"), True), (("Zoe", "Zo\u00eb"), True), (("Zo\u00eb", "Zoey"), True),
                 (("anna", "ANN"), True), (("Ann", "Ann"), True), (("Bart", "Burt"), True), (("Ann", "Nn"), True),
                 (("Alex", "Axel"), False), (("Ann", "Anne" + "e"), False), (("Tom", "Tim" + "my"), False),
                 (("Ann", "Bob"), False), (("Anna", "Nana"), False), (("Ab", "Ba"), False), (("Mark", "Mike"), False),
                 (("Abcde", "Abxdy"), False), (("Ann", "Na"), False))
        for (a, b), twins in table:
            self.assertIs(builder.near_twins(a, b), twins, (a, b))
            self.assertIs(builder.near_twins(b, a), twins, (b, a))


class FromBytes(unittest.TestCase):
    """The loaders that take bytes already read: what the file loaders give, told as the file named."""

    SHIPPED = Path(builder.__file__).parent

    def refusal(self, read, *args):
        with self.assertRaises(ValueError) as refused:
            read(*args)
        return str(refused.exception)

    def test_the_shipped_bytes_give_the_shipped_table_and_pool(self):
        self.assertEqual(wording._riddles_from_bytes((self.SHIPPED / "riddles.json").read_bytes()), shipped_table())
        self.assertEqual(builder._names_from_bytes((self.SHIPPED / "names.json").read_bytes()), builder.load_names())

    def test_a_refusal_is_told_as_the_file_named(self):
        for read, default in ((wording._riddles_from_bytes, "riddles.json"), (builder._names_from_bytes, "names.json")):
            with self.subTest(read.__name__):
                self.assertTrue(self.refusal(read, b"{", "mine.json").startswith("mine.json: Expecting"))
                self.assertTrue(self.refusal(read, b"[]").startswith(default + ": "))
                self.assertTrue(self.refusal(read, b"\xff", "mine.json").startswith("mine.json: 'utf-8' codec can't decode byte 0xff"))
                self.assertTrue(self.refusal(read, b"[" * 100000 + b"]" * 100000, "deep.json").startswith("deep.json: "))

    def test_line_ends_are_read_as_a_file_s_are(self):
        # "\r\n" and a lone "\r" are line ends, as when a file is opened as text: the line a refusal names is the same
        for ends in (b"\r\n", b"\r", b"\n"):
            with self.subTest(ends=ends):
                said = self.refusal(wording._riddles_from_bytes, b"{" + ends + b'"Amos": [' + ends, "t.json")
                self.assertTrue(said.startswith("t.json: Expecting value: line 3 column 1"), said)
                said = self.refusal(builder._names_from_bytes, b"{" + ends + b'"names": [' + ends, "p.json")
                self.assertTrue(said.startswith("p.json: Expecting value: line 3 column 1"), said)

    def compared(self, read, data):
        """How many times reading `data` compares two keys of its objects as text, and the refusal it gives.

        Each key is handed on as text that counts its comparisons, so the count is the same on every run and machine:
        a check that looks through every key for each key compares about n * n / 2 times, one that counts them once
        a few times n."""
        calls = [0]

        class Counted(str):
            __hash__ = str.__hash__

            def __eq__(self, other):
                calls[0] += 1
                return str.__eq__(self, other)

        loads = json.loads

        def counted(text, object_pairs_hook):
            return loads(text, object_pairs_hook=lambda pairs: object_pairs_hook([(Counted(k), v) for k, v in pairs]))
        with mock.patch.object(json, "loads", counted):
            said = self.refusal(read, data)
        return calls[0], said

    def test_keys_are_counted_in_one_pass(self):
        n = 400
        many = b", ".join(b'"N%d": []' % at for at in range(n))
        # a table of n names, none twice: each name is looked for among the others once, not n times
        calls, said = self.compared(wording._riddles_from_bytes, b"{" + many + b"}")
        self.assertLess(calls, 20 * n, said[:80])      # n * n / 2 is 80000
        # one riddle written with n keys, one of them twice
        calls, said = self.compared(wording._riddles_from_bytes, b'{"Amos": [{' + many + b', "N7": 0}]}')
        self.assertLess(calls, 20 * n, said[:80])      # n * n / 2 is 80000
        self.assertIn("N7", said)
        # a pool of n keys, "names" among them twice
        calls, said = self.compared(builder._names_from_bytes, b'{"names": [], ' + many + b', "names": []}')
        self.assertLess(calls, 20 * n, said[:80])      # n * n / 2 is 80000
        self.assertEqual(said, 'names.json: "names" is written more than once')

    def test_what_is_not_bytes_is_refused(self):
        self.assertEqual(self.refusal(wording._riddles_from_bytes, "{}"), "a riddle table must be bytes, got str")
        self.assertEqual(self.refusal(builder._names_from_bytes, None), "a name pool must be bytes, got NoneType")
        self.assertEqual(self.refusal(builder._names_from_bytes, '{"names": []}'), "a name pool must be bytes, got str")
        self.assertEqual(builder._names_from_bytes(bytearray(b'{"names": ["Ann"]}')), ("Ann",))


class Boards(unittest.TestCase):
    """A board is equal to another with the same names in the same order and the same shape."""

    def test_a_board_is_its_names_and_shape(self):
        names = ["Ann", "Bob", "Cal", "Dee"]
        board = engine.Board(names, (1, 1, 1, 4))
        same = engine.Board(tuple(names), (1, 1, 1, 4))
        self.assertEqual(board, same)
        self.assertEqual(hash(board), hash(same))
        self.assertEqual(len({board, same}), 1)
        self.assertNotEqual(board, engine.Board(names[::-1], (1, 1, 1, 4)))
        self.assertNotEqual(board, engine.Board(names, (1, 1, 2, 2)))
        self.assertNotEqual(board, engine.Board(["Ann", "Bob", "Cal", "Eve"], (1, 1, 1, 4)))
        self.assertNotEqual(board, tuple(names))
        self.assertNotEqual(board, None)
        self.assertFalse(board == (tuple(names), (1, 1, 1, 4)))


class BuildBoard(unittest.TestCase):
    """build_board: a chapter's board around six people named by riddle, and its killer (#10)."""

    def refused(self, start, *args, **kwargs):
        args = args or (shipped_table(), 1)
        with self.assertRaises(ValueError, msg=(args[1:], kwargs)) as refused:
            builder.build_board(*args, **kwargs)
        message = str(refused.exception)
        self.assertTrue(message.startswith(start), f"{message!r} should start {start!r}")
        return message

    def test_a_chapter_holds_every_part(self):
        self.assertEqual(builder.CHAPTER_SHAPE, (2, 2, 12, 4))
        for seed in (1, 2, 3):
            setup = builder.build_board(shipped_table(), seed)
            self.assertIsInstance(setup, builder.Setup)
            self.assertIsInstance(setup.board, engine.Board)
            self.assertEqual((len(setup.board), setup.board.shape, setup.seed), (192, (2, 2, 12, 4), seed))
            self.assertIsInstance(setup.riddles, tuple)
            self.assertEqual(len(setup.riddles), 6)
            people = [name for name, _ in setup.riddles]
            self.assertEqual(people[:2], [setup.victim, setup.decoy])
            self.assertEqual(len(set(people)), 6)
            for name, chosen in setup.riddles:
                self.assertIn(name, setup.board.names)
                self.assertIn(chosen, shipped_table()[name])
                self.assertTrue(wording.counts_for(chosen, "US"))
                self.assertEqual(chosen.level, "easy")
            self.assertTrue(setup.riddles[0][1].victim)
            self.assertIn(setup.killer, setup.board.names)
            self.assertNotIn(setup.killer, people)
            for name in setup.board.names:
                self.assertIsNone(wording.name_problem(name), name)
                self.assertEqual(wording.fold(name), name)
            with self.assertRaises(AttributeError):         # a record, not to be changed
                setup.killer = "Ann"
        medium = builder.build_board(shipped_table(), 1, level="medium", extras=0, shape=(1, 1, 3, 3), place="GB")
        self.assertEqual((len(medium.riddles), len(medium.board)), (2, 9))
        for name, chosen in medium.riddles:
            self.assertIn(chosen.level, ("easy", "medium"))
            self.assertTrue(wording.counts_for(chosen, "GB"))

    def test_the_level_names_the_hardest_riddle_allowed(self):
        table = {"Ann": [riddle("an easy one")], "Bob": [riddle("a medium one", level="medium")],
                 "Cal": [riddle("a hard one", level="hard")], "Dee": [riddle("not for the US", places=("GB",))]}
        pool = ["Eve", "Fay", "Gus", "Ivy"]
        for level, people in (("easy", 1), ("medium", 2), ("hard", 3)):
            self.refused(f"the riddle table has {people} people for US at {level}, and a board needs 4",
                         table, 1, level=level, extras=2, names=pool, shape=(1, 1, 1, 8))
        setup = builder.build_board(table, 1, level="hard", extras=1, names=pool, shape=(1, 1, 1, 7))
        self.assertEqual({name for name, _ in setup.riddles}, {"Ann", "Bob", "Cal"})

    def test_the_same_seed_gives_the_same_board_on_every_python(self):
        first, again = builder.build_board(shipped_table(), 1), builder.build_board(shipped_table(), 1)
        self.assertEqual(as_tuple(first), as_tuple(again))
        self.assertEqual(first, again)
        self.assertEqual(hash(first.board), hash(again.board))
        self.assertNotEqual(first, builder.build_board(shipped_table(), 2))
        self.assertEqual(builder.build_board(shipped_table(), 0), builder.build_board(shipped_table(), 0))
        self.assertNotEqual(builder.build_board(shipped_table(), 0), first)
        self.assertEqual(digest(first), SEED_1)
        # the pool is put in order before the fill is drawn, so its order as given does not matter
        self.assertEqual(builder.build_board(shipped_table(), 1, names=list(reversed(builder.load_names()))), first)
        self.assertEqual(len({digest(builder.build_board(shipped_table(), seed)) for seed in range(1, 21)}), 20)

    def test_nothing_kept_off_and_no_near_twin_is_on_the_board(self):
        for seed in range(1, 51):
            setup = builder.build_board(shipped_table(), seed)
            people = [name for name, _ in setup.riddles]
            kept_off = {plain(name) for _, chosen in setup.riddles for name in chosen.keep_off}
            for name in setup.board.names:
                self.assertNotIn(plain(name), kept_off, (seed, name))
                for person in people:
                    if name != person:
                        self.assertFalse(builder.near_twins(name, person), (seed, name, person))

    def test_the_draw_skips_whoever_clashes(self):
        # Ann and Anna are near-twins; Cal's riddle keeps off Dee; Eve is kept off by Bob's riddle
        table = {"Ann": [riddle("one")], "Anna": [riddle("two")], "Bob": [riddle("three", keep_off=("Eve",))],
                 "Cal": [riddle("four", keep_off=("Dee",))], "Dee": [riddle("five")], "Eve": [riddle("six")],
                 "Fred": [riddle("seven")], "Gail": [riddle("eight")]}
        pool = ["Hal", "Ivy", "Jan", "Kim", "Lou", "Max", "Ned", "Ola"]
        for seed in range(1, 41):
            setup = builder.build_board(table, seed, extras=2, names=pool, shape=(1, 1, 2, 4))
            people = {name for name, _ in setup.riddles}
            self.assertEqual(len(people), 4, seed)
            self.assertFalse({"Ann", "Anna"} <= people, seed)
            self.assertFalse({"Cal", "Dee"} <= people, seed)
            self.assertFalse({"Bob", "Eve"} <= people, seed)
            self.assertNotIn(setup.killer, people, seed)
        clash = {"Ann": [riddle("one")], "Anna": [riddle("two")], "Anne": [riddle("three")], "Bob": [riddle("four")]}
        self.refused("seed 1's draw found only 2 of the 3 people needed from the riddle table for US at easy who can share "
                     "a board; the draw does not search, so another seed may build one, or none may", clash, 1, extras=1,
                     names=pool, shape=(1, 1, 2, 4))
        # the draw does not search: where Ann is drawn before two others, she keeps Bob and Cal off and the draw falls short
        greedy = {"Ann": [riddle("one", keep_off=("Bob", "Cal"))], "Bob": [riddle("two")], "Cal": [riddle("three")],
                  "Dee": [riddle("four")]}
        built, short = [], []
        for seed in range(0, 30):
            try:
                built.append(builder.build_board(greedy, seed, extras=1, names=pool, shape=(1, 1, 2, 4)))
            except ValueError as refused:
                self.assertEqual(str(refused), f"seed {seed}'s draw found only 2 of the 3 people needed from the riddle table "
                                               "for US at easy who can share a board; the draw does not search, so another "
                                               "seed may build one, or none may")
                short.append(seed)
        self.assertTrue(built and short, (len(built), short))
        for setup in built:
            self.assertEqual({name for name, _ in setup.riddles}, {"Bob", "Cal", "Dee"})

    def test_an_excluded_name_keeps_no_riddle_off(self):
        # an excluded name is off the board anyway, so a riddle that keeps it off costs nothing; only names supplied to be
        # on the board (include, killer) drop a riddle that keeps them off
        table = {"Ann": [riddle("one", keep_off=("Bart",))], "Bob": [riddle("two")], "Cal": [riddle("three")]}
        pool = ["Bart", "Eve", "Fay", "Gus", "Ivy"]
        for seed in range(1, 11):
            setup = builder.build_board(table, seed, extras=1, exclude=["Bart"], names=pool, shape=(1, 1, 1, 4))
            self.assertEqual({name for name, _ in setup.riddles}, {"Ann", "Bob", "Cal"}, seed)
            self.assertNotIn("Bart", setup.board.names)
        # nor is a person dropped for being a near-twin of an excluded name
        table["Bert"] = table.pop("Cal")
        setup = builder.build_board(table, 1, extras=1, exclude=["Bart"], names=pool, shape=(1, 1, 1, 4))
        self.assertEqual({name for name, _ in setup.riddles}, {"Ann", "Bob", "Bert"})
        for supplied in ({"include": ["Bart"]}, {"killer": "Bart"}):
            self.refused("the riddle table has 2 people for US at easy, and a board needs 3",
                         {"Ann": [riddle("one", keep_off=("Bart",))], "Bob": [riddle("two")], "Cal": [riddle("three")]},
                         1, extras=1, names=pool, shape=(1, 1, 1, 4), **supplied)

    def test_supplied_names_are_on_the_board_and_win(self):
        setup = builder.build_board(shipped_table(), 1, include=["Zo\u00eb", "Maxwell"])
        people = [name for name, _ in setup.riddles]
        for name in ("Zoe", "Maxwell"):
            self.assertIn(name, setup.board.names)
            self.assertNotIn(name, people)
        self.assertNotIn("Zo\u00eb", setup.board.names)
        # a person whose only riddle keeps off a supplied name is never drawn, nor a near-twin of one, nor one supplied
        table = {"Ann": [riddle("one", keep_off=("Maxwell",))], "Maxwel": [riddle("two")], "Homer": [riddle("three")],
                 "Bob": [riddle("four")], "Cal": [riddle("five")], "Dee": [riddle("six", keep_off=("Homer",)), riddle("seven")]}
        pool = ["Eve", "Fay", "Gus", "Hal", "Ivy", "Jan", "Kim", "Lou"]
        for seed in range(1, 21):
            for supplied in ({"include": ["Maxwell", "Homer"]}, {"include": ["Homer"], "killer": "Maxwell"}):
                setup = builder.build_board(table, seed, extras=1, names=pool, shape=(1, 1, 2, 4), **supplied)
                self.assertEqual({name for name, _ in setup.riddles}, {"Bob", "Cal", "Dee"}, (seed, supplied))
                self.assertEqual(dict(setup.riddles)["Dee"], riddle("seven"))
                self.assertIn("Maxwell", setup.board.names)
        self.assertEqual(builder.build_board(shipped_table(), 1, killer="Maxwell").killer, "Maxwell")
        self.assertEqual(builder.build_board(shipped_table(), 1, killer="Zo\u00eb").killer, "Zoe")
        for seed in range(1, 21):
            self.assertTrue(builder.build_board(shipped_table(), seed, killer_initial="Q").killer.startswith("Q"), seed)
            self.assertTrue(builder.build_board(shipped_table(), seed, killer_initial="z").killer.startswith("Z"), seed)
            self.assertNotIn("Homer", builder.build_board(shipped_table(), seed, exclude=["Homer"]).board.names, seed)
            self.assertNotIn("Zoe", builder.build_board(shipped_table(), seed, exclude=["Zo\u00eb"]).board.names, seed)
        # with every ordinary place taken by a supplied name, the killer comes from them
        full = builder.build_board(table, 1, extras=1, names=pool + ["Quinn"], shape=(1, 1, 1, 4), include=["Quentin"],
                                   killer_initial="Q")
        self.assertEqual(full.killer, "Quentin")
        self.refused("killer_initial: no name starting with Q can go on this board",
                     table, 1, extras=1, names=pool, shape=(1, 1, 2, 4), killer_initial="Q")

    def test_wrong_input_is_refused(self):
        for seed in (True, "1", 1.5, None):
            self.refused(f"seed must be a whole number 0 or more, got {type(seed).__name__}", shipped_table(), seed)
        for seed in (-1, -2):           # Random(-1) is Random(1): a negative seed would give its positive's board
            self.refused(f"seed must be a whole number 0 or more, got {seed}", shipped_table(), seed)
        self.refused("shape must be four positive whole numbers", shape=(2, 2, 12))
        self.refused("shape (1, 1, 1, 1) holds 1 name, but the board needs at least 7: 6 named by riddle and 1 more",
                     shape=(1, 1, 1, 1))
        self.refused("shape (1, 1, 1, 6) holds 6 names, but the board needs at least 7", shape=(1, 1, 1, 6))
        builder.build_board(shipped_table(), 1, shape=(1, 1, 1, 7))
        self.refused("shape (1, 1, 1, 8) holds 8 names, but the board needs at least 9: 6 named by riddle and 3 more",
                     shape=(1, 1, 1, 8), include=["Ann", "Bob"], killer="Cal")
        builder.build_board(shipped_table(), 1, shape=(1, 1, 1, 8), include=["Ann", "Bob"], killer="Bob")
        builder.build_board(shipped_table(), 1, shape=(1, 1, 1, 9), include=["Ann", "Bob"], killer="Cal")
        self.refused("place: 'FR' is not a known place or group", place="FR")
        self.refused("place: 'UK' is not a code; write 'GB'", place="UK")
        self.refused("place must be text, got list", place=["US"])
        self.refused("level must be 'easy', 'medium' or 'hard', got 'tricky'", level="tricky")
        self.refused("level must be 'easy', 'medium' or 'hard', got int", level=1)
        for what in ("include", "exclude"):
            self.refused(f"{what} must be a list of names, got str", **{what: "Zoe"})
            self.refused(f"{what}: names must be text, got int", **{what: ["Ann", 5]})
            self.refused(f"{what}: 'zoe' {wording.name_problem('zoe')}", **{what: ["Ann", "zoe"]})
            self.refused(f"{what}: 'Zoe Smith' {wording.name_problem('Zoe Smith')}", **{what: ("Zoe Smith",)})
            self.refused(f"{what}: 'Zo\u00eb' is given twice in plain letters", **{what: ["Zoe", "Zo\u00eb"]})
        self.refused("'Zoe' is both included and excluded", include=["Zo\u00eb"], exclude=["Ann", "Zoe"])
        self.refused("killer must be a name or None, got int", killer=5)
        self.refused(f"killer: 'zoe' {wording.name_problem('zoe')}", killer="zoe")
        self.refused("killer: 'Maxwell' is also excluded", killer="Maxwell", exclude=["Maxwell"])
        self.refused("killer and killer_initial cannot both be given", killer="Maxwell", killer_initial="M")
        for initial in ("", "MM", "1", "\u00c9", " "):
            self.refused(f"killer_initial must be one letter A to Z, got {initial!r}", killer_initial=initial)
        self.refused("killer_initial must be one letter A to Z, got int", killer_initial=7)
        for extras in (-1, True, 1.0):
            self.refused("extras must be a whole number 0 or more, got", extras=extras)
        self.refused("names must be a list of names, got str", names="Ann")
        self.refused(f"names: 'zoe' {wording.name_problem('zoe')}", names=["Ann", "zoe"])
        self.refused("names: 'Ann' is listed twice in plain letters", names=["Ann", "Ann"])
        self.refused("names: names in the pool must be text, got int", names=["Ann", 5])
        self.refused("the riddle table must map names to lists of wording.Riddle, got list", [], 1)
        self.refused("names in the riddle table must be text, got int", {5: [riddle("one")]}, 1)
        self.refused(f"the riddle table: 'zoe' {wording.name_problem('zoe')}", {"zoe": [riddle("one")]}, 1)

    def test_a_short_pool_or_table_is_refused(self):
        ten = ["Eve", "Fay", "Gus", "Hal", "Ivy", "Pat", "Kim", "Lou", "Ned", "Ola"]
        self.refused("the name pool has 10 names left for 186 places", names=ten)
        # what is taken from the pool: supplied names, excluded names, and near-twins of the people named by riddle
        self.refused("the name pool has 6 names left for 184 places", names=ten + ["Maxwell"],
                     include=["Maxwell", "Zoe"], exclude=["Eve", "Fay", "Gus", "Hal"])
        table = {"Ann": [riddle("one", keep_off=("Eve",))], "Bob": [riddle("two")]}
        self.refused("the name pool has 7 names left for 8 places", table, 1, extras=0, names=ten + ["Anna"],
                     shape=(1, 1, 1, 11), exclude=["Fay"], include=["Gus"])
        setup = builder.build_board(table, 1, extras=0, names=ten + ["Anna"], shape=(1, 1, 1, 10), exclude=["Fay"])
        self.assertEqual(set(setup.board.names), {"Ann", "Bob"} | set(ten) - {"Eve", "Fay"})
        two = {"Ann": [riddle("one")], "Bob": [riddle("two")]}
        self.refused("the riddle table has 2 people for US at easy, and a board needs 6", two, 1)
        self.refused("the riddle table has 0 people for US at easy, and a board needs 6", {}, 1)
        no_victim = {name: [riddle("one", victim=False)] for name in ("Ann", "Bob", "Cal", "Dee", "Eve", "Fay")}
        self.refused("the riddle table has no riddle for US at easy that may name a victim", no_victim, 1)
        no_victim["Gus"] = [riddle("two", victim=False), riddle("three")]
        for seed in range(1, 11):          # and the victim's riddle is the one that may name a victim
            self.assertEqual(builder.build_board(no_victim, seed).riddles[0], ("Gus", riddle("three")), seed)

    def test_the_arrested_person_is_drawn_among_riddles_that_may_name_them(self):
        # Gus alone may be arrested, and only by his second riddle; he may not be the victim, so he is the arrested
        # person on every seed. Everyone else is marked never the arrested person, and is still drawn: as the victim,
        # and among the people the clues are about
        table = {name: [riddle(f"the {name} one", arrested=False)] for name in ("Ann", "Bob", "Cal", "Dee", "Eve", "Fay")}
        table["Gus"] = [riddle("two", victim=False, arrested=False), riddle("three", victim=False)]
        victims, others = set(), set()
        for seed in range(1, 21):
            setup = builder.build_board(table, seed)
            self.assertEqual(setup.riddles[1], ("Gus", riddle("three", victim=False)), seed)
            self.assertEqual(setup.decoy, "Gus", seed)
            self.assertFalse(setup.riddles[0][1].arrested, seed)
            victims.add(setup.victim)
            others |= {name for name, chosen in setup.riddles[2:] if not chosen.arrested}
        self.assertEqual(len(victims), 6)       # every one of the six marked people is the victim on some seed
        self.assertEqual(len(others), 6)        # and is among the people the clues are about on some seed
        # Gus's first riddle may name the victim but not the arrested person: when he is arrested, it is by his second.
        # When he is drawn as the victim, no one is left who may be arrested, and the draw falls short
        table["Gus"] = [riddle("two", arrested=False), riddle("three", victim=False)]
        arrested, short = 0, 0
        for seed in range(1, 41):
            try:
                setup = builder.build_board(table, seed)
            except ValueError as refused:
                self.assertTrue(str(refused).startswith(f"seed {seed}'s draw found only 1 of the 6 people"), seed)
                short += 1
                continue
            self.assertEqual(setup.riddles[1], ("Gus", riddle("three", victim=False)), seed)
            arrested += 1
        self.assertTrue(arrested >= 20 and short, (arrested, short))
        # a table with no mark draws as it did before the mark: whoever comes first after the victim is arrested
        plain_table = {name: [riddle(f"the {name} one")] for name in ("Ann", "Bob", "Cal", "Dee", "Eve", "Fay", "Gus")}
        self.assertEqual({builder.build_board(plain_table, seed).decoy for seed in range(1, 31)},
                         {"Ann", "Bob", "Cal", "Dee", "Eve", "Fay", "Gus"})

    def test_a_table_with_no_riddle_that_may_name_the_arrested_person_is_refused(self):
        never = {name: [riddle(f"the {name} one", arrested=False)] for name in ("Ann", "Bob", "Cal", "Dee", "Eve", "Fay")}
        none = "the riddle table has no riddle for US at easy that may name the arrested person"
        self.assertEqual(self.refused(none, never, 1), none)
        # a riddle that may name the arrested person, but for a place or a level not asked for, is no help
        never["Gus"] = [riddle("seven", places=("GB",)), riddle("eight", level="medium")]
        self.assertEqual(self.refused(none, never, 1), none)
        self.assertEqual(builder.build_board(never, 1, place="GB").decoy, "Gus")
        self.assertEqual(builder.build_board(never, 1, level="medium").decoy, "Gus")
        # one person alone may be arrested and is the only one who may be the victim: no seed can build
        never = {name: [riddle(f"the {name} one", victim=False, arrested=False)] for name in ("Ann", "Bob", "Cal", "Dee", "Eve")}
        never["Fay"] = [riddle("six")]
        only = none + " but those of 'Fay', who is the only one who may be the victim"
        self.assertEqual(self.refused(only, never, 1), only)
        never["Gus"] = [riddle("seven", victim=False)]
        for seed in range(1, 6):
            setup = builder.build_board(never, seed)
            self.assertEqual((setup.victim, setup.decoy), ("Fay", "Gus"), seed)
        # the one who may be arrested clashes with the only victim: the draw falls short, as a draw of clashing people
        # does, and the words do not promise that another seed will build, as here none can
        clash = {name: [riddle(f"the {name} one", victim=False, arrested=False)] for name in ("Bob", "Cal", "Dee", "Eve")}
        clash.update({"Ann": [riddle("one", arrested=False)], "Anna": [riddle("two", victim=False)]})
        for seed in range(1, 6):
            short = (f"seed {seed}'s draw found only 1 of the 6 people needed from the riddle table for US at easy who can "
                     "share a board; the draw does not search, so another seed may build one, or none may")
            self.assertEqual(self.refused(short, clash, seed), short)

    def test_the_people_passed_over_for_the_arrested_person_leave_the_draw(self):
        # Zed alone may be the victim; Kay, Lee and Mo may be arrested but keep Zed off, so each one the draw reaches
        # is passed over and leaves the draw, as before the list of those who may be arrested was kept from one draw
        # to the next. Drawn again among the extras they would be passed over again, but the draw would move
        table = {"Zed": [riddle("the one at the end")]}
        table.update({name: [riddle(f"the {name} one", victim=False, keep_off=("Zed",))] for name in ("Kay", "Lee", "Mo")})
        table.update({name: [riddle(f"the {name} one", victim=False)] for name in ("Ned", "Ola", "Pam", "Quy", "Ray", "Sue",
                                                                                     "Tom")})
        self.assertEqual([" ".join(name for name, _ in builder.build_board(table, seed).riddles[1:]) for seed in range(1, 9)],
                         ["Ray Ola Quy Tom Pam", "Sue Quy Pam Ola Ray", "Quy Tom Sue Pam Ola", "Tom Ray Pam Sue Quy",
                          "Ray Quy Tom Sue Ola", "Ola Pam Sue Ray Tom", "Quy Ola Ray Sue Tom", "Tom Quy Ola Pam Ray"])

    def test_the_draw_of_the_arrested_person_does_work_in_step_with_the_table(self):
        # Zed alone may be the victim, and each of the others may be arrested but keeps Zed off the board: the draw
        # passes over every one of them. Their riddles count each time a field of theirs is read. Four times the
        # people make about four times the reads; looking through the people left again on each pass would make
        # about sixteen times. Reads are counted, not time, so a slow or busy machine cannot fail the test
        class Counted(wording.Riddle):
            reads = 0

            def __getattribute__(self, field):
                if field in FIELDS:
                    Counted.reads += 1
                return super().__getattribute__(field)

        FIELDS = {"text", "places", "victim", "arrested", "level", "keep_off", "who"}
        names = ["A" + "".join(letters) for letters in itertools.product(string.ascii_lowercase, repeat=3)]
        short = ("seed 1's draw found only 1 of the 6 people needed from the riddle table for US at easy who can share a "
                 "board; the draw does not search, so another seed may build one, or none may")

        def reads(count):
            table = {"Zed": [riddle("the one at the end")]}
            table.update({name: [Counted(f"number {at}", victim=False, keep_off=("Zed",))]
                          for at, name in enumerate(names[:count])})
            Counted.reads = 0
            self.assertEqual(self.refused(short, table, 1), short)
            return Counted.reads

        small, large = reads(1000), reads(4000)
        self.assertGreater(small, 1000)         # every one of them is read
        self.assertLess(large, 5 * small, (small, large))


# The riddles of the shipped table that may never name the victim (#56), written out here and not read from the table,
# so a mark lost or added there fails a test
NEVER_THE_VICTIM = frozenset({
    ("Carrie", "Stephen King's prom queen"),
    ("Nancy", "the teenage detective Miss Drew"),
    ("Velma", "the member of Scooby-Doo's gang who keeps losing her glasses"),
    ("Harry", "the boy wizard with the lightning scar"),
    ("Dorothy", "the girl who followed the yellow brick road"),
    ("Alice", "the girl who fell down the rabbit hole"),
    ("Wendy", "the girl who flew to Neverland"),
    ("Peter", "the boy who never grew up"),
    ("Oliver", "the Dickens orphan who asked for more"),
    ("Juliet", "the girl on the balcony in Verona"),
    ("Luke", "the Skywalker who blew up the Death Star"),
    ("Leia", "the princess of Star Wars"),
    ("Kevin", "the boy left Home Alone"),
    ("Ferris", "the teenager who took a famous Day Off"),
    ("Marty", "the teenager who went Back to the Future"),
    ("Jack", "the artist who drew Rose on the Titanic"),
    ("Rose", "the Titanic passenger who promised she would never let go"),
    ("Bart", "Homer Simpson's son"),
    ("Lisa", "the Simpson who plays the saxophone"),
    ("Ariel", "Disney's Little Mermaid"),
    ("Peter", "Spider-Man's everyday first name"),
    ("Ernie", "Bert's roommate on Sesame Street"),
    ("Bert", "the Sesame Street character who loves pigeons"),
    ("Belle", "the Beauty who fell for the Beast"),
    ("Tom", "the cartoon cat who chases Jerry"),
    ("Jerry", "the cartoon mouse who always escapes Tom"),
    ("Kermit", "the frog who hosts The Muppet Show"),
    ("Rudolph", "the reindeer with the red nose"),
    ("Romeo", "Juliet's sweetheart"),
    ("Kurt", "the lead singer of Nirvana"),
    ("Vincent", "the painter of The Starry Night"),
    ("Michael", "the singer of Thriller"),
    ("Elvis", "the King of Rock and Roll"),
    ("Whitney", "the singer of I Will Always Love You in The Bodyguard"),
    ("Amelia", "the pilot who vanished over the Pacific in 1937"),
    ("Abraham", "the president on the US penny"),
    ("Freddie", "the lead singer of Queen"),
    ("Dolly", "the singer of Jolene"),
})


# The riddles of the shipped table that may never name the person the police arrest (#63), as the owner ruled: written
# out here for the same reason
NEVER_ARRESTED = frozenset({
    ("Rosa", "the woman who refused to give up her bus seat in Montgomery"),
    ("Michael", "the singer of Thriller"),
})


def never_arrested(table):
    """The (name, text) pairs of the riddles in `table` that may not name the arrested person."""
    return {(name, chosen.text) for name, riddles in table.items() for chosen in riddles if not chosen.arrested}


def never_the_victim(table):
    """The (name, text) pairs of the riddles in `table` that may not name the victim."""
    return {(name, chosen.text) for name, riddles in table.items() for chosen in riddles if not chosen.victim}


def saying_killer(table):
    """The (name, text) pairs of the riddles in `table` that hold the word "killer", in any letter case."""
    return {(name, chosen.text) for name, riddles in table.items() for chosen in riddles if "killer" in chosen.text.casefold()}


class ShippedMarks(unittest.TestCase):
    """The shipped table's marks: the riddles that may never name the victim (#56) or the arrested person (#63), and no
    riddle that says "killer".

    That a riddle marked so is never drawn as the victim's or the arrested person's, and that a table with no other
    riddle is refused, is held on tables made by hand by test_a_short_pool_or_table_is_refused and the two tests of the
    arrested person above, and on the shipped table by the band of made cases below."""

    def test_the_riddles_marked_never_the_victim_are_the_listed_ones(self):
        self.assertEqual(len(NEVER_THE_VICTIM), 38)
        self.assertEqual(never_the_victim(shipped_table()), NEVER_THE_VICTIM)
        everyone = {(name, chosen.text) for name, riddles in shipped_table().items() for chosen in riddles}
        self.assertEqual(len(everyone), 80)
        self.assertEqual(len(everyone - NEVER_THE_VICTIM), 42)

    def test_the_riddles_marked_never_arrested_are_the_listed_ones(self):
        self.assertEqual(len(NEVER_ARRESTED), 2)
        self.assertEqual(never_arrested(shipped_table()), NEVER_ARRESTED)
        # one of the two may never name the victim either, and the other may
        self.assertEqual(NEVER_ARRESTED & NEVER_THE_VICTIM, {("Michael", "the singer of Thriller")})

    def test_a_marked_riddle_holds_its_text_and_its_marks_and_nothing_more(self):
        written = json.loads((Path(builder.__file__).parent / "riddles.json").read_text(encoding="utf-8"))
        for name, riddles in written.items():
            for entry in riddles if not name.startswith("_") else ():
                if isinstance(entry, dict):
                    pair = (name, entry["riddle"])
                    marks = [("victim", False)] * (pair in NEVER_THE_VICTIM) + [("arrested", False)] * (pair in NEVER_ARRESTED)
                    self.assertTrue(marks, name)
                    # the marks in the order a riddle's fields are listed (wording.FIELDS)
                    self.assertEqual(list(entry.items()), [("riddle", entry["riddle"])] + marks, name)
                else:
                    self.assertIsInstance(entry, str, name)
                    self.assertNotIn((name, entry), NEVER_THE_VICTIM | NEVER_ARRESTED)

    def test_a_mark_is_found_on_any_riddle_and_only_there(self):
        table = {"Ann": [riddle("one"), riddle("two", victim=False)], "Bob": [riddle("three", victim=True)],
                 "Cal": [riddle("four", victim=False, level="hard")]}
        self.assertEqual(never_the_victim(table), {("Ann", "two"), ("Cal", "four")})
        self.assertEqual(never_the_victim({"Ann": [riddle("one")]}), set())
        # a riddle dropped from the list, or one more marked, is told apart from the shipped marks
        self.assertNotEqual(NEVER_THE_VICTIM - {("Dolly", "the singer of Jolene")}, never_the_victim(shipped_table()))
        table = {"Ann": [riddle("one"), riddle("two", arrested=False)], "Bob": [riddle("three", arrested=True, victim=False)],
                 "Cal": [riddle("four", arrested=False, victim=False)]}
        self.assertEqual(never_arrested(table), {("Ann", "two"), ("Cal", "four")})
        self.assertEqual(never_arrested({"Ann": [riddle("one", victim=False)]}), set())

    def test_no_made_case_names_a_marked_riddle_as_the_victim_or_the_arrested_person(self):
        # a band of seeds on a board of 48. Under mutmut, where every mutant of the package reaches this test, three of
        # them, found in 3 walks in all: 26 is the one of the band whose victim also has a riddle marked never the victim,
        # and 8 one whose victim has a riddle marked never the arrested person (#63 took seeds 2 and 4 out of the cut:
        # 4 now takes 6 walks, where it took 1)
        mixed, marked = [], []
        for seed in (3, 8, 26) if "MUTANT_UNDER_TEST" in os.environ else range(40):
            case = clues.make_case(shipped_table(), seed, shape=(1, 2, 6, 4))
            name, chosen = case.riddles[0]
            self.assertEqual(name, case.victim, seed)
            self.assertNotIn((name, chosen.text), NEVER_THE_VICTIM, seed)
            self.assertTrue(chosen.victim, seed)
            if not all(riddle.victim for riddle in shipped_table()[name]):
                mixed.append(seed)
            if not chosen.arrested:
                marked.append(seed)
            name, chosen = case.riddles[1]
            self.assertEqual(name, case.decoy, seed)
            self.assertNotIn((name, chosen.text), NEVER_ARRESTED, seed)
            self.assertTrue(chosen.arrested, seed)
        # one victim at least has a riddle marked never the victim as well, so the draw of the victim's riddle is held too;
        # and a riddle marked never the arrested person is still drawn as the victim's
        self.assertTrue(mixed)
        self.assertTrue(marked)

    def test_no_drawn_board_arrests_a_marked_riddle(self):
        # build_board alone, quick, over a band of seeds on a chapter's board. Under mutmut three of them: 12 arrests
        # the one person with a riddle of each mark, by the riddle that may name the arrested person; 140 draws a riddle
        # marked never the arrested person as the victim's; 2 draws one among the people the clues may be about
        mixed, victims, others = [], [], []
        for seed in (2, 12, 140) if "MUTANT_UNDER_TEST" in os.environ else range(150):
            setup = builder.build_board(shipped_table(), seed)
            name, chosen = setup.riddles[1]
            self.assertEqual(name, setup.decoy, seed)
            self.assertNotIn((name, chosen.text), NEVER_ARRESTED, seed)
            self.assertTrue(chosen.arrested, seed)
            if not all(riddle.arrested for riddle in shipped_table()[name]):
                mixed.append(seed)
            if not setup.riddles[0][1].arrested:
                victims.append(seed)
            if any(not chosen.arrested for _, chosen in setup.riddles[2:]):
                others.append(seed)
        self.assertIn(12, mixed)
        self.assertIn(140, victims)
        self.assertIn(2, others)

    def test_no_shipped_riddle_says_killer(self):
        self.assertEqual(saying_killer(shipped_table()), set())
        everyone = {(name, chosen.text) for name, riddles in shipped_table().items() for chosen in riddles}
        for reworded in (("Chucky", "the doll from Child's Play"), ("Michael", "the masked man from the Halloween movies"),
                         ("Jason", "the hockey-masked man of Friday the 13th")):
            self.assertIn(reworded, everyone)

    def test_the_word_killer_is_found_in_any_letter_case(self):
        table = {"Ann": [riddle("the KILLER doll"), riddle("the doll")], "Bob": [riddle("the Killers' singer")],
                 "Cal": [riddle("the skilled one")], "Dee": [riddle("a serial killer", victim=False)]}
        self.assertEqual(saying_killer(table), {("Ann", "the KILLER doll"), ("Bob", "the Killers' singer"),
                                                ("Dee", "a serial killer")})


# A riddle table and a name pool made by hand, for boards of twelve that take a thousandth of a second
TINY_TABLE = {name: [riddle(f"the one called number {at}")] for at, name in enumerate("Amos Bert Cora Dina Ezra Finn Gail Hugo".split())}
TINY_POOL = "Nell Otto Pia Quin Rosa Saul Tess Umar Vera Wade Xena Yuri Zane".split()
TINY_0_TO_4 = "43e11a053be20ec631ba027b8cac46ae96d5508994ebe2a805c85125cc24e24e"      # seeds 0 to 4's tiny boards: the SHA-256 of their digests, one a line


class ByHand(unittest.TestCase):
    """Small things made by hand: quick, so they are the first a fault meets."""

    def refused(self, message, *args, **options):
        with self.assertRaises(ValueError) as refused:
            builder.build_board(*args, **options)
        self.assertEqual(str(refused.exception), message)

    def test_a_tiny_board_is_the_same_on_every_python(self):
        boards = [builder.build_board(TINY_TABLE, seed, shape=(1, 1, 3, 4), names=TINY_POOL) for seed in range(5)]
        self.assertEqual(hashlib.sha256("\n".join(map(digest, boards)).encode()).hexdigest(), TINY_0_TO_4)

    def test_a_tiny_board_that_cannot_be_made_says_why(self):
        self.refused("killer_initial: no name starting with Q can go on this board", TINY_TABLE, 0, shape=(1, 1, 2, 5),
                     killer_initial="Q", names=["Nell", "Otto", "Pia", "Rosa"])
        self.refused("the name pool has 3 names left for 6 places", TINY_TABLE, 0, shape=(1, 1, 3, 4), names=TINY_POOL[:3])
        no_victim = {name: [riddle("x", victim=False)] for name in TINY_TABLE}
        self.refused("the riddle table has no riddle for US at easy that may name a victim", no_victim, 0, shape=(1, 1, 3, 4),
                     names=TINY_POOL)

    def test_extras_below_zero_is_told_as_the_number(self):
        for extras, got in ((-1, "-1"), (True, "bool"), (1.0, "float")):
            with self.assertRaises(ValueError) as refused:
                builder.build_board({}, 1, extras=extras)
            self.assertEqual(str(refused.exception), f"extras must be a whole number 0 or more, got {got}")

    def test_the_people_of_the_table_are_taken_in_the_order_of_their_plain_names(self):
        # \u00c9 sorts after Z as it is written, and before it in plain letters: the draw is the same either way
        pool = ["Ann", "Bob", "Cal"]
        for seed in range(8):
            accented = builder.build_board({"Zoe": [riddle("the last")], "\u00c9mile": [riddle("the first")]}, seed,
                                           names=pool, shape=(1, 1, 1, 4), extras=0)
            plain_ = builder.build_board({"Zoe": [riddle("the last")], "Emile": [riddle("the first")]}, seed,
                                         names=pool, shape=(1, 1, 1, 4), extras=0)
            self.assertEqual((accented.victim, accented.decoy), (plain_.victim, plain_.decoy), seed)

    def test_a_draw_is_below_its_count_whatever_random_gives(self):
        class Fixed:
            def __init__(self, value):
                self.value = value

            def random(self):
                return self.value
        for value, n, at in ((0.0, 3, 0), (0.5, 3, 1), (0.999, 3, 2), (1.0, 3, 2), (1.0, 1, 0)):
            self.assertEqual(builder._below(Fixed(value), n), at, (value, n))


if __name__ == "__main__":
    unittest.main(verbosity=2)
