"""The command: wrong-person case, check and show (#10, #9).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import contextlib
import dataclasses
import errno
import functools
import io
import json
import os
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import wrong_person
from wrong_person import casefile, cli, clues, wording

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = Path(wrong_person.__file__).resolve().parent
# The SHA-256 of `wrong-person case 1` with the shipped files: the same bytes on every Python (#10)
SEED_1 = "08818bfc7bded36e4aa5042e8c2a79f6469840722e1c60c2623fdd818ca00d17"
# The options make_case takes when it is given none, as made_with holds them
DEFAULTS = (("clues", 5), ("riddles", (1, 2)), ("shape", (2, 2, 12, 4)), ("place", "US"), ("level", "easy"),
            ("include", ()), ("exclude", ()), ("killer", None), ("killer_initial", None))
# A small riddle table, so each option's case is quick: six people anywhere at the easy level, three counted in the US
# only, and three at the medium level
SMALL_TABLE = {
    "Amos": ["the one who rings the bell"], "Bella": ["the one who rows the boat"], "Cyril": ["the one who bakes bread"],
    "Daisy": ["the one who mends nets"], "Edgar": ["the one who paints signs"], "Flora": ["the one who sells hats"],
    "Gideon": [{"riddle": "the one who drives a cab", "places": ["US"]}],
    "Hazel": [{"riddle": "the one who sorts mail", "places": ["US"]}],
    "Ivor": [{"riddle": "the one who fixes clocks", "places": ["US"]}],
    "Jasper": [{"riddle": "the one who tunes pianos", "level": "medium"}],
    "Kitty": [{"riddle": "the one who keeps bees", "level": "medium"}],
    "Lionel": [{"riddle": "the one who walks dogs", "level": "medium"}]}
US_ONLY, MEDIUM = {"Gideon", "Hazel", "Ivor"}, {"Jasper", "Kitty", "Lionel"}
SMALL_SHAPE = ("1", "2", "6", "4")
# What `wrong-person show` prints for case 1, made with the shipped files
SHEET_1 = "\n".join([
    ('The artist who drew Rose on the Titanic was found dead. Police have arrested the killer doll from '
     "Child's Play."),
    '',
    ('Every clue is true of the killer. A list of letters means any one of them. A name contains a letter '
     'wherever it appears, its capital first letter included. Clues about a line, page or chapter count '
     "the killer's own name too. Next to: immediately left or right on the same line. Near: touching in "
     'any direction, diagonals included, on the same page. Next to and near clues are about other names, '
     "never the killer's own."),
    '',
    'Clues',
    "1. There is a name containing M on the killer's line.",
    "2. The killer's name contains C, O or P.",
    '3. The killer is next to a name ending in N.',
    "4. The Friends character who asks 'How you doin'?' is not near the killer.",
    '5. The killer is not near any name containing S.',
    '6. The police arrested the wrong person.',
    '',
    'Chapter 1, page 1',
    'Wanda      Thelma     Ivy        Paul',
    'Quentin    Sally      Lauren     Elaine',
    'Ashley     Kimberly   Valerie    Adam',
    'Mary       Philip     Gail       David',
    'Whitney    Eugene     Gilbert    Peter',
    'Patricia   Trevor     Stanley    Olive',
    'Thomas     Anthony    Susan      Claire',
    'Bruce      Hector     Mildred    Dennis',
    'Rachel     Cecil      Julia      Una',
    'Harry      Megan      Caroline   Victor',
    'Beatrice   Ringo      Joey       Owen',
    'Edith      Ralph      Daniel     Anita',
    '',
    'Chapter 1, page 2',
    'Donald     Wendy      Sylvia     Marion',
    'Phoebe     Warren     Vincent    Henry',
    'Gwen       Richard    Evelyn     Hilda',
    'Clifford   Frederick  Colin      Elijah',
    'Gareth     Ryan       Leonard    Rebecca',
    'Bethany    Brenda     Sheila     Dylan',
    'Kevin      Ella       Pauline    Barbara',
    'Maxwell    Jeffrey    Graham     Arthur',
    'Douglas    Doris      Wesley     Sandra',
    'Constance  Bradley    Edward     Gary',
    'Nathan     Tracy      Agnes      Cynthia',
    'Brian      Simon      Emily      Sophia',
    '',
    'Chapter 2, page 1',
    'Nancy      Roger      Grace      Russell',
    'Gabriel    Leah       Stella     Sebastian',
    'Edgar      Pamela     Lillian    Gerald',
    'Patrick    Shirley    Miriam     Isaac',
    'Maureen    Kelly      Linda      Audrey',
    'Samuel     Ronald     Aidan      Emma',
    'Nigel      Malcolm    Penelope   Nicole',
    'Timothy    Adrian     Albert     Jasmine',
    'Clara      Wilfred    Kyle       Dale',
    'Terence    Katherine  Ivan       Lynn',
    'Matthew    Fiona      Alfred     Jack',
    'Abigail    Harold     Natalie    Luke',
    '',
    'Chapter 2, page 2',
    'Alan       Zoe        Lucas      Sharon',
    'Angela     Ursula     Teresa     George',
    'Camilla    Joyce      Maria      Marcus',
    'Karen      Blake      Sean       Harvey',
    'Robin      Helen      Gregory    Violet',
    'Jane       Chucky     Norman     Vanessa',
    'Ian        Zachary    Noah       Holly',
    'Walter     Neil       Jean       Heather',
    'Melissa    Andrea     Edmund     Beverly',
    'Gillian    Joseph     Reginald   Bridget',
    'Deborah    Martha     Winifred   Naomi',
    'Percy      Yvonne     Esther     Rosalind',
]) + "\n"


def run(argv):
    """main(argv) with what it writes caught -> (exit code, standard output, standard error)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


@functools.lru_cache(maxsize=None)
def ran(*argv):
    """run, once for each command line: the first test to ask pays for it."""
    return run(list(argv))


def shipped(name):
    """The bytes of one of the data files shipped in the package."""
    return (PACKAGE / name).read_bytes()


