"""On GitHub the mutation check runs in parts, and a module that no part ran must not drop out of the count unseen.

mutmut's summary passes over a module it has no record of, so the rate would be taken over the rest and could still
read high. tools/mutation_parts.py is run before the summary is made, and refuses a module with no record or with a
mutant that has no result. These are its tests.
"""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "mutation_parts.py"
KEPT = ("no part sent back its record (mutants/src/wrong_person/wording.py.meta is missing; a part's records are kept "
        "one day, so after that every part must be run again: Re-run all jobs, or a new push)")


def load():
    """The script as a module; it lives outside the package, so it is loaded by path."""
    spec = importlib.util.spec_from_file_location("mutation_parts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(*results, more=None):
    """A module's record as mutmut writes it, with one mutant for each result given (None: never run)."""
    names = [f"wrong_person.shapes.x_sides__mutmut_{number}" for number in range(1, len(results) + 1)]
    return {"exit_code_by_key": dict(zip(names, results)), "type_check_error_by_key": {}, "durations_by_key": {},
            "estimated_durations_by_key": {}, **(more or {})}


class Endless:
    """A file that never ends. Read without a limit, it would fill the memory; read with one, it gives that much."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            raise AssertionError("the whole of an endless file was asked for")
        return b" " * size


class Folder(unittest.TestCase):
    """A small repository in a temporary folder: modules under src/, and their records under mutants/."""

    def setUp(self):
        self.parts = load()
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.root = Path(made.name)
        self.source, self.mutants = self.root / "src", self.root / "mutants"

    def module(self, name, *results, text=None):
        """A module of the package, and its record unless `results` is None or `text` gives the record's own bytes."""
        path = self.source / "wrong_person" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def sides():\n    return 3\n", encoding="utf-8")
        meta = self.mutants / "src" / "wrong_person" / (name + ".meta")
        if results == (None,) and text is None:
            return meta
        meta.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            meta.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        else:
            meta.write_text(json.dumps(record(*results)), encoding="utf-8")
        return meta

    def gaps(self):
        return self.parts.gaps(self.root)


class Gaps(Folder):
    def test_every_module_with_every_mutant_judged_passes(self):
        self.module("engine.py", 1, 0, 33, 36, -9, 1)
        self.module("wording.py", 1)
        self.assertEqual(self.gaps(), [])

    def test_a_module_with_no_mutants_at_all_passes(self):
        """mutmut writes a record with nothing in it for a module it made no mutant in (__init__.py here)."""
        self.module("__init__.py")
        self.module("engine.py", 1)
        self.assertEqual(self.gaps(), [])

    def test_a_module_that_no_part_sent_back_is_refused_by_name(self):
        self.module("engine.py", 1)
        self.module("wording.py", None)
        self.assertEqual(self.gaps(), ["src/wrong_person/wording.py: " + KEPT])

    def test_a_mutant_with_no_result_is_refused_and_the_module_named(self):
        self.module("engine.py", 1, None, 0, None)
        self.module("wording.py", 1)
        self.assertEqual(self.gaps(), ["src/wrong_person/engine.py: 2 of its 4 mutants have no result, "
                                       "the first wrong_person.shapes.x_sides__mutmut_2"])

    def test_every_module_at_fault_is_named_on_a_line_of_its_own_in_order(self):
        self.module("wording.py", None)
        self.module("engine.py", None)
        self.module("clues.py", None, None)
        self.module("cli.py", 1)
        found = self.gaps()
        self.assertEqual([line.split(":")[0] for line in found],
                         ["src/wrong_person/clues.py", "src/wrong_person/engine.py", "src/wrong_person/wording.py"])

    def test_a_module_at_any_depth_is_looked_for_as_mutmut_looks_for_it(self):
        self.module("engine.py", 1)
        self.module("deep/er.py", None)
        self.assertEqual(self.gaps(), ["src/wrong_person/deep/er.py: " + KEPT.replace("wording.py", "deep/er.py")])

    def test_a_file_that_is_not_python_needs_no_record(self):
        self.module("engine.py", 1)
        (self.source / "wrong_person" / "riddles.json").write_text("[]", encoding="utf-8")
        self.assertEqual(self.gaps(), [])

    def test_with_no_module_at_all_nothing_was_tested_and_that_is_refused(self):
        self.assertEqual(self.gaps(), ["there is no Python file under src/, so nothing was mutation tested"])
        (self.source / "wrong_person").mkdir(parents=True)
        (self.source / "wrong_person" / "riddles.json").write_text("[]", encoding="utf-8")
        self.assertEqual(len(self.gaps()), 1)

    def test_a_result_that_is_not_an_exit_status_counts_as_none(self):
        for result in ("1", 1.0, True, [1], {}):
            with self.subTest(result=result):
                self.module("engine.py", 1, result)
                self.assertEqual(self.gaps(), ["src/wrong_person/engine.py: 1 of its 2 mutants have no result, "
                                               "the first wrong_person.shapes.x_sides__mutmut_2"])

    def test_a_record_that_cannot_be_read_as_one_is_refused(self):
        for text, said in (("{", "is not JSON"), ("", "is not JSON"), ("[" * 100_000, "is not JSON"),
                           (b"\xff\xfe{}", "is not JSON"), ("[]", "holds no results"), ("{}", "holds no results"),
                           ('{"exit_code_by_key": []}', "holds no results"), ('{"exit_code_by_key": null}', "holds no results")):
            with self.subTest(text=text[:12]):
                self.module("engine.py", text=text)
                self.assertEqual(self.gaps(), [f"src/wrong_person/engine.py: its record mutants/src/wrong_person/engine.py.meta {said}"])

    def test_a_record_that_is_a_folder_is_refused(self):
        meta = self.module("engine.py", None)
        meta.mkdir(parents=True)
        found = self.gaps()
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("src/wrong_person/engine.py: its record mutants/src/wrong_person/engine.py.meta "
                                            "could not be read"), found[0])

    def test_a_record_is_read_to_its_limit_and_no_further(self):
        self.assertEqual(self.parts.MOST_BYTES, 16 * 1024 * 1024)
        fits = json.dumps(record(1, 0))
        self.module("engine.py", text=fits)
        self.assertEqual(self.parts.gaps(self.root, most=len(fits)), [])
        self.assertEqual(self.parts.gaps(self.root, most=len(fits) - 1),
                         [f"src/wrong_person/engine.py: its record mutants/src/wrong_person/engine.py.meta is larger than "
                          f"{len(fits) - 1} bytes"])

    def test_an_endless_record_is_not_read_to_its_end(self):
        self.module("engine.py", 1)
        with mock.patch.object(self.parts, "open", create=True, return_value=Endless()):
            self.assertEqual(self.gaps(), ["src/wrong_person/engine.py: its record mutants/src/wrong_person/engine.py.meta "
                                           "is larger than 16777216 bytes"])

    def test_a_folder_named_like_a_module_needs_no_record(self):
        self.module("engine.py", 1)
        (self.source / "wrong_person" / "odd.py").mkdir()
        self.assertEqual(self.gaps(), [])

    def test_a_record_in_any_encoding_but_plain_utf8_is_refused(self):
        """mutmut writes its records in UTF-8 with no mark at the start; one with a byte order mark, or in UTF-16, did not
        come from it."""
        text = json.dumps(record(1, 0))
        for name, data in (("utf-8 with a mark", b"\xef\xbb\xbf" + text.encode("utf-8")), ("utf-16", text.encode("utf-16")),
                           ("utf-16-le", text.encode("utf-16-le")), ("utf-32", text.encode("utf-32"))):
            with self.subTest(name=name):
                self.module("engine.py", text=data)
                self.assertEqual(self.gaps(), ["src/wrong_person/engine.py: its record mutants/src/wrong_person/engine.py.meta is not JSON"])

    def test_a_mutant_name_that_is_not_plain_is_quoted_on_one_line_and_can_give_the_runner_no_command(self):
        self.module("engine.py", text=json.dumps({"exit_code_by_key": {"wrong_person.x\n##[error]y": None, "wrong_person.z": 1}}))
        found = self.gaps()
        self.assertEqual(found, ['src/wrong_person/engine.py: 1 of its 2 mutants have no result, the first '
                                 '"wrong_person.x\\n#\\u0023[error]y"'])
        self.assertNotIn("\n", found[0])

    def test_a_name_that_is_not_plain_is_quoted_and_can_give_the_runner_no_command(self):
        self.module("##[error]x.py", None)
        found = self.gaps()
        self.assertEqual(len(found), 1)
        self.assertNotIn("##[", found[0])
        self.assertTrue(found[0].startswith('"src/wrong_person/#'), found[0])


