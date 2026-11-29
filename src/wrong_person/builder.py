"""
builder.py - builds a chapter's board: the names on it, the people named by riddle, and the killer.

The names that fill a board come from a pool, names.json beside this file unless the
caller gives another. No name on a board may be a near-twin of a person named by
riddle on it (near_twins), so a riddle points at one name only.
"""
import json
import os
from pathlib import Path

from . import wording


def _kind(given):
    """The name of what came, for a message: its type's name, never the value."""
    return type(given).__name__


def load_names(path=None):
    """Read a name pool -> a tuple of names, in the file's order, with accents taken off.

    With no `path` it reads the names.json shipped beside this file. A pool is a JSON
    object with a list of names under "names"; other keys are notes for people and are
    left alone. Each name must pass the name rule (wording.name_problem), and no two
    may be one name in plain letters. A file that is not UTF-8 JSON, is nested too
    deeply to read, is not such an object, writes "names" twice, or holds a name that
    breaks these is refused with a ValueError that starts with the file's name and
    gives every problem found. A path that is neither text nor a path (os.PathLike) is
    refused with a ValueError, and a file that cannot be opened raises Python's OSError.
    """
    if path is not None and not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"a name pool's path must be text or a path, got {_kind(path)}")
    path = Path(__file__).with_name("names.json") if path is None else Path(path)
    keys = []

    def remember(pairs):
        keys[:] = [key for key, _ in pairs]     # an object ends after all it holds, so the last one seen is the file's own
        return dict(pairs)

    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=remember)
    except (ValueError, RecursionError) as error:     # not UTF-8, not JSON, or nested too deeply
        raise ValueError(f"{path.name}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("names"), list):
        raise ValueError(f'{path.name}: a name pool is a JSON object with a list of names under "names"')
    if keys.count("names") > 1:                 # JSON would keep the last and say nothing
        raise ValueError(f'{path.name}: "names" is written more than once')
    problems, seen = [], set()
    for name in data["names"]:
        if not isinstance(name, str):
            problems.append(f"names in the pool must be text, got {_kind(name)}")
            continue
        rule = wording.name_problem(name)
        if rule is not None:
            problems.append(f"{name!r} {rule}")
            continue
        plain = wording.fold(name).upper()
        if plain in seen:
            problems.append(f"{name!r} is listed twice in plain letters")
        seen.add(plain)
    if problems:
        raise ValueError(f"{path.name}: " + "; ".join(problems))
    return tuple(wording.fold(name) for name in data["names"])


def near_twins(a, b):
    """Are two names near-twins: in plain capital letters, the same, or one made from the
    other by adding, dropping or changing one letter? ELVIS and ELVIN are, ANN and ANNA,
    JON and JOHN, and ZOE and Zo\\u00eb. Swapped letters do not count: ALEX and AXEL are not.
    A name that is not text is refused with a ValueError."""
    for name in (a, b):
        if not isinstance(name, str):
            raise ValueError(f"names must be text, got {_kind(name)}")
    short, long = sorted((wording.fold(a).upper(), wording.fold(b).upper()), key=len)
    if len(long) == len(short):
        return sum(x != y for x, y in zip(short, long)) <= 1
    return any(long[:at] + long[at + 1:] == short for at in range(len(long)))      # never, when two or more apart
