"""
cli.py - the command, wrong-person: make a case and save it, check a saved case, show one to solve.

    wrong-person case SEED [-o FILE] [options]   a proved case, saved, on standard output or in a new FILE
    wrong-person check FILE                       prove a saved case, and rebuild it when its files are at hand
    wrong-person show FILE                        print a saved case to solve by hand, without its answer

Each option of `case` is the make_case option of the same name, and one not given is make_case's own default. The
saved text is read back with casefile.load, which proves it, and held to the case made, before a byte is written.
check and show read a saved case with casefile.load, so they never take one that is not proved. check and case take
--riddle-table and --name-pool for files other than the shipped ones.

A refusal is one line on standard error that starts "wrong-person: ", never a Python traceback: the exit code is 1
when the package refuses what it was given or standard output cannot be written, and 2 when the command line cannot
be read. The command reads each file it is given once and at most 1 MiB of it, and builds or reads a board of at most
400 names; -o writes a file of its own first and links it into place, so a file is there whole or not at all.
"""
import argparse
import contextlib
import importlib.resources
import inspect
import json
import math
import os
import re
import secrets
import sys
import tempfile

from . import builder, casefile, clues, wording

PROG = "wrong-person"
# make_case's own defaults for the options made_with holds
_DEFAULTS = {name: part.default for name, part in inspect.signature(clues.make_case).parameters.items()
             if name in casefile.OPTIONS}
_NUMBER = re.compile(r"-?[0-9]+")
_MOST_DIGITS = 4300             # the longest whole number every supported Python turns into text and back by default
_MOST_BYTES = 1 << 20           # the most the command reads of a file: 1 MiB; the shipped files are under 6 KB
_MOST_NAMES = 400               # the largest board the command builds or reads: about twice a chapter's 192 names
_QUOTED = 60                    # the most of a value given that a message quotes, before "..."
_PATH = 200                     # the most of a path that a message names, before "..."
_PASSED = 200                   # the most of a message from the package, or from argparse, passed on, before "..."


def _kind(given):
    """The name of what came, for a message: its type's name, never the value."""
    return type(given).__name__


def _cut(text, most):
    """`text`, cut to its first `most` characters and "..." when it is longer."""
    return text if len(text) <= most else text[:most] + "..."


def _named(path):
    """A path as a message names it, cut to _PATH characters."""
    return _cut(path, _PATH)


class _CommandLine(Exception):
    """The command line cannot be read: exit 2."""


class _Parser(argparse.ArgumentParser):
    """A parser whose error is one line, made by main, in place of argparse's usage and its own exit."""

    def error(self, message):
        raise _CommandLine(_cut(message, _PASSED))

    def print_help(self, file=None):
        """--help, written as all the command's output is: a stream that cannot take it is told, not passed over."""
        _put(self.format_help())


def _whole(most):
    """An argparse type: a whole number in the digits 0 to 9, with a minus or not, at most `most` digits long. A
    negative number is taken, so the package refuses it in its own words."""
    def whole(text):
        if not _NUMBER.fullmatch(text):
            raise argparse.ArgumentTypeError(f"must be a whole number, written in the digits 0 to 9, got {_cut(repr(text), _QUOTED)}")
        digits = text.lstrip("-")
        if len(digits) > most:
            raise argparse.ArgumentTypeError(f"must be at most {most} digits long, got {len(digits)}")
        if len(digits) > 1 and digits.startswith("0"):
            raise argparse.ArgumentTypeError(f"a whole number is written without a leading 0, got {_cut(repr(text), _QUOTED)}")
        return int(digits) * (-1 if text.startswith("-") else 1)
    return whole


