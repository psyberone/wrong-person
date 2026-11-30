"""Every test module imports with nothing read and nothing built.

A test module that reads the riddle table, or builds a board or a case, while it is imported stops loading when that
file or that code is broken: every test in it is lost, not only the ones that need the table, and the planted-fault
runner cannot judge a fault in the file at all. So each test module is imported here with the package's loaders, its
builders and the reading of any file through pathlib made to fail.
"""
import contextlib
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from wrong_person import builder, clues, wording

HERE = Path(__file__).resolve().parent
# What reads a data file or builds a board or a case. A record made by hand (an engine.Board, an engine.Rule, a
# wording.Riddle) is neither, and may be made at import.
BARRED = ((wording, "load_riddles"), (builder, "load_names"), (builder, "build_board"), (clues, "make_case"),
          (clues, "prove"), (Path, "read_text"), (Path, "read_bytes"), (Path, "open"))


def barred(*args, **kwargs):
    raise AssertionError("a test module read a file, or built a board or a case, while it was imported")


class Imports(unittest.TestCase):
    def test_every_test_module_imports_with_nothing_read_or_built(self):
        modules = sorted(HERE.glob("test_*.py"))
        self.assertIn(Path(__file__).resolve(), modules)
        for path in modules:
            with self.subTest(module=path.name), contextlib.ExitStack() as stack:
                for owner, name in BARRED:
                    stack.enter_context(mock.patch.object(owner, name, barred))
                spec = importlib.util.spec_from_file_location(f"imported_bare_{path.stem}", path)
                spec.loader.exec_module(importlib.util.module_from_spec(spec))


if __name__ == "__main__":
    unittest.main()