class Made(unittest.TestCase):
    """Files for the command to read, written once for the class in a folder of its own."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.where = Path(cls.folder.name)
        cls.table = cls.where / "small.json"
        cls.table.write_text(json.dumps(SMALL_TABLE), encoding="utf-8")
        cls.pool = cls.where / "pool.json"
        names = json.loads(shipped("names.json"))["names"][:80]
        cls.pool.write_text(json.dumps({"names": names}), encoding="utf-8")
        cls.pool_names = set(names)

    def write(self, name, text):
        """A saved case written to a file of the class's folder -> its path, as text."""
        path = self.where / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return str(path)

    def small(self, *options, seed="0"):
        """`case` on the small table and board, with these options -> the record read back from what it printed."""
        code, out, err = ran("case", seed, "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE, *options)
        self.assertEqual((code, err), (0, ""), options)
        return casefile.load(out)

    def refused(self, argv, code, start):
        """The command line is refused with `code` and one line on standard error that starts as given."""
        got, out, err = run(argv)
        self.assertEqual(got, code, (argv, err))
        self.assertEqual(out, "", argv)
        self.assertTrue(err.startswith("wrong-person: " + start), (argv, err))
        self.assertTrue(err.endswith("\n"), (argv, err))
        self.assertEqual(err.count("\n"), 1, (argv, err))
        self.assertNotIn("Traceback", err, argv)
        return err


class Case(Made):
    """`wrong-person case SEED` writes a proved case, read back and proved before it is written."""

    def test_it_writes_the_saved_case_of_make_case_with_the_shipped_files(self):
        code, out, err = ran("case", "1")
        self.assertEqual((code, err), (0, ""))
        tables = (("riddles", casefile.digest(shipped("riddles.json"))), ("names", casefile.digest(shipped("names.json"))))
        made = casefile.Saved(clues.make_case(wording.load_riddles(), 1), DEFAULTS, tables)
        self.assertEqual(out, casefile.save(made))
        self.assertEqual(casefile.load(out), made)

    def test_seed_1s_text_is_the_same_on_every_python(self):
        out = ran("case", "1")[1]
        self.assertEqual(casefile.digest(out.encode("ascii")), SEED_1)

    def test_main_with_nothing_reads_the_command_line(self):
        with mock.patch.object(sys, "argv", ["wrong-person", "case", "1"]):
            self.assertEqual(run(None), ran("case", "1"))

    def test_an_option_not_given_is_make_cases_own_default(self):
        made = dict(self.small().made_with)
        self.assertEqual(made, dict(DEFAULTS, shape=(1, 2, 6, 4)))
        self.assertEqual(self.small().tables[0], ("riddles", casefile.digest(self.table.read_bytes())))
        self.assertLessEqual({name for name, _ in self.small().case.riddles}, set(SMALL_TABLE))

    def test_clues(self):
        saved = self.small("--clues", "4")
        self.assertEqual(dict(saved.made_with)["clues"], 4)
        self.assertEqual(len(saved.case.rules), 5)

    def test_riddle_clues(self):
        saved = self.small("--riddle-clues", "2", "2")
        self.assertEqual(dict(saved.made_with)["riddles"], (2, 2))
        self.assertEqual(sum(rule.match == "is" for rule in saved.case.rules[:-1]), 2)

    def test_shape(self):
        code, out, err = ran("case", "0", "--riddle-table", str(self.table), "--shape", "1", "1", "6", "4")
        saved = casefile.load(out)
        self.assertEqual(dict(saved.made_with)["shape"], (1, 1, 6, 4))
        self.assertEqual(saved.case.board.shape, (1, 1, 6, 4))

    def test_place(self):
        self.assertTrue(US_ONLY & {name for name, _ in self.small().case.riddles})        # seed 0 uses one in the US
        saved = self.small("--place", "GB")
        self.assertEqual(dict(saved.made_with)["place"], "GB")
        self.assertFalse(US_ONLY & {name for name, _ in saved.case.riddles})

    def test_level(self):
        self.assertFalse(MEDIUM & {name for name, _ in self.small().case.riddles})
        saved = self.small("--level", "medium")
        self.assertEqual(dict(saved.made_with)["level"], "medium")
        self.assertTrue(MEDIUM & {name for name, _ in saved.case.riddles})

    def test_include_given_again(self):
        saved = self.small("--include", "Quentin", "--include", "Rosalind")
        self.assertEqual(dict(saved.made_with)["include"], ("Quentin", "Rosalind"))
        self.assertLessEqual({"Quentin", "Rosalind"}, set(saved.case.board.names))

    def test_exclude_given_again(self):
        first, second = [name for name in self.small().case.board.names if name not in SMALL_TABLE][:2]
        saved = self.small("--exclude", first, "--exclude", second)
        self.assertEqual(dict(saved.made_with)["exclude"], (first, second))
        self.assertFalse({first, second} & set(saved.case.board.names))

    def test_killer(self):
        saved = self.small("--killer", "Quentin")
        self.assertEqual(dict(saved.made_with)["killer"], "Quentin")
        self.assertEqual(saved.case.killer, "Quentin")

    def test_killer_initial(self):
        saved = self.small("--killer-initial", "Q")
        self.assertEqual(dict(saved.made_with)["killer_initial"], "Q")
        self.assertTrue(saved.case.killer.startswith("Q"), saved.case.killer)

    def test_name_pool(self):
        saved = self.small("--name-pool", str(self.pool))
        self.assertEqual(saved.tables, (("riddles", casefile.digest(self.table.read_bytes())),
                                        ("names", casefile.digest(self.pool.read_bytes()))))
        self.assertLessEqual(set(saved.case.board.names), self.pool_names | set(SMALL_TABLE))
        self.assertEqual(self.small().tables[1], ("names", casefile.digest(shipped("names.json"))))

    def test_nothing_is_written_that_did_not_read_back(self):
        out = self.where / "held.json"
        other = casefile.Saved(clues.make_case(wording.load_riddles(), 1), DEFAULTS, (("riddles", "0" * 64), ("names", "0" * 64)))
        for given, says in ((mock.Mock(side_effect=ValueError("held back")), "held back"),
                            (mock.Mock(return_value=other), "the saved text did not read back as the case that was made")):
            with mock.patch.object(casefile, "load", given):
                for argv in (["case", "1"], ["case", "1", "-o", str(out)]):
                    with self.subTest(argv=argv, says=says):
                        self.refused(argv, 1, says)
                        given.assert_called()
                        self.assertFalse(out.exists())

    def test_o_writes_a_new_file_and_prints_nothing(self):
        out = self.where / "new.json"
        self.assertEqual(run(["case", "1", "-o", str(out)]), (0, "", ""))
        self.assertEqual(out.read_bytes(), ran("case", "1")[1].encode("ascii"))

    def test_o_never_writes_over_what_is_there(self):
        there = self.where / "there.json"
        there.write_bytes(b"kept")
        self.refused(["case", "1", "-o", str(there)], 1, f"{there} is there already")
        self.assertEqual(there.read_bytes(), b"kept")
        self.refused(["case", "1", "-o", str(self.where)], 1, f"{self.where} is there already")
        self.refused(["case", "1", "-o", str(self.where / "none" / "c.json")], 1, f"cannot write {self.where / 'none'}")

    def test_a_write_that_fails_leaves_no_file(self):
        out = self.where / "full.json"

        class Full:
            def __init__(self, path, mode):
                self.file = open(path, mode)

            def __enter__(self):
                return self

            def __exit__(self, *raised):
                self.file.close()

            def write(self, data):
                self.file.write(data[:10])
                raise OSError(errno.ENOSPC, "No space left on device")

        with mock.patch.object(cli, "open", Full, create=True):
            self.refused(["case", "1", "-o", str(out)], 1, f"cannot write {out}: No space left on device; nothing was left there")
        self.assertFalse(out.exists())
        self.assertEqual([path.name for path in self.where.iterdir() if path.name.startswith(".wrong-person-")], [])

    def test_each_refusal_is_one_line(self):
        missing = str(self.where / "missing.json")
        broken = self.where / "broken.json"
        broken.write_text("{", encoding="utf-8")
        tiny = self.where / "tiny.json"
        tiny.write_text(json.dumps({"Amos": ["the one who rings the bell"]}), encoding="utf-8")
        rows = [
            ([], 2, "the following arguments are required"),
            (["solve"], 2, "argument command: invalid choice: 'solve'"),
            (["case"], 2, "the following arguments are required: SEED"),
            (["case", "-1"], 1, "seed must be a whole number 0 or more, got -1"),
            (["case", "007"], 2, "argument SEED: a whole number is written without a leading 0, got '007'"),
            (["case", "1e3"], 2, "argument SEED: must be a whole number, written in the digits 0 to 9, got '1e3'"),
            (["case", "\u0661"], 2, "argument SEED: must be a whole number, written in the digits 0 to 9, got '\u0661'"),
            (["case", "9" * 5000], 2, "argument SEED: must be at most 4300 digits long, got 5000"),
            (["case", "1", "--clues", "12"], 1, "clues must be a whole number from 3 to 9, got 12"),
            (["case", "1", "--clues", "x"], 2, "argument --clues: must be a whole number"),
            (["case", "1", "--clues", "1234567890"], 2, "argument --clues: must be at most 9 digits long, got 10"),
            (["case", "1", "--riddle-clues", "3"], 2, "argument --riddle-clues: expected 2 arguments"),
            (["case", "1", "--riddle-clues", "0", "1"], 1, "riddles must be a pair of whole numbers with 0 < low"),
            (["case", "1", "--shape", "1", "2"], 2, "argument --shape: expected 4 arguments"),
            (["case", "1", "--shape", "0", "1", "1", "1"], 1, "shape must be four positive whole numbers"),
            (["case", "1", "--place", "XX"], 1, "place: "),
            (["case", "1", "--place", "U\nS"], 1, "place: "),
            (["case", "1", "--level", "tricky"], 1, "level must be 'easy', 'medium' or 'hard', got 'tricky'"),
            (["case", "1", "--killer", "Q"], 1, "killer"),
            (["case", "1", "--killer", "Quentin", "--killer-initial", "Q"], 2,
             "argument --killer-initial: not allowed with argument --killer"),
            (["case", "1", "--riddle-table", missing], 1, f"cannot read {missing}: No such file or directory\n"),
            (["case", "1", "--riddle-table", str(self.where)], 1, f"cannot read {self.where}: "),
            (["case", "1", "--riddle-table", str(broken)], 1, "broken.json: "),
            (["case", "1", "--name-pool", missing], 1, f"cannot read {missing}: "),
            (["case", "1", "--name-pool", str(broken)], 1, "broken.json: "),
            (["case", "1", "--riddle-table", str(tiny)], 1, "the riddle table has 1 people for US at easy"),
        ]
        for argv, code, start in rows:
            with self.subTest(argv=argv[:6]):
                self.refused(argv, code, start)
        # No case found for the seed, with few tries, so it is quick
        with mock.patch.object(clues, "BOARDS", 2), mock.patch.object(clues, "WALKS", 1):
            self.refused(["case", "0", "--riddle-table", str(self.table), "--shape", "1", "1", "1", "7"], 1,
                         "seed 0: no case was found on 2 boards with 1 walks on each")

    def test_a_file_that_goes_away_between_two_reads_is_one_line(self):
        gone = OSError(errno.ENOENT, "No such file or directory", "small.json")
        with mock.patch.object(wording, "load_riddles", side_effect=gone):
            self.refused(["case", "0", "--riddle-table", str(self.table)], 1, "[Errno 2] No such file or directory: 'small.json'")

    def test_a_message_is_one_line_whatever_it_quotes(self):
        err = self.refused(["case", "1", "--riddle-table", str(self.where / "no\nsuch\x00")], 1, "cannot read ")
        self.assertIn("no\\nsuch\\x00", err)

    def test_help_is_printed_in_full(self):
        code, out, err = run(["--help"])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("usage: wrong-person "), out)

    def test_a_command_line_holding_other_than_text_is_refused(self):
        with self.assertRaises(ValueError) as refused:
            cli.main(["case", 1])
        self.assertEqual(str(refused.exception), "argv must be a list of text, got a list holding int")

    def test_the_package_run_as_a_program_runs_the_command(self):
        # runpy warns when the module it runs was imported before, as the test of every module's ways in imports it
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(sys.modules), mock.patch.object(sys, "argv", ["wrong_person", "case", "1"]),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as done):
            sys.modules.pop("wrong_person.__main__", None)
            runpy.run_module("wrong_person", run_name="__main__")
        self.assertEqual((done.exception.code, out.getvalue(), err.getvalue()), ran("case", "1"))
        with mock.patch.dict(sys.modules):
            sys.modules.pop("wrong_person.__main__", None)
            self.assertEqual(runpy.run_module("wrong_person")["__name__"], "wrong_person.__main__")  # imported, it runs nothing

    def test_python_m_wrong_person_runs_the_command(self):
        done = subprocess.run([sys.executable, "-m", "wrong_person", "case", "1"], capture_output=True, text=True,
                              env=dict(os.environ, PYTHONPATH=str(PACKAGE.parent)), cwd=ROOT, timeout=120)
        self.assertEqual((done.returncode, done.stdout, done.stderr), ran("case", "1"))

    def test_the_package_installs_the_command(self):
        self.assertIn('[project.scripts]\nwrong-person = "wrong_person.cli:main"\n',
                      (ROOT / "pyproject.toml").read_text(encoding="utf-8"))



