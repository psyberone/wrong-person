"""
builder.py - builds a chapter's board: the names on it, the people named by riddle, and the killer.

The names that fill a board come from a pool, names.json beside this file unless the
caller gives another. No name on a board may be a near-twin of a person named by
riddle on it (near_twins), so a riddle points at one name only. Every draw comes from
one random.Random made from the seed, through its random() alone, which Python gives
the same on every version, so a seed gives the same board everywhere.
"""
import json
import os
import random
from dataclasses import dataclass
from pathlib import Path

from . import engine, wording

CHAPTER_SHAPE = (2, 2, 12, 4)       # chapters, pages in a chapter, lines on a page, names on a line: 192 names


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
    The file is read once, and its bytes made into the pool by _names_from_bytes.
    """
    if path is not None and not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"a name pool's path must be text or a path, got {_kind(path)}")
    path = Path(__file__).with_name("names.json") if path is None else Path(path)
    return _names_from_bytes(path.read_bytes(), path.name)


def _names_from_bytes(data, name="names.json"):
    """A name pool from the bytes of its file, already read, told as the file `name` -> a tuple of names: what
    load_names gives, or its refusal, word for word. What is not bytes is refused with a ValueError."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(f"a name pool must be bytes, got {_kind(data)}")
    keys = []

    def remember(pairs):
        keys[:] = [key for key, _ in pairs]     # an object ends after all it holds, so the last one seen is the file's own
        return dict(pairs)

    try:
        data = json.loads(wording._text_of(data), object_pairs_hook=remember)
    except (ValueError, RecursionError) as error:     # not UTF-8, not JSON, or nested too deeply
        raise ValueError(f"{name}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("names"), list):
        raise ValueError(f'{name}: a name pool is a JSON object with a list of names under "names"')
    if keys.count("names") > 1:                 # JSON would keep the last and say nothing
        raise ValueError(f'{name}: "names" is written more than once')
    return _pool(data["names"], name)


def _pool(names, where):
    """A list of names checked as a pool -> a tuple of them with accents taken off, or a
    ValueError that starts with `where` and gives every problem found."""
    problems, seen = [], set()
    for name in names:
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
        raise ValueError(f"{where}: " + "; ".join(problems))
    return tuple(wording.fold(name) for name in names)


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


@dataclass(frozen=True)
class Setup:
    """A chapter as build_board made it. `riddles` holds (name, wording.Riddle) for each
    person named by riddle: the victim, the arrested person (`decoy`), then the rest as
    drawn. Every name is on `board`, with its accents taken off. A record cannot be
    changed once made."""
    board: engine.Board
    killer: str
    victim: str
    decoy: str
    riddles: tuple
    seed: int


def _plain(name):
    return wording.fold(name).upper()


def _below(rng, n):
    """A whole number from 0 to n - 1, from random() alone."""
    return min(n - 1, int(rng.random() * n))


def _given(what, names):
    """Names supplied as `what` (include or exclude) -> a tuple of them folded, or a ValueError."""
    if not isinstance(names, (list, tuple)):
        raise ValueError(f"{what} must be a list of names, got {_kind(names)}")
    seen = set()
    for name in names:
        if not isinstance(name, str):
            raise ValueError(f"{what}: names must be text, got {_kind(name)}")
        rule = wording.name_problem(name)
        if rule is not None:
            raise ValueError(f"{what}: {name!r} {rule}")
        if _plain(name) in seen:
            raise ValueError(f"{what}: {name!r} is given twice in plain letters")
        seen.add(_plain(name))
    return tuple(map(wording.fold, names))


def build_board(table, seed, *, shape=CHAPTER_SHAPE, place="US", level="easy",
                include=(), exclude=(), killer=None, killer_initial=None, extras=4, names=None):
    """Build a chapter -> Setup: a board of names in `shape` with the victim, the arrested
    person and `extras` more people named by riddle on it, and the killer.

    `table` is what wording.load_riddles gives. Only riddles that count for `place` (as
    wording.riddles_for says) at `level` or easier are used: "easy" uses easy riddles,
    "medium" easy and medium, "hard" all. `names` is the pool that fills the board
    (load_names() when None). Names in `include` go on the board as ordinary suspects,
    names in `exclude` stay off it, `killer` names the killer (an ordinary suspect too),
    and `killer_initial`, one letter, has the killer drawn among names starting with it.
    A name supplied to be on the board (included, or the killer) wins: a person named by
    riddle who is that name or its near-twin, or a riddle that keeps it off, is not used.
    An excluded name is only kept off: no person of that name is drawn, and nothing else
    gives way to it. Every name is taken with its accents off. `seed` is a whole number,
    0 or more.

    The victim is drawn among people with a riddle that may name a victim, and their
    riddle among those riddles; then the arrested person likewise, among people with a
    riddle that may name the arrested person; then the extras, among everyone left and
    all their riddles. A person who is a near-twin of, or kept off by, anyone drawn, or
    whose riddle keeps off anyone drawn, is passed over. The draw does not search: a seed
    whose draw falls short is refused, and another seed may build, or none may. The rest of
    the board is filled from the pool, less every name used, excluded, kept off by a
    drawn riddle, or a near-twin of a person named by riddle; then all are shuffled.
    The killer is never a person named by riddle.

    Anything of the wrong kind or out of range is refused with a ValueError that starts
    by naming it, and so are a pool or a table with too few names to fill the board.
    """
    if type(seed) is not int or seed < 0:       # Random(-1) is Random(1): a negative seed would repeat its positive's board
        got = seed if type(seed) is int else _kind(seed)
        raise ValueError(f"seed must be a whole number 0 or more, got {got}")
    shape = engine._sizes(shape)
    if not isinstance(place, str):
        raise ValueError(f"place must be text, got {_kind(place)}")
    wrong = wording._code_problem(place)
    if wrong is not None:
        raise ValueError(f"place: {wrong}")
    if level not in wording.LEVELS:
        got = repr(level) if isinstance(level, str) else _kind(level)
        raise ValueError(f"level must be 'easy', 'medium' or 'hard', got {got}")
    if type(extras) is not int or extras < 0:
        got = extras if type(extras) is int else _kind(extras)
        raise ValueError(f"extras must be a whole number 0 or more, got {got}")
    include, exclude = _given("include", include), _given("exclude", exclude)
    included = {_plain(name) for name in include}
    for name in exclude:
        if _plain(name) in included:
            raise ValueError(f"{name!r} is both included and excluded")
    if killer is not None:
        if not isinstance(killer, str):
            raise ValueError(f"killer must be a name or None, got {_kind(killer)}")
        rule = wording.name_problem(killer)
        if rule is not None:
            raise ValueError(f"killer: {killer!r} {rule}")
        killer = wording.fold(killer)
        if _plain(killer) in {_plain(name) for name in exclude}:
            raise ValueError(f"killer: {killer!r} is also excluded")
        if killer_initial is not None:
            raise ValueError("killer and killer_initial cannot both be given")
    if killer_initial is not None:
        if not (isinstance(killer_initial, str) and len(killer_initial) == 1
                and killer_initial.isascii() and killer_initial.isalpha()):
            got = repr(killer_initial) if isinstance(killer_initial, str) else _kind(killer_initial)
            raise ValueError(f"killer_initial must be one letter A to Z, got {got}")
        killer_initial = killer_initial.upper()
    if names is None:
        names = load_names()
    elif not isinstance(names, (list, tuple)):
        raise ValueError(f"names must be a list of names, got {_kind(names)}")
    else:
        names = _pool(names, "names")
    supplied = include                  # the ordinary suspects the caller names: those included, and the killer
    if killer is not None and _plain(killer) not in included:
        supplied += (killer,)
    total, riddled = shape[0] * shape[1] * shape[2] * shape[3], 2 + extras
    needed = riddled + max(1, len(supplied))
    if total < needed:
        raise ValueError(f"shape {shape} holds {total} name{'' if total == 1 else 's'}, but the board needs at least "
                         f"{needed}: {riddled} named by riddle and {needed - riddled} more")

    # the people who may be named by riddle, in the order of their names, each with the riddles they may have
    counted = wording.riddles_for(table, place)
    for name in counted:
        if not isinstance(name, str):
            raise ValueError(f"names in the riddle table must be text, got {_kind(name)}")
        rule = wording.name_problem(name)
        if rule is not None:
            raise ValueError(f"the riddle table: {name!r} {rule}")
    on_board = {_plain(name) for name in supplied}      # a riddle may not keep these off; an excluded name is off anyway
    taken = on_board | {_plain(name) for name in exclude}
    allowed = wording.LEVELS[:wording.LEVELS.index(level) + 1]
    people = []
    for name in sorted(counted, key=_plain):
        usable = [riddle for riddle in counted[name] if riddle.level in allowed
                  and not any(_plain(off) in on_board for off in riddle.keep_off)]
        if usable and _plain(name) not in taken and not any(near_twins(name, given) for given in supplied):
            people.append((wording.fold(name), usable))
    if len(people) < riddled:
        raise ValueError(f"the riddle table has {len(people)} people for {place} at {level}, and a board needs {riddled}")
    victims = [at for at, (_, usable) in enumerate(people) if any(riddle.victim for riddle in usable)]
    if not victims:
        raise ValueError(f"the riddle table has no riddle for {place} at {level} that may name a victim")
    arrestable = [at for at, (_, usable) in enumerate(people) if any(riddle.arrested for riddle in usable)]
    if not arrestable:
        raise ValueError(f"the riddle table has no riddle for {place} at {level} that may name the arrested person")
    if arrestable == victims and len(victims) == 1:        # whoever is drawn as the victim leaves no one to arrest
        only = people[victims[0]][0]
        raise ValueError(f"the riddle table has no riddle for {place} at {level} that may name the arrested person but "
                         f"those of {only!r}, who is the only one who may be the victim")

    rng = random.Random(seed)
    name, usable = people.pop(victims[_below(rng, len(victims))])
    usable = [riddle for riddle in usable if riddle.victim]
    drawn = [(name, usable[_below(rng, len(usable))])]

    def draw(name, riddle):             # the person is drawn, unless they clash with anyone drawn before them
        if not any(near_twins(name, other) or _plain(name) in map(_plain, chosen.keep_off)
                   or _plain(other) in map(_plain, riddle.keep_off) for other, chosen in drawn):
            drawn.append((name, riddle))

    def short():
        return ValueError(f"seed {seed}'s draw found only {len(drawn)} of the {riddled} people needed from the riddle "
                          f"table for {place} at {level} who can share a board; the draw does not search, so another "
                          "seed may build one, or none may")

    # the arrested person, drawn among those left who may be arrested: the list of them is made once, and each person
    # passed over leaves it, so the draw takes time in step with the table. Its order is theirs among the people left,
    # so the draw is the one it would be if the list were made again each time
    open_ = [at for at, (_, usable) in enumerate(people) if any(riddle.arrested for riddle in usable)]
    passed = set()
    while len(drawn) == 1:
        if not open_:
            raise short()
        at = open_.pop(_below(rng, len(open_)))
        passed.add(at)
        name, usable = people[at]
        usable = [riddle for riddle in usable if riddle.arrested]
        draw(name, usable[_below(rng, len(usable))])
    people = [person for at, person in enumerate(people) if at not in passed]
    while len(drawn) < riddled:
        if not people:
            raise short()
        name, usable = people.pop(_below(rng, len(people)))
        draw(name, usable[_below(rng, len(usable))])

    # the fill: the pool less every name used, excluded, kept off, or a near-twin of a person named by riddle
    named = [name for name, _ in drawn]
    taken |= {_plain(off) for _, riddle in drawn for off in riddle.keep_off}     # each person is their own near-twin
    left = [name for name in sorted(names) if _plain(name) not in taken
            and not any(near_twins(name, person) for person in named)]
    wanted = total - len(named) - len(supplied)
    if len(left) < wanted:
        raise ValueError(f"the name pool has {len(left)} names left for {wanted} places")
    fill = []
    starters = [at for at, name in enumerate(left) if killer_initial is not None and name.startswith(killer_initial)]
    if starters and wanted:
        fill.append(left.pop(starters[_below(rng, len(starters))]))
    while len(fill) < wanted:
        fill.append(left.pop(_below(rng, len(left))))
    order = named + list(supplied) + fill
    for at in range(len(order) - 1, 0, -1):
        other = _below(rng, at + 1)
        order[at], order[other] = order[other], order[at]
    board = engine.Board(order, shape)

    if killer is None:
        ordinary = [name for name in board.names if name not in named
                    and (killer_initial is None or name.startswith(killer_initial))]
        if not ordinary:
            raise ValueError(f"killer_initial: no name starting with {killer_initial} can go on this board")
        killer = ordinary[_below(rng, len(ordinary))]
    return Setup(board, killer, drawn[0][0], drawn[1][0], tuple(drawn), seed)