def _parser():
    parser = _Parser(prog=PROG, description="You've Got the Wrong Person! Computer generated mystery puzzles.")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)
    case = commands.add_parser("case", help="make a case from a seed and save it")
    case.add_argument("seed", metavar="SEED", type=_whole(_MOST_DIGITS), help="the seed, a whole number 0 or more")
    case.add_argument("-o", dest="out", metavar="FILE", help="write the saved case to FILE, which must not be there yet")
    case.add_argument("--clues", type=_whole(9), default=_DEFAULTS["clues"], metavar="N",
                      help="clues before the note (3 to 9)")
    case.add_argument("--riddle-clues", dest="riddles", nargs=2, type=_whole(9), default=_DEFAULTS["riddles"],
                      metavar=("LOW", "HIGH"), help="how many clues may be about a person named by riddle")
    case.add_argument("--shape", nargs=4, type=_whole(9), default=_DEFAULTS["shape"], metavar=("C", "P", "L", "N"),
                      help="chapters, pages in a chapter, lines on a page, names on a line")
    case.add_argument("--place", default=_DEFAULTS["place"], metavar="CODE", help="where the riddles must count")
    case.add_argument("--level", default=_DEFAULTS["level"], help="easy, medium or hard")
    case.add_argument("--include", action="append", default=[], metavar="NAME", help="a name to put on the board")
    case.add_argument("--exclude", action="append", default=[], metavar="NAME", help="a name to keep off the board")
    killer = case.add_mutually_exclusive_group()
    killer.add_argument("--killer", default=_DEFAULTS["killer"], metavar="NAME", help="the killer's name")
    killer.add_argument("--killer-initial", default=_DEFAULTS["killer_initial"], metavar="X",
                        help="the letter the killer's name starts with")
    check = commands.add_parser("check", help="prove a saved case, and rebuild it when its files are at hand")
    check.add_argument("file", metavar="FILE", help="the saved case")
    show = commands.add_parser("show", help="print a saved case to solve by hand")
    show.add_argument("file", metavar="FILE", help="the saved case")
    for command in (case, check):
        command.add_argument("--riddle-table", dest="table", metavar="FILE",
                             help="the riddle table (the shipped one if not given)")
        command.add_argument("--name-pool", dest="pool", metavar="FILE", help="the name pool (the shipped one if not given)")
    return parser


def _why(error):
    """What an error from opening or writing a file says: the system's words when it gives them."""
    return getattr(error, "strerror", None) or str(error)


def _read(path):
    """A file's bytes, at most _MOST_BYTES of them, or a ValueError that names it. At most one byte more is read, so an
    endless file is refused as soon as a long one is."""
    try:
        with open(path, "rb") as file:
            data = file.read(_MOST_BYTES + 1)
    except (OSError, ValueError) as error:          # ValueError: a path holding a null character
        raise ValueError(f"cannot read {_named(path)}: {_why(error)}") from error
    if len(data) > _MOST_BYTES:
        raise ValueError(f"{_named(path)} is longer than 1 MiB ({_MOST_BYTES} bytes), the most the command reads")
    return data


def _files(args):
    """The riddle table and the name pool, as (path, bytes): the files the command line names, each read once and
    nested at most as deep as a saved case may be, or the shipped ones, with None as the path."""
    shipped = importlib.resources.files("wrong_person")
    files = []
    for path, name in ((args.table, "riddles.json"), (args.pool, "names.json")):
        if path is None:
            files.append((None, shipped.joinpath(name).read_bytes()))
        else:
            data = _read(path)
            casefile._nesting(data, _named(path))
            files.append((path, data))
    return tuple(files)


def _digests(files):
    """The digests of the riddle table and the name pool, as Saved.tables holds them, of the bytes read."""
    return tuple((key, casefile.digest(data)) for key, (_, data) in zip(casefile.TABLES, files))


def _made(files, seed, made_with):
    """The case make_case makes from the riddle table and the name pool read, or the shipped ones. A file named is
    loaded from the very bytes that were read and digested: they are written to a folder of the command's own, under
    the file's own name, so the loader's words name it as they would."""
    (table, table_data), (pool, pool_data) = files
    try:
        with tempfile.TemporaryDirectory() as folder:
            riddles = wording.load_riddles(_copied(folder, "table", table, table_data))
            names = None if pool is None else list(builder.load_names(_copied(folder, "pool", pool, pool_data)))
        return clues.make_case(riddles, seed, **dict(made_with), names=names)       # names None: the shipped pool
    except ValueError as error:                 # in the package's words, which quote what was given whole: cut short
        raise ValueError(_cut(str(error), _PASSED)) from error


