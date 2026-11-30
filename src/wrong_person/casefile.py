"""
casefile.py - a proved case as saved text, and saved text read back into a proved case.

The saved form is one JSON object that engine.case_from_json can still read: the board and
the rules are read back by the engine's own reader, and the other keys say who is who, give
each riddle whole, and say how to make the case again: the options make_case was given and
the SHA-256 of the riddle table file and the name pool file it was made from.

The text is the same on every Python: its keys come in a fixed order, it is indented by one
space, it holds ASCII only (an accent is written as a \\u escape, so the bytes do not hang on
the system's encoding), and it ends with one newline. Reading is strict, as the form is this
package's own, and nothing is handed back that clues.prove has not passed on what was read.
"""
import dataclasses
import hashlib
import json
import re
from dataclasses import dataclass

from . import clues, engine, wording

FORMAT = 1
KEYS = ("format", "shape", "names", "rules", "killer", "victim", "decoy", "riddles", "seed", "made_with", "tables")
# The options make_case was given, the keys of made_with in this order
OPTIONS = ("clues", "riddles", "shape", "place", "level", "include", "exclude", "killer", "killer_initial")
TABLES = ("riddles", "names")           # the riddle table file and the name pool file, by their SHA-256
MARKS = tuple(field.name for field in dataclasses.fields(wording.Riddle))      # a riddle saved whole: its text and every mark
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Saved:
    """A case as it is saved. `case` is a clues.Case. `made_with` holds (key, value) for each of OPTIONS, in that order,
    with a list of values as a tuple; `tables` holds ("riddles", digest) and ("names", digest), each digest the SHA-256
    of a file's bytes in lower-case hex. A record cannot be changed once made."""
    case: clues.Case
    made_with: tuple
    tables: tuple


def _kind(given):
    """The name of what came, for a message: its type's name, never the value."""
    return type(given).__name__


def _json_kind(value):
    """The kind of a value read from JSON, in the words of JSON, for a message."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    return {int: "a whole number", float: "a number with a point", str: "text", list: "a list"}.get(type(value), "an object")


def digest(data):
    """The SHA-256 of some bytes, in lower-case hex. Anything but bytes is refused with a ValueError."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(f"data to digest must be bytes, got {_kind(data)}")
    return hashlib.sha256(data).hexdigest()


def _text(saved):
    """The saved text of a record whose case is proved, or a ValueError when made_with or tables are not laid out as
    Saved says, or hold what JSON cannot write."""
    for what, pairs, keys in (("made_with", saved.made_with, OPTIONS), ("tables", saved.tables, TABLES)):
        if not (isinstance(pairs, tuple) and all(isinstance(pair, tuple) and len(pair) == 2 for pair in pairs)
                and [key for key, _ in pairs] == list(keys)):
            raise ValueError(f"the saved {what} must be a tuple of (key, value) pairs for {', '.join(keys)}, in that order")
    case = saved.case
    data = {"format": FORMAT, "shape": list(case.board.shape), "names": list(case.board.names),
            "rules": [rule.to_list() for rule in case.rules], "killer": case.killer, "victim": case.victim,
            "decoy": case.decoy, "riddles": [[name, {mark: getattr(riddle, mark) for mark in MARKS}]
                                             for name, riddle in case.riddles],
            "seed": case.seed, "made_with": dict(saved.made_with), "tables": dict(saved.tables)}
    try:
        return json.dumps(data, indent=1, ensure_ascii=True, allow_nan=False) + "\n"
    except (TypeError, ValueError) as error:        # a value JSON has no form for, or a number too long to write
        raise ValueError(f"the saved case cannot be written as JSON: {error}") from error


