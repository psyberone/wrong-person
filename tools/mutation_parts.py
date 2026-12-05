"""See that every module of the package was mutation tested, before the share of mutants killed is counted.

On GitHub the mutation check runs in parts, each over a fixed set of modules, and each part sends back mutmut's
record of its own modules only (mutants/src/wrong_person/<module>.py.meta). mutmut's summary passes over a module it has no record of,
so a module that no part ran would drop out of the count, and the share killed could still read high. This is run
on the records put together, before the summary is made, and after a whole run as well:

    python3 tools/mutation_parts.py

It ends with 0 when every Python file under src/ has a record in which every mutant has a result, 1 when one does
not (each such file is named on a line of its own), and 2 when it is given an argument. A development tool: the
package never imports it.
"""
import json
import re
import sys
from pathlib import Path

SOURCE = Path("src")                                  # mutmut's source_paths, in pyproject.toml
MUTANTS = Path("mutants")                             # where mutmut keeps its records
MOST_BYTES = 16 * 1024 * 1024                         # a record is read this far at most; the largest is well under 1 MB
PLAIN = re.compile(r"[\w./-]+")                       # a name that can be printed as it stands


def shown(name):
    """A name as it is printed: as it stands if it is plain, and otherwise quoted on one line, with nothing in it that
    GitHub's runner would read as a command to it."""
    return name if PLAIN.fullmatch(name) else json.dumps(name).replace("##[", "#\\u0023[")


def gap(meta, name, most=MOST_BYTES):
    """What is wrong with one module's record, the file `meta`, called `name` when it is named -> (a sentence, or None
    when every mutant in it has a result; how many mutants it holds).

    A result is the exit status mutmut records for a mutant once it has tried it; a mutant it has not tried has
    none (null). A module in which mutmut made no mutant has a record with no results in it, and that is whole.
    """
    where = shown(name)
    try:
        with open(meta, "rb") as file:
            data = file.read(most + 1)
    except FileNotFoundError:
        return (f"no part sent back its record ({where} is missing; a part's records are kept one day, so after that "
                f"every part must be run again: Re-run all jobs, or a new push)"), 0
    except OSError as error:
        return f"its record {where} could not be read ({error.strerror or error})", 0
    if len(data) > most:
        return f"its record {where} is larger than {most} bytes", 0
    try:
        results = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):              # not UTF-8, not JSON, nested too deeply
        return f"its record {where} is not JSON", 0
    results = results.get("exit_code_by_key") if isinstance(results, dict) else None
    if not isinstance(results, dict):
        return f"its record {where} holds no results", 0
    untried = sorted(mutant for mutant, result in results.items() if type(result) is not int)    # True is an int to Python
    if untried:
        return f"{len(untried)} of its {len(results)} mutants have no result, the first {shown(untried[0])}", len(results)
    return None, len(results)


def looked(root=Path("."), most=MOST_BYTES):
    """Each Python file under src/ in the folder `root` whose record under mutants/ is missing or not whole -> (sentences,
    in order of path; how many files there are; how many mutants their records hold). Paths are given from `root`."""
    modules = sorted(path.relative_to(root) for path in (root / SOURCE).rglob("*.py") if path.is_file())
    if not modules:
        return [f"there is no Python file under {SOURCE.as_posix()}/, so nothing was mutation tested"], 0, 0
    found, total = [], 0
    for module in modules:
        meta = MUTANTS / (module.as_posix() + ".meta")            # where mutmut keeps it
        trouble, held = gap(root / meta, meta.as_posix(), most)
        total += held
        if trouble:
            found.append(f"{shown(module.as_posix())}: {trouble}")
    return found, len(modules), total


def gaps(root=Path("."), most=MOST_BYTES):
    """Each Python file under src/ in the folder `root` whose record is missing or not whole -> sentences, in order of path."""
    return looked(root, most)[0]


def main(argv=None):
    """Check the records under mutants/ against the modules under src/ -> the exit status."""
    args = sys.argv[1:] if argv is None else list(argv)
    if args:
        print("usage: python3 tools/mutation_parts.py", file=sys.stderr)
        return 2
    found, modules, mutants = looked()
    if found:
        for line in found:
            print(line, file=sys.stderr)
        print("the mutation run is not whole, so its count would leave these modules out", file=sys.stderr)
        return 1
    print(f"every mutant in the {modules} modules under {SOURCE.as_posix()}/ has a result ({mutants} mutants)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