def loads_words(text):
    """What casefile.load says of a saved text it refuses, word for word."""
    try:
        casefile.load(text)
    except ValueError as error:
        return str(error)
    raise AssertionError("the text was not refused")


class Check(Made):
    """`wrong-person check FILE` proves a saved case and, when the files it was made from are the ones at hand, rebuilds it."""

    def case_1(self):
        return casefile.load(ran("case", "1")[1])

    def resaved(self, name, **changes):
        """Case 1 saved again with `changes` to its record (case, made_with or tables), through save, so it proves."""
        return self.write(name, casefile.save(dataclasses.replace(self.case_1(), **changes)))

    def test_it_proves_and_rebuilds(self):
        path = self.write("one.json", ran("case", "1")[1])
        self.assertEqual(run(["check", path]), (0, f"{path}: proved, and rebuilt the same from seed 1\n", ""))

    def test_an_edited_case_is_refused_in_loads_own_words(self):
        data = json.loads(ran("case", "1")[1])
        killer, victim = data["killer"], data["victim"]
        first = data["names"].index(killer)
        second = first - 1                              # the killer and the name before, on case 1's board

        def swapped(names):
            names[first], names[second] = names[second], names[first]

        rules = [list(rule) for rule in data["rules"]]
        rules[0][3] = not rules[0][3]
        edits = {"a rule": dict(data, rules=rules),
                 "two names swapped": dict(data, names=[*data["names"]]),
                 "the killer": dict(data, killer=next(name for name in data["names"] if name not in (killer, victim, data["decoy"]))),
                 "a riddle that holds the name": dict(data, riddles=[[name, dict(marks, text=f"the one called {name}")]
                                                                       for name, marks in data["riddles"]])}
        swapped(edits["two names swapped"]["names"])
        for what, edited in edits.items():
            with self.subTest(edit=what):
                text = json.dumps(edited, indent=1)
                path = self.write("edited.json", text)
                self.assertEqual(run(["check", path]), (1, "", f"wrong-person: {path}: {loads_words(text)}\n"))

    def test_a_file_that_is_not_a_saved_case_is_refused(self):
        rows = [("empty.json", b"", "a saved case must be JSON"), ("latin.json", b"\xff", "a saved case must be UTF-8 text"),
                ("open.json", b"{", "a saved case must be JSON"), ("list.json", b"[]", "a saved case must be a JSON object")]
        for name, data, start in rows:
            with self.subTest(file=name):
                path = self.write(name, data)
                self.refused(["check", path], 1, f"{path}: {start}")
        self.refused(["check", str(self.where / "missing.json")], 1, f"cannot read {self.where / 'missing.json'}: ")
        self.refused(["check", str(self.where)], 1, f"cannot read {self.where}: ")
        self.refused(["check"], 2, "the following arguments are required: FILE")

    def test_the_readme_shows_what_check_prints(self):
        path = self.write("case1.json", ran("case", "1")[1])
        said = run(["check", path])[1].replace(path, "case1.json")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("$ PYTHONPATH=src python3 -m wrong_person case 1 -o case1.json\n"
                      "$ PYTHONPATH=src python3 -m wrong_person check case1.json\n" + said, readme)

    def test_a_rebuild_that_gives_another_case_is_refused(self):
        path = self.resaved("seed2.json", case=dataclasses.replace(self.case_1().case, seed=2))
        self.assertEqual(run(["check", path]), (1, "", f"wrong-person: {path}: proved, but seed 2 rebuilds it as another case\n"))

    def test_a_rebuild_that_is_refused_is_one_line(self):
        tiny = self.write("tiny-table.json", json.dumps({"Amos": ["the one who rings the bell"]}))
        tables = (("riddles", casefile.digest(Path(tiny).read_bytes())), self.case_1().tables[1])
        path = self.resaved("tiny-made.json", tables=tables)
        self.assertEqual(run(["check", path, "--riddle-table", tiny]),
                         (1, "", f"wrong-person: {path}: proved, but it cannot be rebuilt: the riddle table has 1 people for "
                                 "US at easy, and a board needs 6\n"))

    def test_a_case_made_from_other_files_is_proved_and_not_rebuilt(self):
        other = "f" * 64
        rows = [((("riddles", other), self.case_1().tables[1]), "the riddle table differs from the one"),
                ((self.case_1().tables[0], ("names", other)), "the name pool differs from the one"),
                ((("riddles", other), ("names", other)), "the riddle table and the name pool differ from the ones")]
        for tables, says in rows:
            with self.subTest(says=says):
                path = self.resaved("other.json", tables=tables)
                self.assertEqual(run(["check", path]), (0, f"{path}: proved; not rebuilt: {says} this case was made from\n", ""))

    def test_the_files_a_case_was_made_from_can_be_named(self):
        code, out, err = ran("case", "0", "--riddle-table", str(self.table), "--name-pool", str(self.pool), "--shape", *SMALL_SHAPE)
        path = self.write("small-made.json", out)
        self.assertEqual(run(["check", path])[1], f"{path}: proved; not rebuilt: the riddle table and the name pool differ "
                                                  "from the ones this case was made from\n")
        self.assertEqual(run(["check", path, "--riddle-table", str(self.table), "--name-pool", str(self.pool)]),
                         (0, f"{path}: proved, and rebuilt the same from seed 0\n", ""))
        self.refused(["check", path, "--name-pool", str(self.where / "missing.json")], 1, "cannot read ")



