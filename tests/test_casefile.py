"""The saved case: a proved case as text the same on every Python, and text read back, strictly, into a proved case (#10, #9).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import dataclasses
import hashlib
import json
import time
import unittest

from wrong_person import casefile, clues, engine, wording
import per_mutant


@per_mutant.cache
def shipped_table():
    """The shipped riddle table, read when a test first asks and not when this file is imported."""
    return wording.load_riddles()


@per_mutant.cache
def saved_text(saved):
    """The saved text of a record, made the first time a test asks for it."""
    return casefile.save(saved)


# The options make_case takes when it is given none, as made_with holds them
DEFAULTS = (("clues", 5), ("riddles", (1, 2)), ("shape", (2, 2, 12, 4)), ("place", "US"), ("level", "easy"),
            ("include", ()), ("exclude", ()), ("killer", None), ("killer_initial", None))
# Digests for the files a case was made from: any SHA-256 will do here, as nothing in this file rebuilds a case
TABLES = (("riddles", "0123456789abcdef" * 4), ("names", "fedcba9876543210" * 4))

# A case made by hand on the engine's worked example board: Maxwell did it, Amber is the victim, Michael is arrested,
# and one clue is about Holly. Three clues and the note, one of them a riddle clue.
R = engine.Rule
SMALL = engine.Board("Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split(), (1, 2, 2, 3))
NOTE = R("name", "is", "Michael", False)
HAND_RULES = (R("line", "is", "Holly", False), R("name", "ends", "SLAY", True), R("next_to", "ends", "NIGHT", False), NOTE)
AMBER, MICHAEL, HOLLY = (wording.Riddle("the light between red and green"), wording.Riddle("the singer of Thriller"),
                         wording.Riddle("the plant that decks the halls", places=("US", "GB"), level="medium",
                                        keep_off=("Ivy",), who="the shrub"))
HAND_CASE = clues.Case(SMALL, HAND_RULES, "Maxwell", "Amber", "Michael",
                       (("Amber", AMBER), ("Michael", MICHAEL), ("Holly", HOLLY)), 0)
HAND_MADE = (("clues", 3), ("riddles", (1, 1)), ("shape", (1, 2, 2, 3)), ("place", "US"), ("level", "medium"),
             ("include", ("Ruth",)), ("exclude", ()), ("killer", None), ("killer_initial", "M"))
HAND = casefile.Saved(HAND_CASE, HAND_MADE, TABLES)


def edited(change):
    """The hand case's saved text with `change` made to it as JSON: a function that edits the object in place."""
    data = json.loads(casefile.save(HAND))
    change(data)
    return json.dumps(data, indent=1)


def proof_says(case):
    """What clues.prove says of a case, word for word."""
    try:
        clues.prove(case)
    except ValueError as error:
        return str(error)
    raise AssertionError("the case was proved")


