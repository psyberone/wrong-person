"""The board builder and what it is built from: the name rule, the name pool and near-twins (#10).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import json
import tempfile
import unittest
from pathlib import Path

from wrong_person import builder, wording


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
