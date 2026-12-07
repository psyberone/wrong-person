"""The command: wrong-person case, check and show (#10, #9).

Run from the repository root:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
import contextlib
import dataclasses
import errno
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
from wrong_person import builder, casefile, cli, clues, wording
import per_mutant

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = Path(wrong_person.__file__).resolve().parent
# The SHA-256 of `wrong-person case 1` with the shipped files: the same bytes on every Python (#10). It moved for #56,
# and for #63, though case 1 itself did not change: the text is format 2, each riddle holds its arrested mark, and the
# riddle table it names by its SHA-256 holds the two new marks
SEED_1 = "98f1cea375e2bb6b6f14bb3f8116c2b2f6baa1de3e9b59dde5d7a3025c7c90ee"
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
# What `wrong-person show` prints for case 1, made with the shipped files. It moved for #56 (38 riddles marked never the victim)
SHEET_1 = "\n".join([
    "Agent 007's first name was found dead. Police have arrested the doll from Child's Play.",
    '',
    ('Every clue is true of the killer. A list of letters means any one of them. A name contains a letter '
     'wherever it appears, its capital first letter included. Clues about a line, page or chapter count '
     "the killer's own name too. Next to: immediately left or right on the same line, never above or "
     'below. Near: touching in any direction, diagonals included, on the same page. Next to and near '
     "clues are about other names, never the killer's own."),
    '',
    'Clues',
    "1. The killer's name does not contain A.",
    "2. There is a name containing J on the killer's line.",
    "3. The killer's name does not contain E.",
    '4. The boy wizard with the lightning scar is not near the killer.',
    '5. The killer is near a name ending in R, I or P.',
    '6. The police arrested the wrong person.',
    '',
    'Chapter 1, page 1',
    'Wanda      Thelma     Jack       Pauline',
    'Rachel     Sally      Lawrence   Elaine',
    'Ashley     Kimberly   Valerie    Adam',
    'Mary       Phoebe     Gail       Deborah',
    'Whitney    Eugene     Gilbert    Peter',
    'Paul       Trevor     Stanley    Oliver',
    'Thomas     Anthony    Susan      Clara',
    'Caleb      Hector     Miles      Dennis',
    'Quentin    Cecil      Julian     Una',
    'Harry      Melissa    Cassandra  Victor',
    'Beatrice   Ringo      Joey       Pamela',
    'Edgar      Raymond    Daniel     Anita',
    '',
    'Chapter 1, page 2',
    'Donald     Wendy      Sylvia     Mark',
    'Phyllis    Warren     Vincent    Henry',
    'Gwen       Robert     Evelyn     Holly',
    'Colin      Gabriel    Clifford   Elijah',
    'Gary       Ryan       Leslie     Richard',
    'Bethany    Brenda     Sheila     Dylan',
    'Kevin      Ella       Penelope   Barbara',
    'Megan      Jean       Gregory    Arthur',
    'Douglas    Doris      Wesley     Sandra',
    'Constance  Bradley    Eileen     Gemma',
    'Neil       Tracy      Alan       Daisy',
    'Brian      Simon      Emily      Sophia',
    '',
    'Chapter 2, page 1',
    'Naomi      Robin      Grace      Russell',
    'Frederick  Leonard    Stella     Sharon',
    'Edith      Patricia   Lillian    George',
    'Patrick    Shirley    Miriam     Isaac',
    'Maxwell    Kenneth    Linda      Austin',
    'Samuel     Rosalind   Aidan      Emma',
    'Nigel      Malcolm    Philip     Noah',
    'Timothy    Adrian     Albert     Jasmine',
    'Connor     Wilfred    Kyle       Dale',
    'Terence    Keith      Ivan       Mabel',
    'Matthew    Florence   Alfred     James',
    'Abigail    Harold     Nathan     Luke',
    '',
    'Chapter 2, page 2',
    'Agnes      Zoe        Lucy       Sebastian',
    'Angela     Ursula     Teresa     Gerald',
    'Camilla    Joyce      Maria      Marcus',
    'Karen      Blake      Scott      Harvey',
    'Roger      Helen      Graham     Violet',
    'Jane       Chucky     Olive      Vanessa',
    'Imogen     Zachary    Nora       Howard',
    'Walter     Nicholas   Jeffrey    Heather',
    'Michael    Andrea     Edmund     Beverly',
    'Gillian    Judith     Reginald   Bridget',
    'David      Martha     Winifred   Natalie',
    'Percy      Yvonne     Esther     Ronald',
]) + "\n"


def run(argv):
    """main(argv) with what it writes caught -> (exit code, standard output, standard error)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