class SavedText(unittest.TestCase):
    """save and load: the text, and the record it gives back."""

    @classmethod
    def setUpClass(cls):
        # The cases are made once, here; they are saved in each test's own body, so a fault in save fails a test and
        # does not stop the class
        cls.made = [casefile.Saved(clues.make_case(shipped_table(), seed), DEFAULTS, TABLES) for seed in range(5)]

    @property
    def texts(self):
        return [saved_text(saved) for saved in self.made]

    def test_a_count_of_riddle_clues_other_than_one_is_told_in_the_plural(self):
        # two riddle clues, inside DEFAULTS' 1 to 2. Seed 98 finds them in 7 walks; seed 0, used here until #56 marked 38
        # riddles never the victim, took 1646, and seed 72, used until #63 drew the arrested person only among riddles
        # that may name them, now takes 110; this test is reached by nearly every mutant of the saved case
        case = clues.make_case(shipped_table(), 98, riddles=(2, 2))
        data = json.loads(casefile.save(casefile.Saved(case, DEFAULTS, TABLES)))
        data["made_with"]["riddles"] = [7, 8]
        with self.assertRaises(ValueError) as refused:
            casefile.load(json.dumps(data, indent=1))
        self.assertEqual(str(refused.exception), "the case holds 2 riddle clues, outside made_with's 7 to 8")

    def test_load_gives_back_what_save_wrote(self):
        for saved, text in zip(self.made + [HAND], self.texts + [casefile.save(HAND)]):
            with self.subTest(seed=saved.case.seed):
                back = casefile.load(text)
                self.assertIsInstance(back, casefile.Saved)
                self.assertEqual(back, saved)
                self.assertEqual(casefile.save(back), text)
                self.assertEqual(casefile.load(text.encode("utf-8")), saved)          # UTF-8 bytes read the same
                self.assertEqual(casefile.load(bytearray(text, "utf-8")), saved)
        self.assertEqual(len(set(self.texts)), 5)
        with self.assertRaises(dataclasses.FrozenInstanceError):        # a record, not to be changed
            HAND.case = None

    def test_the_engine_still_reads_it(self):
        for saved, text in zip(self.made, self.texts):
            self.assertEqual(engine.case_from_json(text), (saved.case.board, list(saved.case.rules)))

    def test_the_text_is_laid_out_the_same_every_time(self):
        for text in self.texts + [casefile.save(HAND)]:
            data = json.loads(text)
            self.assertEqual(tuple(data), casefile.KEYS)
            self.assertEqual(tuple(data["made_with"]), casefile.OPTIONS)
            self.assertEqual(tuple(data["tables"]), casefile.TABLES)
            for name, riddle in data["riddles"]:
                self.assertEqual(tuple(riddle), casefile.MARKS)
            self.assertTrue(text.startswith('{\n "format": 2,\n "shape": [\n  '), text[:40])
            self.assertTrue(text.endswith("\n}\n"), text[-10:])
            self.assertFalse(text.endswith("\n\n"))
            self.assertTrue(text.isascii())
            self.assertEqual(text, json.dumps(data, indent=1) + "\n")
        self.assertEqual(casefile.KEYS, ("format", "shape", "names", "rules", "killer", "victim", "decoy", "riddles", "seed",
                                         "made_with", "tables"))
        self.assertEqual(casefile.OPTIONS, ("clues", "riddles", "shape", "place", "level", "include", "exclude", "killer",
                                            "killer_initial"))
        self.assertEqual((casefile.FORMAT, casefile.TABLES), (2, ("riddles", "names")))
        self.assertEqual(casefile.MARKS, ("text", "places", "victim", "arrested", "level", "keep_off", "who"))
        # every mark of a riddle is written, the ones left at their defaults too
        hand = json.loads(casefile.save(HAND))
        self.assertEqual(hand["riddles"][0], ["Amber", {"text": "the light between red and green", "places": None, "victim": True,
                                                        "arrested": True, "level": "easy", "keep_off": [], "who": None}])
        self.assertEqual(hand["riddles"][2][1], {"text": "the plant that decks the halls", "places": ["US", "GB"], "victim": True,
                                                 "arrested": True, "level": "medium", "keep_off": ["Ivy"], "who": "the shrub"})
        self.assertEqual(hand["made_with"], {"clues": 3, "riddles": [1, 1], "shape": [1, 2, 2, 3], "place": "US", "level": "medium",
                                             "include": ["Ruth"], "exclude": [], "killer": None, "killer_initial": "M"})

    def test_an_accent_is_written_as_an_escape_and_read_back(self):
        accented = casefile.Saved(dataclasses.replace(HAND_CASE, riddles=(
            ("Amber", wording.Riddle("the light between red and gr\u00fcn")), ("Michael", MICHAEL), ("Holly", HOLLY))), HAND_MADE, TABLES)
        text = casefile.save(accented)
        self.assertTrue(text.isascii())
        self.assertIn('"the light between red and gr\\u00fcn"', text)
        self.assertEqual(casefile.load(text), accented)
        self.assertEqual(casefile.load(text.encode("ascii")), accented)

    def test_a_riddle_marked_never_arrested_is_saved_with_its_mark_and_read_back(self):
        # the victim's and a clue's riddle may be marked so; the mark is written as false, and read back as it was
        marked = casefile.Saved(dataclasses.replace(HAND_CASE, riddles=(
            ("Amber", wording.Riddle(AMBER.text, arrested=False)), ("Michael", MICHAEL),
            ("Holly", dataclasses.replace(HOLLY, arrested=False, victim=False)))), HAND_MADE, TABLES)
        text = casefile.save(marked)
        data = json.loads(text)
        self.assertEqual([(riddle["victim"], riddle["arrested"]) for _, riddle in data["riddles"]],
                         [(True, False), (True, True), (False, False)])
        self.assertEqual(casefile.load(text), marked)
        # a saved arrested person's riddle marked so is refused by the proof, in its words
        data["riddles"][1][1]["arrested"] = False
        with self.assertRaises(ValueError) as refused:
            casefile.load(json.dumps(data, indent=1))
        self.assertEqual(str(refused.exception),
                         "the arrested person's riddle, for 'Michael', is not marked as one that may name the arrested person")


# Each way a saved text is refused: what is read, and the start of the message
def raw(text):
    return lambda: text


def change(edit):
    return lambda: edited(edit)


def set_to(*path_and_value):
    *path, value = path_and_value

    def edit(data):
        for key in path[:-1]:
            data = data[key]
        data[path[-1]] = value
    return edit