class Settings(unittest.TestCase):
    def test_it_looks_where_mutmut_looks_and_where_mutmut_writes(self):
        parts = load()
        self.assertEqual(parts.SOURCE, Path("src"))                     # from the folder it is run in
        self.assertEqual(parts.MUTANTS, Path("mutants"))
        settings = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^source_paths = (.*)$", settings, re.M), ['["src/"]'])


class Command(Folder):
    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, capture_output=True, text=True, timeout=60)

    def test_the_command_passes_when_every_module_has_its_results(self):
        self.module("engine.py", 1, 0, 1)
        self.module("wording.py", 1)
        self.module("__init__.py")
        ran = self.run_script()
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "every mutant in the 3 modules under src/ has a result (4 mutants)\n")
        self.assertEqual(ran.stderr, "")

    def test_the_command_fails_and_names_each_module_left_out(self):
        self.module("engine.py", 1)
        self.module("wording.py", None)
        self.module("clues.py", 1, None)
        ran = self.run_script()
        self.assertEqual(ran.returncode, 1)
        self.assertEqual(ran.stdout, "")
        self.assertEqual(ran.stderr.splitlines(), [
            "src/wrong_person/clues.py: 1 of its 2 mutants have no result, the first wrong_person.shapes.x_sides__mutmut_2",
            "src/wrong_person/wording.py: " + KEPT,
            "the mutation run is not whole, so its count would leave these modules out"])

    def test_the_command_fails_where_there_is_nothing_to_read(self):
        ran = self.run_script()
        self.assertEqual(ran.returncode, 1)
        self.assertIn("there is no Python file under src/", ran.stderr)
        self.assertNotIn("Traceback", ran.stderr)

    def test_the_command_takes_no_argument(self):
        self.module("engine.py", 1)
        ran = self.run_script("mutants")
        self.assertEqual(ran.returncode, 2)
        self.assertEqual(ran.stderr, "usage: python3 tools/mutation_parts.py\n")
        self.assertEqual(ran.stdout, "")


if __name__ == "__main__":
    unittest.main()