class Rebuild(Made):
    """check's rebuild: every option made_with holds is handed to make_case again, and the whole case is compared (#10).
    Each case is the one a test of `case` makes, on the small table, so the cache pays for it once."""

    def options(self):
        """For each key of made_with, the options of a small case that give it a value other than make_case's own."""
        first, second = [name for name in self.small().case.board.names if name not in SMALL_TABLE][:2]
        return {"clues": ("--clues", "4"), "riddles": ("--riddle-clues", "2", "2"), "place": ("--place", "GB"),
                "level": ("--level", "medium"), "include": ("--include", "Quentin", "--include", "Rosalind"),
                "exclude": ("--exclude", first, "--exclude", second), "killer": ("--killer", "Quentin"),
                "killer_initial": ("--killer-initial", "Q")}

    def test_each_option_is_rebuilt_as_it_was_given(self):
        self.assertEqual(set(self.options()) | {"shape"}, set(casefile.OPTIONS))
        rows = [(key, ran("case", "0", "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE, *options)[1])
                for key, options in self.options().items()]
        rows.append(("shape", ran("case", "0", "--riddle-table", str(self.table), "--shape", "1", "1", "6", "4")[1]))
        for key, text in rows:
            with self.subTest(option=key):
                saved = casefile.load(text)
                self.assertNotEqual(dict(saved.made_with)[key], dict(DEFAULTS)[key])
                self.assertNotEqual(saved.case, self.small().case)      # the option was used, not only written down
                path = self.write(f"rebuild-{key}.json", text)
                self.assertEqual(run(["check", path, "--riddle-table", str(self.table)]),
                                 (0, f"{path}: proved, and rebuilt the same from seed 0\n", ""))

    def test_the_whole_case_is_compared(self):
        saved = self.small()
        case = saved.case
        path = self.write("whole.json", casefile.save(saved))
        other = self.small(seed="1").case
        changes = {"board": other.board, "rules": case.rules[::-1], "killer": "Nobody", "victim": "Nobody",
                   "decoy": "Nobody", "riddles": case.riddles[::-1], "seed": case.seed + 1}
        self.assertEqual(set(changes), {field.name for field in dataclasses.fields(clues.Case)})
        for field, value in changes.items():
            with self.subTest(field=field):
                with mock.patch.object(cli, "_made", return_value=dataclasses.replace(case, **{field: value})):
                    self.assertEqual(run(["check", path, "--riddle-table", str(self.table)]),
                                     (1, "", f"wrong-person: {path}: proved, but seed 0 rebuilds it as another case\n"))

    def test_each_limit_on_the_command_line_holds_at_its_edge(self):
        small = ("--riddle-table", str(self.table), "--shape", *SMALL_SHAPE)
        for seed in ("9" * 4300, "7", "0"):
            with self.subTest(seed=seed[:5]):
                code, out, err = ran("case", seed, *small)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(casefile.load(out).case.seed, int(seed))
        self.refused(["case", "9" * 4301, *small], 2, "argument SEED: must be at most 4300 digits long, got 4301")
        self.refused(["case", "07", *small], 2, "argument SEED: a whole number is written without a leading 0, got '07'")
        self.refused(["case", "-07", *small], 2, "argument SEED: a whole number is written without a leading 0, got '-07'")
        self.refused(["case", "1", "--clues", "999999999"], 1, "clues must be a whole number from 3 to 9, got 999999999")
        self.refused(["case", "1", "--clues", "1000000000"], 2, "argument --clues: must be at most 9 digits long, got 10")


class Reads(Made):
    """What the command reads: each file a person names at most 1 MiB, read once and nested at most 32 deep, a board of
    at most 400 names, and what a message quotes of it all cut short (#10)."""

    MIB = 1 << 20

    def case_1_file(self, name):
        return self.write(name, ran("case", "1")[1])

    def test_a_file_longer_than_1_mib_is_refused_naming_the_limit(self):
        long = self.write("long.json", b" " * (self.MIB + 1))
        says = f"{long} is longer than 1 MiB (1048576 bytes), the most the command reads"
        for argv in (["check", long], ["show", long], ["case", "1", "--riddle-table", long], ["case", "1", "--name-pool", long],
                     ["check", self.case_1_file("for-long.json"), "--riddle-table", long]):
            with self.subTest(argv=argv[:3]):
                self.refused(argv, 1, says)
        # 1 MiB itself is read: case 1's saved text, with spaces after it to make it up
        text = ran("case", "1")[1].encode("ascii")
        full = self.write("full.json", text + b" " * (self.MIB - len(text)))
        self.assertEqual(run(["check", full]), (0, f"{full}: proved, and rebuilt the same from seed 1\n", ""))

    # Not while mutmut runs: a mutant that dropped the limit from the read would read /dev/zero until the machine ran
    # out of memory (the old read did, here). The limit itself is held by the test before, on a file of 1 MiB and one.
    @unittest.skipUnless(os.path.exists("/dev/zero") and "MUTANT_UNDER_TEST" not in os.environ, "no /dev/zero, or mutmut runs")
    def test_an_endless_file_is_refused(self):
        self.refused(["check", "/dev/zero"], 1, "/dev/zero is longer than 1 MiB")
        self.refused(["case", "1", "--riddle-table", "/dev/zero"], 1, "/dev/zero is longer than 1 MiB")

    def test_each_file_is_read_once_and_made_from_the_bytes_read(self):
        # Each file named is changed on disk just after the command reads it: the case is made from what was read,
        # and digested from the same bytes
        tiny = json.dumps({"Amos": ["the one who rings the bell"]}).encode("utf-8")
        table, pool = self.where / "once-table.json", self.where / "once-pool.json"
        reads = []
        real = cli._read

        def read_then_change(path):
            data = real(path)
            reads.append(path)
            Path(path).write_bytes(tiny if path == str(table) else b"{}")
            return data

        for argv in (["case", "0", "--riddle-table", str(table), "--name-pool", str(pool), "--shape", *SMALL_SHAPE],):
            table.write_bytes(self.table.read_bytes())
            pool.write_bytes(self.pool.read_bytes())
            with mock.patch.object(cli, "_read", read_then_change):
                code, out, err = run(argv)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(reads, [str(table), str(pool)])
            self.assertEqual(casefile.load(out), self.small("--name-pool", str(self.pool)))
        # and check reads the saved case and each file once
        saved = self.write("once.json", out)
        table.write_bytes(self.table.read_bytes())
        pool.write_bytes(self.pool.read_bytes())
        reads.clear()
        with mock.patch.object(cli, "_read", read_then_change):
            self.assertEqual(run(["check", saved, "--riddle-table", str(table), "--name-pool", str(pool)]),
                             (0, f"{saved}: proved, and rebuilt the same from seed 0\n", ""))
        self.assertEqual(reads, [saved, str(table), str(pool)])
        # a riddle table and a name pool of the same name, in two folders, are each read as themselves
        for kind, source in (("t", self.table), ("p", self.pool)):
            (self.where / kind).mkdir(exist_ok=True)
            (self.where / kind / "same.json").write_bytes(source.read_bytes())
        code, out, err = run(["case", "0", "--riddle-table", str(self.where / "t" / "same.json"), "--name-pool",
                              str(self.where / "p" / "same.json"), "--shape", *SMALL_SHAPE])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(casefile.load(out).case, self.small("--name-pool", str(self.pool)).case)

    def test_a_file_nested_too_deeply_is_refused_before_it_is_read_as_json(self):
        deep = self.write("deep.json", "[" * 100000 + "]" * 100000)
        deep_33 = self.write("deep33.json", '{"names": ' * 33 + "1" + "}" * 33)
        for argv, says in ((["check", deep], f"{deep}: a saved case may be nested at most 32 deep"),
                           (["show", deep_33], f"{deep_33}: a saved case may be nested at most 32 deep"),
                           (["case", "1", "--riddle-table", deep], f"{deep} may be nested at most 32 deep, and this is nested deeper"),
                           (["case", "1", "--name-pool", deep_33], f"{deep_33} may be nested at most 32 deep")):
            with self.subTest(argv=argv):
                self.refused(argv, 1, says)

    def test_a_board_of_more_than_400_names_is_not_built(self):
        self.refused(["case", "1", "--shape", "1", "1", "401", "1"], 1,
                     "--shape asks for a board of 401 names, and the command builds at most 400")
        self.refused(["case", "1", "--shape", "9", "9", "99", "9"], 1, "--shape asks for a board of 72171 names")
        # 400 is let through to make_case, which is stood in for here, as a board of 400 takes a second to build
        with mock.patch.object(clues, "make_case", side_effect=ValueError("make_case was asked")):
            self.refused(["case", "1", "--shape", "1", "1", "100", "4"], 1, "make_case was asked")
        # a shape that is not four positive numbers is make_case's to refuse, whatever it multiplies to
        self.refused(["case", "1", "--shape", "-1", "-1", "401", "1"], 1, "shape must be four positive whole numbers")

    def test_a_saved_board_of_more_than_400_names_is_not_read(self):
        data = json.loads(ran("case", "1")[1])
        many = [f"Q{chr(97 + at // 26)}{chr(97 + at % 26)}x" for at in range(401)]
        big = self.write("big.json", json.dumps(dict(data, names=many, shape=[1, 1, 401, 1])))
        for command in ("check", "show"):
            self.refused([command, big], 1, f"{big}: the command reads a board of at most 400 names, and this one holds 401")
        # 400 names are read, and load says what is wrong with them
        edge = self.write("edge.json", json.dumps(dict(data, names=many[:400])))
        self.refused(["check", edge], 1, f"{edge}: shape (2, 2, 12, 4) needs 192 names, got 400")
        # what is not a JSON object with a list of names is left for load to refuse
        for name, text, says in (("not-json.json", "{", "a saved case must be JSON"), ("a-list.json", "[]", "a saved case must be a JSON object"),
                                 ("names-text.json", '{"names": "' + "x" * 500 + '"}', "a saved case must hold 'format'")):
            self.refused(["check", self.write(name, text)], 1, f"{self.where / name}: {says}")

    def test_what_a_message_quotes_is_cut_short(self):
        # What a message quotes of the command line or a file is cut to 60 characters, a path to 200, and the words of
        # the package passed on to 200, each then "...": so no message comes back holding a huge value whole
        long = "x" * 5000
        far = self.where / ("f" * 240 + ".json")
        rows = [(["case", long], 2, "argument SEED: must be a whole number, written in the digits 0 to 9, got '" + "x" * 59 + "..."),
                (["case", "1", "--clues", long], 2, "argument --clues: must be a whole number, written in the digits 0 to 9, got '" + "x" * 59 + "..."),
                (["case", "1", long], 2, "unrecognized arguments: " + "x" * 176 + "..."),
                (["case", "0" + "1" * 4299], 2, "argument SEED: a whole number is written without a leading 0, got '0" + "1" * 58 + "..."),
                (["case", "1", "--place", long], 1, "place: "),
                (["check", str(far)], 1, f"cannot read {str(far)[:200]}...: No such file or directory"),
                (["case", "1", "-o", str(self.where / "none" / ("f" * 240))], 1, f"cannot write {str(self.where / 'none' / ('f' * 240))[:200]}...: ")]
        for argv, code, start in rows:
            with self.subTest(argv=[part[:20] for part in argv]):
                err = self.refused(argv, code, start)
                self.assertLessEqual(len(err), 520, err[:100])
                self.assertIn("...", err)
        # a riddle table's own words, which quote it, are cut to 200
        junk = self.write("junk-table.json", json.dumps({"Amos": [{"riddle": "the one who rings the bell", "level": long}]}))
        err = self.refused(["case", "1", "--riddle-table", junk], 1, "junk-table.json: ")
        self.assertLessEqual(len(err), 220)
        # a seed is quoted to 60 digits, in check's own lines
        huge = 10 ** 100
        path = self.write("huge-seed.json", casefile.save(dataclasses.replace(
            casefile.load(ran("case", "1")[1]), case=dataclasses.replace(casefile.load(ran("case", "1")[1]).case, seed=huge))))
        self.refused(["check", path], 1, f"{path}: proved, but seed {str(huge)[:60]}... rebuilds it as another case")


class Unwritable(io.StringIO):
    """A stand-in stream that takes nothing: each write, or each flush, raises the OSError given, as a full device does."""

    def __init__(self, error, on="write"):
        super().__init__()
        self.error, self.on = error, on

    def write(self, text):
        if self.on == "write":
            raise self.error
        return super().write(text)

    def flush(self):
        if self.on == "flush":
            raise self.error


def run_on(stdout, stderr, argv):
    """main(argv) with standard output and standard error as given, None among them -> the exit code."""
    with mock.patch.object(sys, "stdout", stdout), mock.patch.object(sys, "stderr", stderr):
        return cli.main(argv)


class Writes(Made):
    """Every write the command makes: a file through -o, whole or not at all; standard output and standard error that
    cannot be written, told in one line and exit 1, or exit quietly; and each line the terminal is shown kept to one
    line, its control characters written as escapes (#10)."""

    def leftovers(self):
        return sorted(path.name for path in self.where.iterdir() if path.name.startswith(".wrong-person-"))

    def test_o_writes_through_a_file_of_its_own_and_leaves_nothing_else(self):
        out = self.where / "whole.json"
        self.assertEqual(run(["case", "1", "-o", str(out)]), (0, "", ""))
        self.assertEqual(out.read_bytes(), ran("case", "1")[1].encode("ascii"))
        self.assertEqual(self.leftovers(), [])
        # its mode is what the system's umask makes of a new file, as open would give it
        mask = os.umask(0)
        os.umask(mask)
        self.assertEqual(out.stat().st_mode & 0o777, 0o666 & ~mask)

    def test_an_interrupted_write_leaves_no_file(self):
        out = self.where / "stopped.json"
        real = open

        class Stopped:
            """A file the command opens, whose write is cut off part way by Ctrl-C."""
            def __init__(self, *opened):
                self.file = real(*opened)

            def __enter__(self):
                return self

            def __exit__(self, *raised):
                self.file.close()

            def write(self, data):
                self.file.write(data[:10])
                self.file.flush()
                raise KeyboardInterrupt
        with mock.patch.object(cli, "open", Stopped, create=True), self.assertRaises(KeyboardInterrupt):
            run(["case", "1", "-o", str(out)])
        self.assertFalse(out.exists())
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(run(["case", "1", "-o", str(out)]), (0, "", ""))        # and the rerun writes it

    def test_a_name_taken_between_the_check_and_the_link_is_left_as_it_is(self):
        out = self.where / "taken.json"
        real = os.link

        def taken_first(source, target):
            Path(target).write_bytes(b"theirs")
            return real(source, target)
        with mock.patch.object(cli.os, "link", taken_first):
            self.refused(["case", "1", "-o", str(out)], 1, f"{out} is there already, and -o writes only a new file")
        self.assertEqual(out.read_bytes(), b"theirs")
        self.assertEqual(self.leftovers(), [])

    def test_a_link_that_fails_leaves_nothing(self):
        out = self.where / "unlinked.json"
        with mock.patch.object(cli.os, "link", side_effect=OSError(errno.EPERM, "Operation not permitted")):
            self.refused(["case", "1", "-o", str(out)], 1, f"cannot write {out}: Operation not permitted; nothing was left there")
        self.assertFalse(out.exists())
        self.assertEqual(self.leftovers(), [])

    def test_o_must_name_a_file(self):
        self.refused(["case", "1", "-o", ""], 1, "-o must name a file, and it names none")
        self.assertEqual(self.leftovers(), [])

    def test_standard_output_that_is_closed(self):
        path = self.write("closed.json", ran("case", "1")[1])
        for argv in (["case", "1"], ["check", path], ["show", path], ["--help"]):
            with self.subTest(argv=argv[0]):
                err = io.StringIO()
                self.assertEqual(run_on(None, err, argv), 1)
                self.assertEqual(err.getvalue(), "wrong-person: cannot write to standard output: it is closed\n")

    def test_standard_output_on_a_full_device(self):
        path = self.write("full-out.json", ran("case", "1")[1])
        for argv in (["case", "1"], ["check", path], ["show", path], ["case", "--help"]):
            for on in ("write", "flush"):
                with self.subTest(argv=argv[0], on=on):
                    err = io.StringIO()
                    self.assertEqual(run_on(Unwritable(OSError(errno.ENOSPC, "No space left on device"), on), err, argv), 1)
                    self.assertEqual(err.getvalue(), "wrong-person: cannot write to standard output: No space left on device\n")

    def test_standard_output_on_a_broken_pipe_is_told_and_then_points_at_nothing(self):
        path = self.write("piped.json", ran("case", "1")[1])
        for argv in (["case", "1"], ["check", path], ["show", path], ["--help"]):
            with self.subTest(argv=argv[0]):
                reading, writing = os.pipe()
                os.close(reading)
                with open(writing, "w", encoding="ascii") as out:
                    err = io.StringIO()
                    self.assertEqual(run_on(out, err, argv), 1)
                    self.assertEqual(err.getvalue(), "wrong-person: cannot write to standard output: Broken pipe\n")
                    out.write("more")
                    out.flush()             # what is left goes nowhere now, so Python's flush at exit cannot fail

    def test_standard_error_that_cannot_be_written_ends_quietly(self):
        broken = OSError(errno.EPIPE, "Broken pipe")
        for stderr in (None, Unwritable(broken), Unwritable(broken, "flush")):
            with self.subTest(stderr=type(stderr).__name__):
                self.assertEqual(run_on(io.StringIO(), stderr, ["case"]), 2)
                self.assertEqual(run_on(io.StringIO(), stderr, ["case", "-1"]), 1)
                self.assertEqual(run_on(None, stderr, ["case", "1"]), 1)
        reading, writing = os.pipe()
        os.close(reading)
        with open(writing, "w", encoding="ascii") as err:
            self.assertEqual(run_on(io.StringIO(), err, ["case"]), 2)
            self.assertTrue(stat.S_ISCHR(os.fstat(err.fileno()).st_mode))     # os.devnull, now
            err.write("more")
            err.flush()
        # and a stream with a file that cannot be pointed at nothing is left as it is
        reading, writing = os.pipe()
        os.close(reading)
        err = open(writing, "w", encoding="ascii")
        with mock.patch.object(cli.os, "open", side_effect=OSError(errno.EMFILE, "Too many open files")):
            self.assertEqual(run_on(io.StringIO(), err, ["case"]), 2)
        self.assertTrue(stat.S_ISFIFO(os.fstat(err.fileno()).st_mode))
        with contextlib.suppress(BrokenPipeError):      # what it holds still cannot be written
            err.close()

    def test_a_broken_pipe_leaves_nothing_for_the_flush_at_exit(self):
        reading, writing = os.pipe()
        os.close(reading)
        try:
            done = subprocess.run([sys.executable, "-m", "wrong_person", "case", "1"], stdout=writing, stderr=subprocess.PIPE,
                                  text=True, env=dict(os.environ, PYTHONPATH=str(PACKAGE.parent)), cwd=ROOT, timeout=120)
        finally:
            os.close(writing)
        self.assertEqual((done.returncode, done.stderr), (1, "wrong-person: cannot write to standard output: Broken pipe\n"))

    def test_each_line_the_terminal_is_shown_is_one_line(self):
        odd = "a\nb\x1bc"
        path = self.write(odd + ".json", ran("case", "1")[1])
        shown = path.replace(odd, "a\\nb\\x1bc")
        self.assertEqual(run(["check", path]), (0, f"{shown}: proved, and rebuilt the same from seed 1\n", ""))
        self.refused(["case", "1", odd], 2, "unrecognized arguments: a\\nb\\x1bc\n")
        self.refused(["check", str(self.where / ("no" + odd))], 1, f"cannot read {self.where}/noa\\nb\\x1bc: ")
        # what show prints holds names, which are letters only, and riddles, which the proof holds to what can go on a
        # page: an ESC or a newline in either is refused, in one line
        data = json.loads(ran("case", "1")[1])
        names = [("Ed" + mark + "ie" if at == 5 else name) for at, name in enumerate(data["names"]) for mark in ["\x1b"]]
        for edited in (dict(data, names=names),
                       dict(data, riddles=[[name, dict(marks, text="the one\x1b[31m")] for name, marks in data["riddles"]]),
                       dict(data, riddles=[[name, dict(marks, text="the one\nwho")] for name, marks in data["riddles"]])):
            err = self.refused(["show", self.write("odd-show.json", json.dumps(edited))], 1, "")
            self.assertNotIn("\x1b", err)


class Show(Made):
    """`wrong-person show FILE` prints a saved case to solve by hand: the premise, the rules, the clues and the board."""

    def shown(self, seed):
        """What show prints for `seed`'s case, made with the shipped files -> (the record, the text)."""
        path = self.write(f"show{seed}.json", ran("case", str(seed))[1])
        code, out, err = run(["show", path])
        self.assertEqual((code, err), (0, ""))
        return casefile.load(Path(path).read_bytes()), out

    def test_case_1_is_shown_as_the_sheet_says(self):
        self.assertEqual(self.shown(1)[1], SHEET_1)

    def test_the_sheet_is_made_of_the_wordings_own_lines(self):
        saved, out = self.shown(1)
        case = saved.case
        riddles = dict(case.riddles)
        premise, rules, clue_lines, *pages = out.split("\n\n")
        self.assertEqual(premise, f"{riddles[case.victim].text[0].upper()}{riddles[case.victim].text[1:]} was found dead. "
                                  f"{wording.arrest(riddles[case.decoy].text)}")
        self.assertEqual(rules, wording.RULES_TEXT)
        told = [wording.sentence(rule, riddles[rule.value].text if rule.match == "is" else None) for rule in case.rules]
        self.assertEqual(clue_lines, "Clues\n" + "\n".join(f"{at}. {line}" for at, line in enumerate(told, 1)))
        self.assertEqual(told[-1], wording.NOTE)
        chapters, per_chapter, lines, per_line = case.board.shape
        self.assertEqual(len(pages), chapters * per_chapter)
        names = iter(case.board.names)
        for at, page in enumerate(pages):
            heading, *rows = page.rstrip("\n").split("\n")
            self.assertEqual(heading, f"Chapter {at // per_chapter + 1}, page {at % per_chapter + 1}")
            self.assertEqual([row.split() for row in rows], [[next(names) for _ in range(per_line)] for _ in range(lines)])
            for row in rows:
                self.assertEqual(row, row.rstrip())
        self.assertIsNone(next(names, None))
        self.assertTrue(out.endswith("\n") and not out.endswith("\n\n"))

    def test_the_names_line_up_in_columns(self):
        saved, out = self.shown(1)
        width = max(map(len, saved.case.board.names)) + 2
        rows = [row for row in out.split("\n") if row.split() and all(word in saved.case.board.names for word in row.split())]
        self.assertEqual(len(rows), 48)
        for row in rows:
            self.assertEqual([at for at, char in enumerate(row) if char != " " and (at == 0 or row[at - 1] == " ")],
                             [width * column for column in range(4)], row)

    def test_the_sheet_does_not_give_the_killer_away(self):
        for seed in range(5):
            with self.subTest(seed=seed):
                saved, out = self.shown(seed)
                case = saved.case
                self.assertEqual(re.findall(rf"\b{case.killer}\b", out), [case.killer])
                riddles = dict(case.riddles)
                rest = out.replace(wording.RULES_TEXT, "")
                for rule in case.rules:
                    rest = rest.replace(wording.sentence(rule, riddles[rule.value].text if rule.match == "is" else None), "")
                rest = rest.replace(wording.arrest(riddles[case.decoy].text), "").replace(riddles[case.victim].text[1:], "")
                self.assertNotIn("killer", rest.lower())

    def test_an_edited_case_is_not_shown(self):
        data = json.loads(ran("case", "1")[1])
        data["killer"] = data["decoy"]
        text = json.dumps(data, indent=1)
        path = self.write("shown-edited.json", text)
        self.assertEqual(run(["show", path]), (1, "", f"wrong-person: {path}: {loads_words(text)}\n"))
        self.refused(["show"], 2, "the following arguments are required: FILE")
        self.refused(["show", str(self.where / "missing.json")], 1, "cannot read ")

    def test_an_accent_the_output_cannot_hold_is_written_as_its_escape(self):
        data = json.loads(ran("case", "1")[1])
        victim = data["victim"]
        data["riddles"] = [[name, dict(marks, text="the caf\u00e9 owner") if name == victim else marks] for name, marks in data["riddles"]]
        path = self.write("accent.json", json.dumps(data, indent=1))
        out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["show", path])
        out.flush()
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertTrue(out.buffer.getvalue().startswith(b"The caf\\xe9 owner was found dead. "))
        self.assertTrue(run(["show", path])[1].startswith("The caf\u00e9 owner was found dead. "))


if __name__ == "__main__":
    unittest.main()