def drop(*path):
    def edit(data):
        for key in path[:-1]:
            data = data[key]
        del data[path[-1]]
    return edit


def twice(once):
    """The hand case's saved text with the first line holding `once` written a second time, just after it."""
    return lambda: casefile.save(HAND).replace(once, once + once, 1)


REFUSED = [
    ("not text", raw(5), "a saved case must be text or bytes, got int"),
    ("not UTF-8", raw(b'{"format": 1, "names": ["Zo\xeb"]}'), "a saved case must be UTF-8 text: 'utf-8' codec can't decode"),
    ("not JSON", raw('{"format": 1,'), "a saved case must be JSON: "),
    ("empty", raw(""), "a saved case must be JSON: Expecting value: line 1 column 1 (char 0)"),
    ("empty bytes", raw(b""), "a saved case must be JSON: Expecting value: line 1 column 1 (char 0)"),
    # nested too deeply: refused by load's own count, before JSON is parsed, so the same on every stack
    ("nested 100000 deep", raw("[" * 100000 + "]" * 100000), "a saved case may be nested at most 32 deep, and this is nested deeper"),
    ("nested 33 deep", raw("[" * 33 + "]" * 33), "a saved case may be nested at most 32 deep, and this is nested deeper"),
    ("nested 33 deep in objects", raw('{"a": ' * 33 + "1" + "}" * 33), "a saved case may be nested at most 32 deep"),
    ("nested 33 deep as bytes", raw(b"[" * 33 + b"]" * 33), "a saved case may be nested at most 32 deep"),
    ("nested 40 deep after a bracket closed", raw("[" * 20 + "]" + "[" * 20), "a saved case may be nested at most 32 deep"),
    ("nested 33 deep after 40 closed", raw("[]" * 40 + "[" * 33), "a saved case may be nested at most 32 deep"),
    ("an empty string, then nested 40 deep", raw('[""' + "[" * 40), "a saved case may be nested at most 32 deep"),
    ("a lone surrogate", raw('"\ud800"'), "a saved case must be a JSON object, got text"),
    ("two keys twice", raw('{"a": 1, "a": 2, "b": 1, "b": 2}'), "a saved case holds each key once in each object, got 'a' twice"),
    ("nested 32 deep", raw("[" * 32 + "]" * 32), "a saved case must be a JSON object, got a list"),
    ("forty lists side by side, two deep", raw("[" + "[], " * 40 + "{}]"), "a saved case must be a JSON object, got a list"),
    ("an escape in a string, then nested 33 deep", raw('["\\n", ' + "[" * 32 + "]" * 32 + "]"), "a saved case may be nested at most 32 deep"),
    ("nested 32 deep, and a string holding more", raw("[" * 31 + '"[[\\"[[[\\\\[["' + "]" * 31),
     "a saved case must be a JSON object, got a list"),
    ("not an object", raw("[1, 2]"), "a saved case must be a JSON object, got a list"),
    ("an unknown key", change(set_to("colour", "red")), "a saved case holds 'colour', which is not one of its parts"),
    ("a key twice at the top", twice('\n "seed": 0,'), "a saved case holds each key once in each object, got 'seed' twice"),
    ("a key twice in a riddle", twice('\n    "level": "easy",'), "a saved case holds each key once in each object, got 'level' twice"),
    ("a key twice in made_with", twice('\n  "place": "US",'), "a saved case holds each key once in each object, got 'place' twice"),
    ("format 0", change(set_to("format", 0)), "the case is saved in format 0, and only format 2 can be read"),
    # format 1, from before a riddle held its arrested mark (#63), is refused, not read as if every riddle may arrest
    ("format 1", change(set_to("format", 1)), "the case is saved in format 1, and only format 2 can be read"),
    ("format 3", change(set_to("format", 3)), "the case is saved in format 3, and only format 2 can be read"),
    ("format as text", change(set_to("format", "1")), "format must be a whole number, got text"),
    ("format as true", change(set_to("format", True)), "format must be a whole number, got true or false"),
    ("format as 1.0", change(set_to("format", 1.0)), "format must be a whole number, got a number with a point"),
    ("shape as text", change(set_to("shape", "1 2 2 3")), "shape must be a list of four whole numbers, got text"),
    ("shape of three", change(set_to("shape", [1, 2, 6])), "shape must be a list of four whole numbers, got a list of 3"),
    ("names as an object", change(set_to("names", {})), "names must be a list of names, got an object"),
    ("a name as a number", change(set_to("names", 0, 5)), "names must be a list of names, got a list holding a whole number"),
    ("rules as text", change(set_to("rules", "x")), "rules must be a list of rules, got text"),
    ("killer as a number", change(set_to("killer", 5)), "killer must be a name, got a whole number"),
    ("victim as null", change(set_to("victim", None)), "victim must be a name, got null"),
    ("decoy as a list", change(set_to("decoy", [])), "decoy must be a name, got a list"),
    ("riddles as an object", change(set_to("riddles", {})), "riddles must be a list of [name, riddle] pairs, got an object"),
    ("seed as text", change(set_to("seed", "0")), "seed must be a whole number, got text"),
    ("seed as false", change(set_to("seed", False)), "seed must be a whole number, got true or false"),
    ("made_with as a list", change(set_to("made_with", [])), "made_with must be an object, got a list"),
    ("tables as text", change(set_to("tables", "x")), "tables must be an object, got text"),
    ("a riddle that is not a pair", change(set_to("riddles", 0, ["Amber"])), "riddles must be a list of [name, riddle] pairs, got a list of 1 in it"),
    ("a riddle as text", change(set_to("riddles", 1, "the singer")), "riddles must be a list of [name, riddle] pairs, got text in it"),
    ("a riddle's name as a number", change(set_to("riddles", 0, 0, 5)), "the name of a riddle must be text, got a whole number"),
    ("a riddle's marks as text", change(set_to("riddles", 0, 1, "x")), "the riddle for 'Amber' must be an object, got text"),
    ("a riddle missing its text", change(drop("riddles", 0, 1, "text")), "the riddle for 'Amber' must hold 'text', and it does not"),
    ("a riddle missing a mark", change(drop("riddles", 2, 1, "who")), "the riddle for 'Holly' must hold 'who', and it does not"),
    ("a riddle missing its arrested mark", change(drop("riddles", 1, 1, "arrested")),
     "the riddle for 'Michael' must hold 'arrested', and it does not"),
    ("a riddle with an unknown mark", change(set_to("riddles", 1, 1, "colour", "red")),
     "the riddle for 'Michael' holds 'colour', which is not one of its parts"),
    ("a riddle's text as null", change(set_to("riddles", 0, 1, "text", None)), "the riddle for 'Amber': text must be text, got null"),
    ("a riddle's places as text", change(set_to("riddles", 0, 1, "places", "US")),
     "the riddle for 'Amber': places must be a list of codes or null, got text"),
    ("a riddle's victim mark as 1", change(set_to("riddles", 0, 1, "victim", 1)),
     "the riddle for 'Amber': victim must be true or false, got a whole number"),
    ("a riddle's arrested mark as 1", change(set_to("riddles", 0, 1, "arrested", 1)),
     "the riddle for 'Amber': arrested must be true or false, got a whole number"),
    ("a riddle's arrested mark as null", change(set_to("riddles", 1, 1, "arrested", None)),
     "the riddle for 'Michael': arrested must be true or false, got null"),
    ("a riddle's arrested mark as text", change(set_to("riddles", 2, 1, "arrested", "false")),
     "the riddle for 'Holly': arrested must be true or false, got text"),
    ("a riddle's level as null", change(set_to("riddles", 0, 1, "level", None)), "the riddle for 'Amber': level must be text, got null"),
    ("a riddle's kept-off names holding a number", change(set_to("riddles", 2, 1, "keep_off", [5])),
     "the riddle for 'Holly': keep_off must be a list of names, got a list holding a whole number"),
    ("a riddle's note as a number", change(set_to("riddles", 2, 1, "who", 5)), "the riddle for 'Holly': who must be text or null, got a whole number"),
    ("made_with missing an option", change(drop("made_with", "killer_initial")), "made_with must hold 'killer_initial', and it does not"),
    ("made_with with an unknown option", change(set_to("made_with", "names", [])), "made_with holds 'names', which is not one of its parts"),
    ("made_with's clues as text", change(set_to("made_with", "clues", "3")), "made_with: clues must be a whole number, got text"),
    ("made_with's quota of one", change(set_to("made_with", "riddles", [1])), "made_with: riddles must be a list of two whole numbers, got a list of 1"),
    ("made_with's shape as null", change(set_to("made_with", "shape", None)), "made_with: shape must be a list of four whole numbers, got null"),
    ("made_with's place as a number", change(set_to("made_with", "place", 1)), "made_with: place must be text, got a whole number"),
    ("made_with's level as a list", change(set_to("made_with", "level", [])), "made_with: level must be text, got a list"),
    ("made_with's include as text", change(set_to("made_with", "include", "Ruth")), "made_with: include must be a list of names, got text"),
    ("made_with's exclude holding null", change(set_to("made_with", "exclude", [None])), "made_with: exclude must be a list of names, got a list holding null"),
    ("made_with's killer as a list", change(set_to("made_with", "killer", ["Maxwell"])), "made_with: killer must be a name or null, got a list"),
    ("made_with's killer initial as true", change(set_to("made_with", "killer_initial", True)),
     "made_with: killer_initial must be a letter or null, got true or false"),
    ("tables missing the name pool", change(drop("tables", "names")), "tables must hold 'names', and it does not"),
    ("tables with an unknown file", change(set_to("tables", "pages", "0" * 64)), "tables holds 'pages', which is not one of its parts"),
    ("a digest in capitals", change(set_to("tables", "riddles", "AB" * 32)),
     "tables: riddles must be a SHA-256 digest, 64 hex digits in lower case, got text that is not one"),
    ("a digest too short", change(set_to("tables", "names", "ab" * 31)),
     "tables: names must be a SHA-256 digest, 64 hex digits in lower case, got text that is not one"),
    ("a digest as a number", change(set_to("tables", "names", 5)),
     "tables: names must be a SHA-256 digest, 64 hex digits in lower case, got a whole number"),
    ("a rule of three parts", change(set_to("rules", 0, ["line", "is", "Holly"])), "a saved rule is [scope, match, value, positive]"),
    ("a board that does not fit its shape", change(set_to("shape", [1, 2, 2, 4])), "shape (1, 2, 2, 4) needs 16 names, got 12"),
    ("made_with's clues not the case's", change(set_to("made_with", "clues", 5)), "made_with says 5 clues, and the case holds 3"),
    ("made_with's shape not the board's", change(set_to("made_with", "shape", [2, 2, 12, 4])),
     "made_with says the shape [2, 2, 12, 4], and the board's shape is [1, 2, 2, 3]"),
    ("riddle clues above the quota", change(set_to("made_with", "riddles", [2, 3])),
     "the case holds 1 riddle clue, outside made_with's 2 to 3"),
    ("riddle clues below the quota", change(set_to("made_with", "riddles", [0, 0])),
     "the case holds 1 riddle clue, outside made_with's 0 to 0"),
]
REFUSED += [(f"no {key}", change(drop(key)), f"a saved case must hold {key!r}, and it does not") for key in casefile.KEYS]
# Each list a saved case holds has a most, told before the proof, whose time grows with the board and the rules
OVER = [("names", set_to("names", ["Michael"] * 401), "names must be a list of names, got a list of 401", 400),
        ("rules", set_to("rules", [NOTE.to_list()] * 11), "rules must be a list of rules, got a list of 11", 10),
        ("riddles", set_to("riddles", [["Amber", {}]] * 12), "riddles must be a list of [name, riddle] pairs, got a list of 12", 11),
        ("include", set_to("made_with", "include", ["Ruth"] * 401), "made_with: include must be a list of names, got a list of 401", 400),
        ("exclude", set_to("made_with", "exclude", ["Ruth"] * 401), "made_with: exclude must be a list of names, got a list of 401", 400),
        ("keep_off", set_to("riddles", 2, 1, "keep_off", ["Ivy"] * 401),
         "the riddle for 'Holly': keep_off must be a list of names, got a list of 401", 400),
        ("places", set_to("riddles", 2, 1, "places", ["US"] * 401),
         "the riddle for 'Holly': places must be a list of codes or null, got a list of 401", 400)]