@per_mutant.cache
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

    @property
    def small_case(self):
        """`case` on the small table and board: the command line of the tests that need a case, not the shipped one."""
        return ["case", "0", "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE]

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
        self.refused([*self.small_case, "-o", str(there)], 1, f"{there} is there already")
        self.assertEqual(there.read_bytes(), b"kept")
        self.refused([*self.small_case, "-o", str(self.where)], 1, f"{self.where} is there already")
        self.refused([*self.small_case, "-o", str(self.where / "none" / "c.json")], 1,
                     f"cannot write {self.where / 'none' / 'c.json'}: No such file or directory\n")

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

    def test_a_shipped_file_that_cannot_be_read_is_one_line(self):
        # The shipped files are read from the package; one that is gone, as from a broken install, is told in one line
        gone = OSError(errno.ENOENT, "No such file or directory")
        files = mock.MagicMock()
        files.joinpath.return_value.read_bytes.side_effect = gone
        with mock.patch.object(cli.importlib.resources, "files", return_value=files):
            self.refused(["case", "1"], 1, "[Errno 2] No such file or directory")

    def test_a_shipped_file_that_is_wrong_is_told_by_its_name(self):
        # A broken install: each shipped file refused is named as the loaders name it
        for broken, says in (("riddles.json", "riddles.json: a riddle table is a JSON object"), ("names.json", "names.json: ")):
            real = cli.importlib.resources.files("wrong_person")
            files = mock.MagicMock()
            files.joinpath.side_effect = lambda name: mock.Mock(read_bytes=lambda: b"[]" if name == broken else real.joinpath(name).read_bytes())
            with self.subTest(broken), mock.patch.object(cli.importlib.resources, "files", return_value=files):
                self.refused(["case", "1"], 1, says)

    def test_text_as_long_as_the_most_is_kept_whole(self):
        self.assertEqual(cli._cut("abc", 3), "abc")
        self.assertEqual(cli._cut("abcd", 3), "abc...")

    def test_a_stream_with_no_encoding_is_written_as_it_is(self):
        class Plain:
            """A stream with only write and flush: no encoding to be had."""
        self.assertEqual(cli._printed("caf\u00e9", Plain()), "caf\u00e9")
        ascii_only = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        with mock.patch.object(sys, "stderr", ascii_only):
            cli._tell("caf\u00e9")
        self.assertEqual(ascii_only.buffer.getvalue(), b"caf\\xe9")

    def test_no_file_is_read_a_second_time_by_the_loaders(self):
        # The table and the pool are made from the bytes read once, so a file that goes away after it is read is not
        # missed: the loaders, which read a file of their own, are never called
        refuse = AssertionError("read again")
        with (mock.patch.object(wording, "load_riddles", side_effect=refuse),
              mock.patch.object(builder, "load_names", side_effect=refuse)):
            self.assertEqual(run(["case", "0", "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE]),
                             ran("case", "0", "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE))
            self.assertEqual(run(["case", "1"]), ran("case", "1"))

    def test_a_message_is_one_line_whatever_it_quotes(self):
        err = self.refused(["case", "1", "--riddle-table", str(self.where / "no\nsuch\x00")], 1, "cannot read ")
        self.assertIn("no\\nsuch\\x00", err)

    def test_help_is_printed_in_full(self):
        code, out, err = run(["--help"])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("usage: wrong-person "), out)

    def test_each_help_says_what_each_part_of_the_command_line_is(self):
        # Each line of help, with its metavars, as words: argparse lays them out its own way on each Python
        said = {(): ["usage: wrong-person [-h] command ...",
                     "You've Got the Wrong Person! Computer generated mystery puzzles.",
                     "case make a case from a seed and save it",
                     "check prove a saved case, and rebuild it when its files are at hand",
                     "show print a saved case to solve by hand"],
                ("case",): ["SEED the seed, a whole number 0 or more",
                            "-o FILE write the saved case to FILE, which must not be there yet",
                            "--clues N clues before the note (3 to 9)",
                            "--riddle-clues LOW HIGH how many clues may be about a person named by riddle",
                            "--shape C P L N chapters, pages in a chapter, lines on a page, names on a line",
                            "--place CODE where the riddles must count",
                            "--level LEVEL easy, medium or hard",
                            "--include NAME a name to put on the board",
                            "--exclude NAME a name to keep off the board",
                            "--killer NAME the killer's name",
                            "--killer-initial X the letter the killer's name starts with",
                            "--riddle-table FILE the riddle table (the shipped one if not given)",
                            "--name-pool FILE the name pool (the shipped one if not given)"],
                ("check",): ["FILE the saved case",
                             "--riddle-table FILE the riddle table (the shipped one if not given)",
                             "--name-pool FILE the name pool (the shipped one if not given)"],
                ("show",): ["FILE the saved case"]}
        for command, lines in said.items():
            with self.subTest(command=command), mock.patch.dict(os.environ, {"COLUMNS": "200"}):
                code, out, err = run([*command, "--help"])
                self.assertEqual((code, err), (0, ""))
                words = " " + " ".join(out.split()) + " "
                for line in lines:          # as whole words: nothing run on before or after
                    self.assertIn(f" {line} ", words)

    def test_each_option_left_out_is_make_case_s_own_default(self):
        stand_ins = {name: (name,) for name in cli._DEFAULTS}       # not text, so argparse takes each as it is
        with mock.patch.dict(cli._DEFAULTS, stand_ins):
            args = cli._parser().parse_args(["case", "1"])
        lists = {"include": [], "exclude": []}     # names given one at a time, so none given is an empty list
        self.assertEqual({name: getattr(args, name) for name in stand_ins}, {**stand_ins, **lists})
        self.assertEqual({name: tuple(cli._DEFAULTS[name]) for name in lists}, {"include": (), "exclude": ()})
        self.assertEqual(set(cli._DEFAULTS), set(casefile.OPTIONS))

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

    def test_a_saved_clue_an_own_name_decides_is_refused(self):
        # a hand-made case whose clue next to a name containing A is met by the killer's own name, Maxwell, as well, as a
        # file from before #52 might hold one: one line, in prove's words, and exit 1
        import test_casefile
        text = test_casefile.edited(test_casefile.set_to("rules", 2, ["next_to", "contains", "A", True]))
        path = self.write("own-name.json", text)
        self.assertEqual(run(["check", path]), (1, "", f"wrong-person: {path}: rule 3 is about who is next to the killer, "
                                                       "and the killer's own name, 'Maxwell', fits it too\n"))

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
        self.refused(["case", "1", "--riddle-clues", "1", "1000000000"], 2,
                     "argument --riddle-clues: must be at most 9 digits long, got 10")
        self.refused(["case", "1", "--shape", "1", "1", "1", "1000000000"], 2,
                     "argument --shape: must be at most 9 digits long, got 10")
        self.refused(["case", "1", "--shape", "1", "1", "1", "999999999"], 1,
                     "--shape asks for a board of 999999999 names, and the command builds at most 400")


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

    def test_an_endless_file_is_refused_and_read_no_further_than_one_byte_past_the_limit(self):
        # A stand-in for an endless file such as /dev/zero: it fails the test, safely, if it is read without a size or
        # past the limit and one byte, so no run of the suite reads a real endless file (one did, and ran out of memory)
        most = cli._MOST_BYTES + 1
        real = open
        reads = []

        class Endless:
            def __init__(self):
                self.given = 0

            def __enter__(self):
                return self

            def __exit__(self, *raised):
                return False

            def read(self, size=-1):
                if size is None or size < 0 or self.given + size > most:
                    raise AssertionError(f"read {size!r} more bytes after {self.given}: the read has no bound")
                self.given += size
                reads.append(size)
                return b"0" * size

        def opened(path, *rest, **named):
            return Endless() if path == "endless" else real(path, *rest, **named)

        with mock.patch.object(cli, "open", opened, create=True):
            for argv in (["check", "endless"], ["show", "endless"], ["case", "1", "--riddle-table", "endless"],
                         ["case", "1", "--name-pool", "endless"]):
                with self.subTest(argv=argv):
                    reads.clear()
                    self.refused(argv, 1, "endless is longer than 1 MiB (1048576 bytes), the most the command reads")
                    self.assertEqual(sum(reads), most)

    def test_objects_side_by_side_are_not_nesting(self):
        # Forty riddles written as objects, one after another: each brace closes what it opened, so the table is one
        # list deep in one object, however many there are
        table = dict(SMALL_TABLE, **{f"Q{chr(97 + at // 26)}{chr(97 + at % 26)}": [{"riddle": f"the one who keeps shop {at}"}]
                                     for at in range(40)})
        path = self.write("side-by-side.json", json.dumps(table))
        saved = self.write("side-by-side-case.json", ran("case", "0", "--riddle-table", str(self.table), "--shape", *SMALL_SHAPE)[1])
        self.assertEqual(run(["check", saved, "--riddle-table", path]),
                         (0, f"{saved}: proved; not rebuilt: the riddle table differs from the one this case was made from\n", ""))

    def test_a_file_is_parsed_as_utf_8_only_after_its_nesting_is_counted(self):
        # json reads bytes in UTF-16 or UTF-32 as well, where the count sees other brackets: U+0122 holds the byte of a
        # quote, so the count took 100000 brackets for text in a string. Each file is read as UTF-8 only, and refused
        deep = '["\u0122", ' + "[" * 100000 + "]" * 100000 + "]"
        for coding in ("utf-16-le", "utf-16-be", "utf-32-le"):
            path = self.write(f"deep-{coding}.json", deep.encode(coding))
            name = Path(path).name
            for argv, says in ((["check", path], f"{path}: a saved case must "), (["show", path], f"{path}: a saved case must "),
                               (["case", "1", "--riddle-table", path], f"{name}: "), (["case", "1", "--name-pool", path], f"{name}: ")):
                with self.subTest(coding=coding, argv=argv[:3]):
                    self.refused(argv, 1, says)
        path = self.write("deep-utf-16-le.json", deep.encode("utf-16-le"))      # the file as it was found, word for word
        self.refused(["check", path], 1, f"{path}: a saved case must be JSON: Expecting value: line 1 column 2 (char 1)")
        self.refused(["case", "1", "--name-pool", path], 1, "deep-utf-16-le.json: Expecting value: line 1 column 2 (char 1)")

    def test_nothing_is_written_on_the_way_and_no_temporary_folder_is_needed(self):
        # Made from the bytes read, in memory: with no temporary folder to be had, case and check work as before
        small = ("--riddle-table", str(self.table), "--name-pool", str(self.pool), "--shape", *SMALL_SHAPE)
        saved = self.write("no-temporary.json", ran("case", "0", *small)[1])
        nowhere = self.write("not-a-folder", "")
        with mock.patch.object(tempfile, "tempdir", nowhere), mock.patch.object(os, "mkdir", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            self.assertEqual(run(["case", "0", *small]), ran("case", "0", *small))
            self.assertEqual(run(["case", "1"]), ran("case", "1"))
            self.assertEqual(run(["check", saved, *small[:4]]),
                             (0, f"{saved}: proved, and rebuilt the same from seed 0\n", ""))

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
            self.refused([command, big], 1, f"{big}: names must be a list of names, got a list of 401, and a saved case holds "
                                            "at most 400")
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
        self.assertEqual(run([*self.small_case, "-o", str(out)]), (0, "", ""))
        self.assertEqual(out.read_bytes(), ran(*self.small_case)[1].encode("ascii"))
        self.assertEqual(self.leftovers(), [])
        # the file of its own is named by 16 hex digits, in the folder of the file to write
        linked = []
        real = os.link
        with mock.patch.object(os, "link", side_effect=lambda own, path: linked.append(own) or real(own, path)):
            self.assertEqual(run([*self.small_case, "-o", str(self.where / "named.json")]), (0, "", ""))
        self.assertRegex(linked[0], "^" + re.escape(str(self.where)) + r"/\.wrong-person-[0-9a-f]{16}\.part$")
        # its mode is what the system's umask makes of a new file, as open would give it
        mask = os.umask(0)
        os.umask(mask)
        self.assertEqual(out.stat().st_mode & 0o777, 0o666 & ~mask)

    def test_an_interrupted_write_leaves_no_file(self):
        # the shipped case: open is stood in for here, and the small table is read with open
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
            self.refused([*self.small_case, "-o", str(out)], 1, f"{out} is there already, and -o writes only a new file")
        self.assertEqual(out.read_bytes(), b"theirs")
        self.assertEqual(self.leftovers(), [])

    def test_a_link_that_fails_leaves_nothing(self):
        out = self.where / "unlinked.json"
        with mock.patch.object(cli.os, "link", side_effect=OSError(errno.EMLINK, "Too many links")):
            self.refused([*self.small_case, "-o", str(out)], 1, f"cannot write {out}: Too many links; nothing was left there")
        self.assertFalse(out.exists())
        self.assertEqual(self.leftovers(), [])

    def test_with_no_hard_links_o_makes_the_file_new_and_writes_it_whole(self):
        mask = os.umask(0)
        os.umask(mask)
        for number in sorted(cli._NO_LINKS):
            with self.subTest(errno=errno.errorcode[number]):
                out = self.where / f"no-links-{number}.json"
                with mock.patch.object(cli.os, "link", side_effect=OSError(number, os.strerror(number))):
                    self.assertEqual(run([*self.small_case, "-o", str(out)]), (0, "", ""))
                self.assertEqual(out.read_bytes(), ran(*self.small_case)[1].encode("ascii"))
                self.assertEqual(out.stat().st_mode & 0o777, 0o666 & ~mask)
                self.assertEqual(self.leftovers(), [])
        self.assertEqual(cli._NO_LINKS, {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP})

    def test_with_no_hard_links_a_name_taken_is_left_as_it_is(self):
        out = self.where / "no-links-taken.json"

        def taken_first(source, target):
            Path(target).write_bytes(b"theirs")
            raise OSError(errno.ENOTSUP, "Operation not supported")
        with mock.patch.object(cli.os, "link", taken_first):
            self.refused([*self.small_case, "-o", str(out)], 1, f"{out} is there already, and -o writes only a new file")
        self.assertEqual(out.read_bytes(), b"theirs")
        self.assertEqual(self.leftovers(), [])

    def test_a_file_that_cannot_be_taken_away_is_let_be(self):
        # Taking a file away again is done when it can be: a removal that fails leaves the write's own outcome
        out = self.where / "kept-part.json"
        refused = PermissionError(errno.EACCES, "Permission denied")
        with mock.patch.object(cli.os, "remove", side_effect=refused):
            self.assertEqual(run([*self.small_case, "-o", str(out)]), (0, "", ""))
        for part in self.leftovers():
            (self.where / part).unlink()
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(cli, "open", side_effect=full, create=True), mock.patch.object(cli.os, "remove", side_effect=refused):
            with self.assertRaises(OSError) as raised:
                cli._write_whole(str(self.where / "kept-whole.json"), b"{}")
        self.assertIs(raised.exception, full)

    def test_with_no_hard_links_a_write_that_does_not_end_leaves_no_file(self):
        # the shipped case: open is stood in for here, and the small table is read with open
        real = open
        for stop, says in ((KeyboardInterrupt(), None), (OSError(errno.ENOSPC, "No space left on device"),
                                                         "No space left on device; nothing was left there")):
            out = self.where / f"no-links-stopped-{type(stop).__name__}.json"
            opened = []

            class Stopped:
                """The second file the command opens, the one at -o's own name, is cut off part way."""
                def __init__(self, *args):
                    self.file = real(*args)
                    opened.append(self)

                def __enter__(self):
                    return self

                def __exit__(self, *raised):
                    self.file.close()

                def write(self, data):
                    if len(opened) < 2:
                        return self.file.write(data)
                    self.file.write(data[:10])
                    self.file.flush()
                    raise stop
            with self.subTest(stop=type(stop).__name__), mock.patch.object(cli, "open", Stopped, create=True), \
                    mock.patch.object(cli.os, "link", side_effect=OSError(errno.ENOTSUP, "Operation not supported")):
                if says is None:
                    with self.assertRaises(KeyboardInterrupt):
                        run(["case", "1", "-o", str(out)])
                else:
                    self.refused(["case", "1", "-o", str(out)], 1, f"cannot write {out}: {says}")
                self.assertEqual(len(opened), 2)
                self.assertFalse(out.exists())
                self.assertEqual(self.leftovers(), [])

    def test_o_must_name_a_file(self):
        self.refused([*self.small_case, "-o", ""], 1, "-o must name a file, and it names none")
        self.assertEqual(self.leftovers(), [])

    def test_standard_output_that_is_closed(self):
        path = self.write("closed.json", ran(*self.small_case)[1])
        for argv in (self.small_case, ["check", path], ["show", path], ["--help"]):
            with self.subTest(argv=argv[0]):
                err = io.StringIO()
                self.assertEqual(run_on(None, err, argv), 1)
                self.assertEqual(err.getvalue(), "wrong-person: cannot write to standard output: it is closed\n")

    def test_standard_output_on_a_full_device(self):
        path = self.write("full-out.json", ran(*self.small_case)[1])
        for argv in (self.small_case, ["check", path], ["show", path], ["case", "--help"]):
            for on in ("write", "flush"):
                with self.subTest(argv=argv[0], on=on):
                    err = io.StringIO()
                    self.assertEqual(run_on(Unwritable(OSError(errno.ENOSPC, "No space left on device"), on), err, argv), 1)
                    self.assertEqual(err.getvalue(), "wrong-person: cannot write to standard output: No space left on device\n")

    def test_standard_output_on_a_broken_pipe_is_told_and_then_points_at_nothing(self):
        path = self.write("piped.json", ran(*self.small_case)[1])
        for argv in (self.small_case, ["check", path], ["show", path], ["--help"]):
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
        closed = io.StringIO()
        closed.close()                          # closed inside Python: its write raises ValueError, not OSError
        for stderr in (None, Unwritable(broken), Unwritable(broken, "flush"), closed):
            with self.subTest(stderr=type(stderr).__name__):
                self.assertEqual(run_on(io.StringIO(), stderr, ["case"]), 2)
                self.assertEqual(run_on(io.StringIO(), stderr, ["case", "-1"]), 1)
                self.assertEqual(run_on(None, stderr, self.small_case), 1)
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


class ByHand(unittest.TestCase):
    """Small things made by hand: quick, so they are the first a fault meets."""

    def test_why_is_the_system_s_words_or_else_the_error_s_own(self):
        self.assertEqual(cli._why(OSError(errno.ENOSPC, "No space left on device")), "No space left on device")
        self.assertEqual(cli._why(OSError("no words from the system")), "no words from the system")
        self.assertEqual(cli._why(ValueError("held back")), "held back")


if __name__ == "__main__":
    unittest.main()
