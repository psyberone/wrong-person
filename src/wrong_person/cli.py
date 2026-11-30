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
when the package refuses what it was given, and 2 when the command line cannot be read.
"""
import argparse
import importlib.resources
import inspect
import os
import re
import sys

from . import builder, casefile, clues, wording

PROG = "wrong-person"
# make_case's own defaults for the options made_with holds
_DEFAULTS = {name: part.default for name, part in inspect.signature(clues.make_case).parameters.items()
             if name in casefile.OPTIONS}
_NUMBER = re.compile(r"-?[0-9]+")
_MOST_DIGITS = 4300             # the longest whole number every supported Python turns into text and back by default


def _kind(given):
    """The name of what came, for a message: its type's name, never the value."""
    return type(given).__name__


class _CommandLine(Exception):
    """The command line cannot be read: exit 2."""


class _Parser(argparse.ArgumentParser):
    """A parser whose error is one line, made by main, in place of argparse's usage and its own exit."""

    def error(self, message):
        raise _CommandLine(message)


def _whole(most):
    """An argparse type: a whole number in the digits 0 to 9, with a minus or not, at most `most` digits long. A
    negative number is taken, so the package refuses it in its own words."""
    def whole(text):
        if not _NUMBER.fullmatch(text):
            raise argparse.ArgumentTypeError(f"must be a whole number, written in the digits 0 to 9, got {text!r}")
        digits = text.lstrip("-")
        if len(digits) > most:
            raise argparse.ArgumentTypeError(f"must be at most {most} digits long, got {len(digits)}")
        if len(digits) > 1 and digits.startswith("0"):
            raise argparse.ArgumentTypeError(f"a whole number is written without a leading 0, got {text!r}")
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
    """A file's bytes, or a ValueError that names it."""
    try:
        with open(path, "rb") as file:
            return file.read()
    except (OSError, ValueError) as error:          # ValueError: a path holding a null character
        raise ValueError(f"cannot read {path}: {_why(error)}") from error


def _digests(table, pool):
    """The digests of the riddle table and the name pool, as Saved.tables holds them, of the files at the paths given or
    of the files shipped in the package."""
    shipped = importlib.resources.files("wrong_person")
    table_bytes = shipped.joinpath("riddles.json").read_bytes() if table is None else _read(table)
    pool_bytes = shipped.joinpath("names.json").read_bytes() if pool is None else _read(pool)
    return ("riddles", casefile.digest(table_bytes)), ("names", casefile.digest(pool_bytes))


def _made(args, seed, made_with):
    """The case make_case makes from the files the command line names, or the shipped ones."""
    names = None if args.pool is None else list(builder.load_names(args.pool))     # None: make_case reads the shipped one
    return clues.make_case(wording.load_riddles(args.table), seed, **dict(made_with), names=names)


def _write_new(path, data):
    """Write `data` to a new file at `path`; a path that is there already is refused, and a file that cannot be written
    in full is taken away again."""
    try:
        file = open(path, "xb")
    except FileExistsError as error:
        raise ValueError(f"{path} is there already, and -o writes only a new file") from error
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot write {path}: {_why(error)}") from error
    try:
        with file:
            file.write(data)
    except OSError as error:
        os.remove(path)
        raise ValueError(f"cannot write {path}: {_why(error)}; nothing was left there") from error


def _case(args):
    tables = _digests(args.table, args.pool)
    made_with = tuple((key, tuple(value) if isinstance(value, list) else value)
                      for key, value in ((key, getattr(args, key)) for key in casefile.OPTIONS))
    saved = casefile.Saved(_made(args, args.seed, made_with), made_with, tables)
    text = casefile.save(saved)
    if casefile.load(text) != saved:            # the proof runs on the very text that is written (#9)
        raise ValueError("the saved text did not read back as the case that was made, so it was not written")
    if args.out is None:
        sys.stdout.write(text)
    else:
        _write_new(args.out, text.encode("ascii"))


def _loaded(path):
    """The saved case in the file at `path`, read back and proved, or a ValueError that names the file."""
    data = _read(path)
    try:
        return casefile.load(data)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def _check(args):
    saved = _loaded(args.file)
    seed = saved.case.seed
    differ = [what for what, (key, digest), made in zip(("the riddle table", "the name pool"), _digests(args.table, args.pool),
                                                         saved.tables) if (key, digest) != made]
    if differ:
        told = (f"{differ[0]} differs from the one" if len(differ) == 1
                else f"{' and '.join(differ)} differ from the ones")
        return f"{args.file}: proved; not rebuilt: {told} this case was made from"
    try:
        again = _made(args, seed, saved.made_with)
    except ValueError as error:
        raise ValueError(f"{args.file}: proved, but it cannot be rebuilt: {error}") from error
    if again != saved.case:
        raise ValueError(f"{args.file}: proved, but seed {seed} rebuilds it as another case")
    return f"{args.file}: proved, and rebuilt the same from seed {seed}"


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


def _printed(text):
    """`text` as standard output can hold it: a character its encoding has no form for is written as its escape."""
    encoding = getattr(sys.stdout, "encoding", None)
    return text if encoding is None else text.encode(encoding, "backslashreplace").decode(encoding)


def _one_line(text):
    """`text` with each character that is not printed (a newline, say) written as its escape, so it is one line."""
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)


def main(argv=None):
    """Run the command on `argv`, a list of text (sys.argv[1:] when None) -> the exit code: 0 when done, 1 when the
    package refused what it was given, 2 when the command line cannot be read. It writes only to sys.stdout and
    sys.stderr, and a file only where -o says. Anything else as `argv` is refused with a ValueError."""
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
            _case(args)
        elif args.command == "check":
            sys.stdout.write(_printed(_one_line(_check(args)) + "\n"))
        else:
            sys.stdout.write(_printed(_sheet(args.file)))
    except SystemExit as done:                  # argparse's --help, printed in full
        return done.code
    except _CommandLine as error:
        sys.stderr.write(f"{PROG}: {_one_line(str(error))}\n")
        return 2
    except (ValueError, OSError) as error:
        sys.stderr.write(f"{PROG}: {_one_line(str(error))}\n")
        return 1
    return 0