def save(saved):
    """A Saved record as text -> str, the same on every Python.

    The case is proved first (clues.prove, whose refusal is passed on in its words), and the text is read back as load
    reads it, which must give the same record: so save never writes text that load would refuse, or read otherwise.
    A record that is not a Saved is refused with a ValueError naming its kind.
    """
    if not isinstance(saved, Saved):
        raise ValueError(f"saved must be a casefile.Saved, got {_kind(saved)}")
    clues.prove(saved.case)
    text = _text(saved)
    back = _read(text)
    for field in ("case", "made_with", "tables"):
        if getattr(back, field) != getattr(saved, field):
            raise ValueError(f"the saved {field} would not read back as it is: a list where a tuple belongs, say")
    return text


def _parts(what, data, keys):
    """A JSON object holds exactly these keys, or a ValueError naming the first one missing, else the first not known."""
    for key in keys:
        if key not in data:
            raise ValueError(f"{what} must hold {key!r}, and it does not")
    for key in data:
        if key not in keys:
            raise ValueError(f"{what} holds {key!r}, which is not one of its parts")


def _want(what, value, check, wanted):
    """A value read from JSON passes `check`, or a ValueError that says what was wanted and what came."""
    problem = check(value)
    if problem is not None:
        raise ValueError(f"{what} must be {wanted}, {problem}")
    return value


def _got(value):
    return f"got {_json_kind(value)}"


def _of(kind):
    """A check that a value is of a Python kind (a bool is not a whole number here) -> what came, or None."""
    return lambda value: None if isinstance(value, kind) and not (kind is int and isinstance(value, bool)) else _got(value)


def _or_null(check):
    return lambda value: None if value is None else check(value)


def _list_of(item, count=None):
    """A check that a value is a list of things that pass `item` (and `count` of them, if given) -> what came, or None."""
    def check(value):
        if not isinstance(value, list):
            return _got(value)
        if count is not None and len(value) != count:
            return f"got a list of {len(value)}"
        for thing in value:
            if item(thing) is not None:
                return f"got a list holding {_json_kind(thing)}"
        return None
    return check


def _digest_text(value):
    if not isinstance(value, str):
        return _got(value)
    return None if _DIGEST.fullmatch(value) else "got text that is not one"


_WHOLE, _TEXT, _LIST, _OBJECT, _BOOL = _of(int), _of(str), _of(list), _of(dict), _of(bool)
_NAMES = _list_of(_TEXT)
# What each option of made_with holds: a check, and the words for what is wanted
_OPTION_KINDS = {"clues": (_WHOLE, "a whole number"), "riddles": (_list_of(_WHOLE, 2), "a list of two whole numbers"),
                 "shape": (_list_of(_WHOLE, 4), "a list of four whole numbers"), "place": (_TEXT, "text"),
                 "level": (_TEXT, "text"), "include": (_NAMES, "a list of names"), "exclude": (_NAMES, "a list of names"),
                 "killer": (_or_null(_TEXT), "a name or null"), "killer_initial": (_or_null(_TEXT), "a letter or null")}
# What each mark of a saved riddle holds
_MARK_KINDS = {"text": (_TEXT, "text"), "places": (_or_null(_NAMES), "a list of codes or null"), "victim": (_BOOL, "true or false"),
               "level": (_TEXT, "text"), "keep_off": (_NAMES, "a list of names"), "who": (_or_null(_TEXT), "text or null")}
# What each part of a saved case holds, but format, made_with and tables, which are read on their own
_PART_KINDS = (("shape", _list_of(_WHOLE, 4), "a list of four whole numbers"), ("names", _NAMES, "a list of names"),
               ("rules", _LIST, "a list of rules"), ("killer", _TEXT, "a name"), ("victim", _TEXT, "a name"),
               ("decoy", _TEXT, "a name"), ("riddles", _LIST, "a list of [name, riddle] pairs"), ("seed", _WHOLE, "a whole number"),
               ("made_with", _OBJECT, "an object"), ("tables", _OBJECT, "an object"))