def _copied(folder, kind, path, data):
    """`data` written to a file of `folder` named as `path` is, in a folder of its own for `kind` -> its path; or None
    for a shipped file."""
    if path is None:
        return None
    os.mkdir(os.path.join(folder, kind))
    copy = os.path.join(folder, kind, os.path.basename(path))
    with open(copy, "xb") as file:
        file.write(data)
    return copy


def _write_new(path, data):
    """Write `data` to a new file at `path`, whole or not at all. It is written to a file of its own in the same folder
    first, then linked to `path`, which never replaces a file that is there: a path that is there already, or is taken
    before the link, is refused and left as it was. The file of its own is taken away however the write ends, Ctrl-C
    among it."""
    if not path:
        raise ValueError("-o must name a file, and it names none")
    if os.path.lexists(path):
        raise ValueError(f"{_named(path)} is there already, and -o writes only a new file")
    own = os.path.join(os.path.dirname(path), f".wrong-person-{secrets.token_hex(8)}.part")
    try:
        handle = os.open(own, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)     # the umask applies, as to open's
    except (OSError, ValueError) as error:          # ValueError: a path holding a null character
        raise ValueError(f"cannot write {_named(path)}: {_why(error)}") from error
    try:
        with open(handle, "wb") as file:
            file.write(data)
        os.link(own, path)
    except FileExistsError as error:
        raise ValueError(f"{_named(path)} is there already, and -o writes only a new file") from error
    except OSError as error:
        raise ValueError(f"cannot write {_named(path)}: {_why(error)}; nothing was left there") from error
    finally:
        with contextlib.suppress(OSError):
            os.remove(own)


def _case(args):
    if all(part > 0 for part in args.shape) and math.prod(args.shape) > _MOST_NAMES:     # else make_case's to refuse
        raise ValueError(f"--shape asks for a board of {math.prod(args.shape)} names, and the command builds at most "
                         f"{_MOST_NAMES}")
    files = _files(args)
    made_with = tuple((key, tuple(value) if isinstance(value, list) else value)
                      for key, value in ((key, getattr(args, key)) for key in casefile.OPTIONS))
    saved = casefile.Saved(_made(files, args.seed, made_with), made_with, _digests(files))
    text = casefile.save(saved)
    if casefile.load(text) != saved:            # the proof runs on the very text that is written (#9)
        raise ValueError("the saved text did not read back as the case that was made, so it was not written")
    if args.out is None:
        return text
    _write_new(args.out, text.encode("ascii"))
    return None


def _board_size(data):
    """How many names the board of a saved case's bytes holds, or 0 when they are not a JSON object with a list of
    names, which load refuses in its own words."""
    try:
        names = json.loads(data).get("names")
    except (ValueError, AttributeError):
        return 0
    return len(names) if isinstance(names, list) else 0


def _loaded(path):
    """The saved case in the file at `path`, read back and proved, or a ValueError that names the file. A board of more
    than _MOST_NAMES names is refused before it is proved, as the proof's time grows with the board."""
    data = _read(path)
    try:
        casefile._nesting(data, "a saved case")
        size = _board_size(data)
        if size > _MOST_NAMES:
            raise ValueError(f"the command reads a board of at most {_MOST_NAMES} names, and this one holds {size}")
        return casefile.load(data)
    except ValueError as error:
        raise ValueError(f"{_named(path)}: {error}") from error


def _check(args):
    saved = _loaded(args.file)
    file, seed = _named(args.file), _cut(str(saved.case.seed), _QUOTED)
    files = _files(args)
    differ = [what for what, (key, digest), made in zip(("the riddle table", "the name pool"), _digests(files),
                                                         saved.tables) if (key, digest) != made]
    if differ:
        told = (f"{differ[0]} differs from the one" if len(differ) == 1
                else f"{' and '.join(differ)} differ from the ones")
        return f"{file}: proved; not rebuilt: {told} this case was made from"
    try:
        again = _made(files, saved.case.seed, saved.made_with)
    except ValueError as error:
        raise ValueError(f"{file}: proved, but it cannot be rebuilt: {error}") from error
    if again != saved.case:
        raise ValueError(f"{file}: proved, but seed {seed} rebuilds it as another case")
    return f"{file}: proved, and rebuilt the same from seed {seed}"