REFUSED += [(f"{key} over its most", change(edit), f"{says}, and a saved case holds at most {most}") for key, edit, says, most in OVER]


def between(first, last):
    """The rows of REFUSED from the one labelled `first` to the one labelled `last`, both kept."""
    labels = [label for label, _, _ in REFUSED]
    return REFUSED[labels.index(first):labels.index(last) + 1]


# REFUSED in parts, each read by a test of its own as well: quick tests, so a fault meets them first under mutmut
NESTED = [row for row in REFUSED if "nested" in row[0] or "side by side" in row[0]]
PARTS = {"text": [row for row in between("not text", "not an object") if row not in NESTED],
         "nested": NESTED,
         "parts": between("an unknown key", "tables as text"),
         "riddles": between("a riddle that is not a pair", "a riddle's note as a number"),
         "made_with and tables": between("made_with missing an option", "a digest as a number"),
         "held together": between("a rule of three parts", "riddle clues below the quota"),
         "missing or over": REFUSED[[label for label, _, _ in REFUSED].index("riddle clues below the quota") + 1:]}


class Refused(unittest.TestCase):
    """REFUSED, part by part."""

    def each(self, part):
        for label, text, start in PARTS[part]:
            with self.subTest(label):
                with self.assertRaises(ValueError) as refused:
                    casefile.load(text())
                self.assertTrue(str(refused.exception).startswith(start), str(refused.exception)[:300])

    def test_the_parts_are_the_whole(self):
        self.assertEqual(sorted(label for rows in PARTS.values() for label, _, _ in rows), sorted(label for label, _, _ in REFUSED))

    def test_text_that_is_not_a_saved_case(self):
        self.each("text")

    def test_text_nested_too_deeply(self):
        self.each("nested")

    def test_a_part_of_the_wrong_kind(self):
        self.each("parts")

    def test_a_riddle_of_the_wrong_kind(self):
        self.each("riddles")

    def test_made_with_or_tables_of_the_wrong_kind(self):
        self.each("made_with and tables")

    def test_a_case_that_does_not_hold_together(self):
        self.each("held together")

    def test_a_part_missing_or_a_list_over_its_most(self):
        self.each("missing or over")

    def test_a_key_twice_is_the_first_written_twice(self):
        with self.assertRaises(ValueError) as refused:
            casefile.load('{"a": 1, "b": 1, "a": 2, "b": 2}')
        self.assertEqual(str(refused.exception), "a saved case holds each key once in each object, got 'a' twice")