def _riddle(pair):
    """One saved riddle, [name, {mark: value, ...}] -> (name, wording.Riddle), or a ValueError."""
    if not isinstance(pair, list) or len(pair) != 2:
        got = _json_kind(pair) if not isinstance(pair, list) else f"a list of {len(pair)}"
        raise ValueError(f"riddles must be a list of [name, riddle] pairs, got {got} in it")
    name, marks = pair
    _want("the name of a riddle", name, _TEXT, "text")
    what = f"the riddle for {name!r}"
    _want(what, marks, _OBJECT, "an object")
    _parts(what, marks, MARKS)
    for mark in MARKS:
        _want(f"{what}: {mark}", marks[mark], *_MARK_KINDS[mark])
    places = marks["places"]
    return name, wording.Riddle(marks["text"], None if places is None else tuple(places), marks["victim"], marks["level"],
                                tuple(marks["keep_off"]), marks["who"])


def _read(text):
    """load, but for the name it is called by: save reads its own text back through this."""
    if isinstance(text, (bytes, bytearray)):
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"a saved case must be UTF-8 text: {error}") from error
    elif not isinstance(text, str):
        raise ValueError(f"a saved case must be text or bytes, got {_kind(text)}")
    twice = []

    def remember(pairs):
        keys = [key for key, _ in pairs]
        twice.extend(key for key in keys if keys.count(key) > 1)        # JSON would keep the last and say nothing
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=remember)
    except (ValueError, RecursionError) as error:       # not JSON, nothing at all, or nested too deeply to read
        raise ValueError(f"a saved case must be JSON: {error}") from error
    if twice:
        raise ValueError(f"a saved case holds each key once in each object, got {twice[0]!r} twice")
    _want("a saved case", data, _OBJECT, "a JSON object")
    _parts("a saved case", data, KEYS)
    if _want("format", data["format"], _WHOLE, "a whole number") != FORMAT:
        raise ValueError(f"the case is saved in format {data['format']}, and only format {FORMAT} can be read")
    for key, check, wanted in _PART_KINDS:
        _want(key, data[key], check, wanted)
    made, tables = data["made_with"], data["tables"]
    _parts("made_with", made, OPTIONS)
    for key in OPTIONS:
        _want(f"made_with: {key}", made[key], *_OPTION_KINDS[key])
    _parts("tables", tables, TABLES)
    for key in TABLES:
        _want(f"tables: {key}", tables[key], _digest_text, "a SHA-256 digest, 64 hex digits in lower case")
    riddles = tuple(_riddle(pair) for pair in data["riddles"])
    board, rules = engine.case_from_json(text)      # the engine's own reader, for the board and the rules
    case = clues.prove(clues.Case(board, tuple(rules), data["killer"], data["victim"], data["decoy"], riddles, data["seed"]))

    # made_with must agree with the case it says it made: held on the proved case, so a note is last and the rest are clues
    told = case.rules[:-1]
    if made["clues"] != len(told):
        raise ValueError(f"made_with says {made['clues']} clues, and the case holds {len(told)}")
    if tuple(made["shape"]) != board.shape:
        raise ValueError(f"made_with says the shape {made['shape']}, and the board's shape is {list(board.shape)}")
    said, (low, high) = sum(rule.match == "is" for rule in told), made["riddles"]
    if not low <= said <= high:
        raise ValueError(f"the case holds {said} riddle clue{'' if said == 1 else 's'}, outside made_with's {low} to {high}")
    return Saved(case, tuple((key, tuple(made[key]) if isinstance(made[key], list) else made[key]) for key in OPTIONS),
                 tuple((key, tables[key]) for key in TABLES))


def load(text):
    """Read a saved case -> Saved, proved by clues.prove on what was read.

    `text` is str, or UTF-8 bytes. Refused with a ValueError that says what is wrong: anything else; bytes that are not
    UTF-8; text that is not JSON (an empty file among it) or is nested too deeply to read; a key written twice in any
    object at any depth; what is not an object; a key missing or not known, in the case, in made_with, in tables or in
    a riddle; a format other than FORMAT; any part of the wrong kind, naming the kind that came; a board or a rule that
    engine.case_from_json refuses, in its words; a case clues.prove refuses, in its words; and made_with that disagrees
    with the case: its count of clues, its shape, or a count of riddle clues outside its quota.
    """
    return _read(text)