def _sheet(path):
    """The saved case in the file at `path`, proved, as text to solve by hand: the premise, the rules, the clues with the
    note last, and the board, a line of names to each line of text in columns, a heading for each page. The killer is
    not told."""
    case = _loaded(path).case
    riddles = {name: riddle.text for name, riddle in case.riddles}
    victim = riddles[case.victim]
    told = [wording.sentence(rule, riddles[rule.value] if rule.match == "is" else None) for rule in case.rules]
    parts = [f"{victim[0].upper()}{victim[1:]} was found dead. {wording.arrest(riddles[case.decoy])}", wording.RULES_TEXT,
             "Clues\n" + "\n".join(f"{at}. {line}" for at, line in enumerate(told, 1))]
    chapters, pages, lines, per_line = case.board.shape
    width = max(map(len, case.board.names)) + 2
    names = iter(case.board.names)
    for at in range(chapters * pages):
        rows = ["".join(next(names).ljust(width) for _ in range(per_line)).rstrip() for _ in range(lines)]
        parts.append("\n".join([f"Chapter {at // pages + 1}, page {at % pages + 1}", *rows]))
    return "\n\n".join(parts) + "\n"


def _printed(text, stream):
    """`text` as `stream` can hold it: a character its encoding has no form for is written as its escape."""
    encoding = getattr(stream, "encoding", None)
    return text if encoding is None else text.encode(encoding, "backslashreplace").decode(encoding)


def _quiet(stream):
    """Point a stream that could not be written at os.devnull, when it has a file of its own, so that what is left in it
    goes nowhere and Python's flush at exit has nothing to fail on."""
    try:
        target = stream.fileno()
        nothing = os.open(os.devnull, os.O_WRONLY)
    except (OSError, ValueError):                   # no file of its own (io.UnsupportedOperation), or none to open
        return
    os.dup2(nothing, target)
    os.close(nothing)


def _put(text):
    """Write `text` to standard output and flush it, or a ValueError that says it cannot be: closed (None), a broken
    pipe, a full device. After a failed write, standard output points at nothing."""
    stream = sys.stdout
    if stream is None:
        raise ValueError("cannot write to standard output: it is closed")
    try:
        stream.write(_printed(text, stream))
        stream.flush()
    except (OSError, ValueError) as error:         # ValueError: a stream closed in Python
        _quiet(stream)
        raise ValueError(f"cannot write to standard output: {_why(error)}") from error


def _tell(line):
    """Write a line to standard error, when it can be: one that is closed or cannot be written is let be."""
    stream = sys.stderr
    if stream is None:
        return
    try:
        stream.write(_printed(line, stream))
        stream.flush()
    except (OSError, ValueError):
        _quiet(stream)


def _one_line(text):
    """`text` with each character that is not printed (a newline, say) written as its escape, so it is one line."""
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)


def main(argv=None):
    """Run the command on `argv`, a list of text (sys.argv[1:] when None) -> the exit code: 0 when done, 1 when the
    package refused what it was given, 2 when the command line cannot be read. It writes only to sys.stdout and
    sys.stderr, and a file only where -o says, whole or not at all. Standard output that cannot be written (closed, a
    broken pipe, a full device) is told on standard error, exit 1, and is then pointed at os.devnull; standard error
    that cannot be written is let be. Each line it writes that can hold what it was given has its control characters
    written as escapes. Anything else as `argv` is refused with a ValueError."""
    if argv is None:
        argv = sys.argv[1:]
    elif not isinstance(argv, list):
        raise ValueError(f"argv must be a list of text or None, got {_kind(argv)}")
    wrong = next((_kind(part) for part in argv if not isinstance(part, str)), None)
    if wrong is not None:
        raise ValueError(f"argv must be a list of text, got a list holding {wrong}")
    try:
        args = _parser().parse_args(argv)
        if args.command == "case":
            out = _case(args)
        elif args.command == "check":
            out = _one_line(_check(args)) + "\n"
        else:
            out = _sheet(args.file)
        if out is not None:
            _put(out)
    except SystemExit as done:                  # argparse's --help, printed in full
        return done.code
    except _CommandLine as error:
        _tell(f"{PROG}: {_one_line(str(error))}\n")
        return 2
    except (ValueError, OSError) as error:
        _tell(f"{PROG}: {_one_line(str(error))}\n")
        return 1
    return 0