class Refusals(unittest.TestCase):
    """load refuses what is not a saved case of this format, naming what is wrong; and nothing unproved gets through."""

    def test_each_wrong_saved_text_is_refused(self):
        for label, text, start in REFUSED:
            with self.subTest(label):
                with self.assertRaises(ValueError) as refused:
                    casefile.load(text())
                self.assertTrue(str(refused.exception).startswith(start), str(refused.exception)[:300])
        # the edits above leave the rest as it was: the hand case's text, edited to what it was, reads back
        self.assertEqual(casefile.load(edited(set_to("seed", 0))), HAND)
        self.assertEqual(casefile.load(edited(set_to("made_with", "riddles", [1, 3]))).made_with[1], ("riddles", (1, 3)))

    def test_a_list_at_its_most_is_read_on(self):
        # One fewer than each row over its most: the list is read on, and what comes next says what is wrong, or nothing
        at_most = [set_to("names", ["Michael"] * 400), set_to("rules", [NOTE.to_list()] * 10), set_to("riddles", [["Amber", {}]] * 11),
                   set_to("made_with", "include", ["Ruth"] * 400), set_to("made_with", "exclude", ["Ruth"] * 400),
                   set_to("riddles", 2, 1, "keep_off", ["Ivy"] * 400), set_to("riddles", 2, 1, "places", ["US"] * 400)]
        for edit in at_most:
            with self.subTest(edit=edit):
                try:
                    casefile.load(edited(edit))
                except ValueError as error:
                    self.assertNotIn("a saved case holds at most", str(error))
        self.assertEqual((casefile.MOST_NAMES, casefile.MOST_RULES, casefile.MOST_RIDDLES), (400, 10, 11))

    def test_brackets_in_a_string_are_not_counted_as_nesting(self):
        text = "the light [[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[ {{{{{{{{{{{{{{{{{{{{{{{{{{{{{{{{{ \\\"[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[["
        edit = set_to("riddles", 0, 1, "text", text)
        self.assertEqual(casefile.load(edited(edit)).case.riddles[0], ("Amber", wording.Riddle(text)))

    def test_nesting_is_counted_in_one_pass(self):
        # The worst texts for a count that starts again at each quote: a string of escaped quotes that never ends, and
        # one of backslashes. 64 KiB of the first took 8.6 seconds when the count started again at each quote; read in
        # one pass, each takes milliseconds. The bound is far from both, so the test does not hang on the machine.
        size = 1 << 16
        for label, text in (("escaped quotes", b'"' + b'\\"' * (size // 2)), ("backslashes", b'"' + b"\\" * size),
                            ("escaped quotes, then brackets", b"[" * 32 + b'"' + b'\\"' * (size // 2))):
            with self.subTest(label):
                began = time.perf_counter()
                with self.assertRaises(ValueError) as refused:
                    casefile.load(text)
                self.assertLess(time.perf_counter() - began, 1.0)
                self.assertTrue(str(refused.exception).startswith("a saved case must be JSON: "), str(refused.exception)[:80])

    def test_keys_written_twice_are_found_in_one_pass(self):
        # An object of many keys: a count that looked through every key for each key took seconds here
        many = "{" + ", ".join(f'"k{at}": 0' for at in range(1 << 15)) + ', "k7": 1}'
        began = time.perf_counter()
        with self.assertRaises(ValueError) as refused:
            casefile.load(many)
        self.assertLess(time.perf_counter() - began, 1.0)
        self.assertEqual(str(refused.exception), "a saved case holds each key once in each object, got 'k7' twice")

    def test_a_name_must_be_spelled_as_on_the_board(self):
        # The proof matches names in capitals; the saved form is this package's own, so load holds each name to the
        # board's own spelling, and nothing that looks a name up can miss it
        for edit, says in ((set_to("killer", "maxwell"), "killer must be a name spelled as on the board, got 'maxwell'"),
                           (set_to("victim", "amber"), "victim must be a name spelled as on the board, got 'amber'"),
                           (set_to("decoy", "MICHAEL"), "decoy must be a name spelled as on the board, got 'MICHAEL'"),
                           (set_to("riddles", 0, 0, "amber"), "riddles: the name of riddle 1 must be a name spelled as on the board, got 'amber'"),
                           (set_to("riddles", 2, 0, "holly"), "riddles: the name of riddle 3 must be a name spelled as on the board, got 'holly'"),
                           (set_to("rules", 0, 2, "HOLLY"), "rules: the name in rule 1 must be a name spelled as on the board, got 'HOLLY'"),
                           (set_to("rules", 3, 2, "michael"), "rules: the name in rule 4 must be a name spelled as on the board, got 'michael'")):
            with self.subTest(says):
                with self.assertRaises(ValueError) as refused:
                    casefile.load(edited(edit))
                self.assertEqual(str(refused.exception), says)

    def test_what_a_message_quotes_is_cut_short(self):
        # What load quotes of the text it was given is cut to 60 characters, then "...", and a message passed on from
        # the engine or the proof is cut to 200, then "...": so a huge value never comes back whole
        long = "x" * 100000
        cut = "'" + "x" * 59 + "..."
        big = 10 ** 100
        rows = [(change(set_to(long, 1)), f"a saved case holds {cut}, which is not one of its parts"),
                (raw('{"' + long + '": 1, "' + long + '": 2}'), f"a saved case holds each key once in each object, got {cut} twice"),
                (change(set_to("riddles", 0, [long, "x"])), f"the riddle for {cut} must be an object, got text"),
                (change(set_to("riddles", 0, 1, long, 1)), "the riddle for 'Amber' holds " + cut + ", which is not one of its parts"),
                (change(set_to("format", big)), f"the case is saved in format {str(big)[:60]}..., and only format 2 can be read"),
                (change(set_to("made_with", "clues", big)), f"made_with says {str(big)[:60]}... clues, and the case holds 3"),
                (change(set_to("made_with", "shape", [big] * 4)), f"made_with says the shape {repr([big] * 4)[:60]}..., and the board's"),
                (change(set_to("made_with", "riddles", [big, big + 1])), f"the case holds 1 riddle clue, outside made_with's {str(big)[:60]}... to "
                                                                        f"{str(big + 1)[:60]}..."),
                (change(set_to("killer", "Z" + long)), "the killer, 'Z" + "x" * 150),
                (change(set_to("rules", 1, 2, "AB" * 50000)), "letter set "),
                (change(set_to("rules", 1, 2, list(range(100000)))), "value must be letters, got [0, 1, 2, ")]
        for text, start in rows:
            with self.subTest(start[:40]):
                with self.assertRaises(ValueError) as refused:
                    casefile.load(text())
                said = str(refused.exception)
                self.assertTrue(said.startswith(start), said[:300])
                self.assertLessEqual(len(said), 203)
                self.assertIn("...", said)

    def test_the_proof_has_the_last_word(self):
        swapped = list(SMALL.names)
        swapped[1], swapped[6] = "Linda", "Maxwell"         # Maxwell and Linda change places
        for label, edit, case in (
                ("a rule changed", set_to("rules", 1, 1, "begins"), dataclasses.replace(HAND_CASE, rules=(
                    HAND_RULES[0], R("name", "begins", "SLAY", True)) + HAND_RULES[2:])),
                ("two names swapped", set_to("names", swapped), dataclasses.replace(HAND_CASE, board=engine.Board(swapped, SMALL.shape))),
                ("the killer changed", set_to("killer", "Edith"), dataclasses.replace(HAND_CASE, killer="Edith")),
                ("the note moved off last", set_to("rules", [NOTE.to_list()] + [rule.to_list() for rule in HAND_RULES[:3]]),
                 dataclasses.replace(HAND_CASE, rules=(NOTE,) + HAND_RULES[:3])),
                ("a riddle holding its name", set_to("riddles", 2, 1, "text", "the plant Holly is named for"),
                 dataclasses.replace(HAND_CASE, riddles=HAND_CASE.riddles[:2] + (("Holly", wording.Riddle(
                     "the plant Holly is named for", places=("US", "GB"), level="medium", keep_off=("Ivy",), who="the shrub")),))),
                ("a seed below 0", set_to("seed", -1), dataclasses.replace(HAND_CASE, seed=-1))):
            with self.subTest(label):
                said = proof_says(case)
                with self.assertRaises(ValueError) as refused:
                    casefile.load(edited(edit))
                self.assertEqual(str(refused.exception), said)
                with self.assertRaises(ValueError) as refused:          # save will not write it either
                    casefile.save(casefile.Saved(case, HAND_MADE, TABLES))
                self.assertEqual(str(refused.exception), said)

    def test_a_saved_clue_an_own_name_decides_is_refused(self):
        # a file saved by hand, or by a version from before #52, whose clue next to a name containing A is met by the
        # killer's own name, Maxwell, as well: load refuses it in prove's words, and save will not write it
        rules = HAND_RULES[:2] + (R("next_to", "contains", "A", True), NOTE)
        words = "rule 3 is about who is next to the killer, and the killer's own name, 'Maxwell', fits it too"
        with self.assertRaises(ValueError) as refused:
            casefile.load(edited(set_to("rules", 2, ["next_to", "contains", "A", True])))
        self.assertEqual(str(refused.exception), words)
        with self.assertRaises(ValueError) as refused:
            casefile.save(casefile.Saved(dataclasses.replace(HAND_CASE, rules=rules), HAND_MADE, TABLES))
        self.assertEqual(str(refused.exception), words)

    def test_save_writes_only_a_record_laid_out_as_saved_says(self):
        def refused(start, **fields):
            with self.assertRaises(ValueError) as said:
                casefile.save(dataclasses.replace(HAND, **fields))
            self.assertTrue(str(said.exception).startswith(start), str(said.exception))

        laid_out = "the saved made_with must be a tuple of (key, value) pairs for clues, riddles, shape"
        refused(laid_out, made_with=list(HAND_MADE))
        refused(laid_out, made_with=HAND_MADE[:-1])
        refused(laid_out, made_with=HAND_MADE[1:2] + HAND_MADE[:1] + HAND_MADE[2:])
        refused(laid_out, made_with=HAND_MADE[:-1] + (("killer_initial", "M", "x"),))
        refused(laid_out, made_with=HAND_MADE[:-1] + (["killer_initial", "M"],))
        refused("the saved tables must be a tuple of (key, value) pairs for riddles, names, in that order", tables=TABLES[::-1])
        refused("the saved tables must be a tuple of (key, value) pairs", tables=dict(TABLES))
        refused("the saved case cannot be written as JSON: ", made_with=HAND_MADE[:5] + (("include", {"Ruth"}),) + HAND_MADE[6:])
        refused("the saved case cannot be written as JSON: ", made_with=(("clues", float("nan")),) + HAND_MADE[1:])
        # what reads back otherwise is refused: a list where a tuple belongs, in made_with, in tables, in a riddle
        refused("the saved made_with would not read back as it is", made_with=HAND_MADE[:5] + (("include", ["Ruth"]),) + HAND_MADE[6:])
        refused("the saved case would not read back as it is", case=dataclasses.replace(HAND_CASE, riddles=HAND_CASE.riddles[:2] + (
            ("Holly", dataclasses.replace(HOLLY, places=["US", "GB"])),)))
        # and what load refuses, save refuses in the same words
        refused("made_with says 4 clues, and the case holds 3", made_with=(("clues", 4),) + HAND_MADE[1:])
        refused("tables: names must be a SHA-256 digest", tables=(TABLES[0], ("names", "x")))

    def test_the_wrong_kind_is_refused(self):
        for call, value, message in ((casefile.save, 5, "saved must be a casefile.Saved, got int"),
                                     (casefile.save, HAND_CASE, "saved must be a casefile.Saved, got Case"),
                                     (casefile.load, 5, "a saved case must be text or bytes, got int"),
                                     (casefile.load, None, "a saved case must be text or bytes, got NoneType"),
                                     (casefile.load, ["{}"], "a saved case must be text or bytes, got list"),
                                     (casefile.digest, "text", "data to digest must be bytes, got str"),
                                     (casefile.digest, None, "data to digest must be bytes, got NoneType")):
            with self.subTest(call=call.__name__, value=value):
                with self.assertRaises(ValueError) as refused:
                    call(value)
                self.assertEqual(str(refused.exception), message)
        with self.assertRaises(ValueError) as refused:
            casefile.save(dataclasses.replace(HAND, case="a case"))
        self.assertEqual(str(refused.exception), "case must be a clues.Case, got str")


class Cut(unittest.TestCase):
    def test_text_as_long_as_the_most_is_kept_whole(self):
        self.assertEqual(casefile._cut("abc", 3), "abc")
        self.assertEqual(casefile._cut("abcd", 3), "abc...")


class Digest(unittest.TestCase):
    def test_a_digest_is_sha_256_in_lower_case_hex(self):
        self.assertEqual(casefile.digest(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        self.assertEqual(casefile.digest(b"abc"), hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(casefile.digest(bytearray(b"abc")), casefile.digest(b"abc"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
