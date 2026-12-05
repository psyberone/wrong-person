# How changes here are reviewed

Changes to Wrong Person are built by an AI agent, an AI coding assistant working
under the owner's direction, and reviewed by other AI agents before they merge.
No agent reviews its own work. The owner merges. `CONTRIBUTING.md` says how a
change is reviewed in general; this page says what the reviewers look for in this
project in particular.

## Who the review guards against

Careless mistakes, and changes written by an AI that read well and are wrong. The
review is not built to stop a determined attacker. The project has one secret,
the pattern the private-word check looks for, and it is never handed to a run for
a pull request from a fork.

## What a change is judged against

The issue it closes, and the plan the owner approved for it. The plan is kept
outside the repository, so the pull request says what the change builds. A
change from outside the project has no such plan, and is judged against its
issue and its pull request's description. Like every change, it is also judged
against the promises in `README.md`: computer generated, not AI generated;
proved solvable; AI use said plainly.

## What a reviewer must see

Beyond reading the change itself:

- "All checks" green on GitHub on the exact commit under review, with that run
  named in the pull request;
- every planted fault killed, with no test skipped: the `faults` job, which runs
  with `--no-skips`;
- the private-word check passing: the `private-words` job;
- the tests passing on every Python version that the `tests` job runs.

A check whose result a reviewer can neither see on GitHub nor get by running it
counts as not passed. On a pull request from a fork, the `private-words` job is
given no secret, so it searches for nothing, says it was skipped, and passes.
There the check counts as not passed until the owner has run `main`'s copy of
the scan on the change by hand, as `CONTRIBUTING.md` says.

## The planted faults

The lists in `tools/faults/` hold the planted faults: small, wrong changes made on
purpose, each with the one test that must fail because of it. Every planted fault
must make its test fail, on every run. None is excused, and on GitHub none may be
skipped. `CONTRIBUTING.md` says how they are planted and how to add one.

## Releases

There are none yet. Nothing is tagged, and nothing is published as a package. A
rule for reviewing a release will come with the first one.

## The builder's log

The AI agent that builds a change keeps a log of every decision it makes, and
why. The log is kept outside the repository, with the plan.

## Where data comes in and goes out

Below is every way data comes in and goes out, with the files that do it.
`tests/test_review.py` fails when one of these is not named here: a Python or
JSON file anywhere in the package; a Python file anywhere in `tools/`, outside
the fault lists; a workflow, which is a file directly in `.github/workflows/`
ending in .yml or .yaml; or the folder of fault lists. A file or folder whose
name starts with a dot does not count, nor does a `__pycache__` folder. No other
folder is looked in, nor are the files at the top of the repository. The test
also fails when a file named here is not there, and when a name of the package
given here is not in the package. It reads only what is written in backticks,
and each of those must be a path, a name in the package written with its
module, or one of a few plain words that the test holds.

### The package, `src/wrong_person/`

It needs nothing outside Python's standard library, and uses no network. Only
the command, `src/wrong_person/cli.py`, prints, and it writes a file only where
it is told to; the rest prints nothing and writes no file.
`src/wrong_person/__init__.py` holds nothing but a line about the package, and
`src/wrong_person/__main__.py` runs the command when the package is run with
python -m, and starts nothing when it is imported. The rest is
`src/wrong_person/engine.py`, `src/wrong_person/wording.py`,
`src/wrong_person/builder.py`, `src/wrong_person/clues.py`,
`src/wrong_person/casefile.py`, the command, the riddle table and the name pool.

Comes in, from the program that calls it:

- names and a shape for a board: `engine.Board`;
- rules: `engine.Rule`, and a rule saved as a list: `engine.Rule.from_list`;
- the letter sets and the named people that clues may use: `engine.rule_space`;
- a saved case, which may have been saved by an earlier version:
  `engine.case_from_json`;
- a riddle table file, either the one shipped in `src/wrong_person/riddles.json`
  or one the caller names, which may have been written for an earlier version:
  `wording.load_riddles`, which gives each riddle back as a record, a
  `wording.Riddle`;
- a riddle table already in memory, as the file holds it: `wording.check_riddles`;
- a name pool file, either the one shipped in `src/wrong_person/names.json` or one
  the caller names: `builder.load_names`, in the board builder,
  `src/wrong_person/builder.py`;
- a riddle table, a seed and the choices for a chapter (its shape, place and
  level, names to include or exclude, the killer or the killer's initial, how many
  more people are named by riddle, and a name pool): `builder.build_board`;
- a riddle table, a seed, how many clues a case holds and how many of them are
  about a person named by riddle, and the same choices for its board but how many
  more people are named by riddle: `clues.make_case`, in the clue selection,
  `src/wrong_person/clues.py`; a board and the people a clue may name:
  `clues.candidates`; and a case made by any means, to be proved: `clues.prove`,
  which takes a `clues.Case`;
- a saved case, as text or as UTF-8 bytes, to be read back and proved again:
  `casefile.load`, in the saved case, `src/wrong_person/casefile.py`; a case to
  save, with the options it was made with and the digests of the files it was
  made from: `casefile.save`, which takes a `casefile.Saved`; and bytes to
  digest: `casefile.digest`;
- a command line, as a list of text: `cli.main`, which makes a case and saves
  it, checks a saved case, or shows one to solve, reading the files the command
  line names. It reads each file once and at most 1 MiB of it, refuses one
  nested more than 32 deep, and builds or reads a board of at most 400 names.
  It makes the case from the bytes it read, in memory. A saved case holds at
  most 400 names on its board and in any other list of names or codes, 10 rules
  and 11 riddles: `casefile.save` and `casefile.load` refuse more before the
  proof. The rest of the library takes a board of any size, and the time to
  make or prove a case grows about with the square of the board, so a program
  that hands `clues.make_case` or `clues.prove` a large board waits on it;
- a name to hold to the name rule, and text to take the accents off:
  `wording.name_problem` and `wording.fold`; and two names to compare:
  `builder.near_twins`;
- a code for a place or a group of places: `wording.counts_for` and
  `wording.riddles_for`, which refuse a wrong code with a `ValueError`
  ([#15](https://github.com/psyberone/wrong-person/issues/15));
- riddle text: `wording.sentence` and `wording.arrest`;
- letters, names, rules and numbers given straight to five helpers that are
  public too: `wording.letters`, `engine.matches`, `engine.holds`,
  `engine.Board.index` and `engine.Board.cells`.

Apart from those five helpers, what is wrong in what these are given is refused
with a `ValueError` that says what is wrong, or, for a riddle table in memory,
listed by `wording.check_riddles`. That holds for something of the wrong kind
altogether too, such as a number where a list of names belongs, or a set or a
dict where a list belongs, since their order is not fixed: the message says what
was wanted and names the kind that came. Messages the package gave before these
checks keep their words, and some of them quote what they refuse, as the list of
what goes out says. A riddle or
name pool file that cannot be opened raises Python's `OSError`. The five helpers
check little, and much of what they cannot use meets one of Python's own errors.
The engine's other functions that take a board or rules, such as
`engine.survivors` and `engine.audit`, check once that they are an `engine.Board`
and `engine.Rule` records, and take them as the calls above made them. Of the two
that also take a suspect's number, `engine.decoys` checks that it is a whole
number from 0 to one less than the board's size, and `engine.holds` does not
check it. In the same way, `wording.counts_for`
and `wording.riddles_for` check that each riddle is a `wording.Riddle`, and take
it as `wording.load_riddles` made it.

Goes out, to the program that calls it:

- text for a printed page, from `wording.sentence` and `wording.arrest`, and the
  fixed lines `wording.NOTE` and `wording.RULES_TEXT`. A riddle holding a
  character that cannot go on a page is refused, and `wording.sentence`, which is
  told the name, also refuses a riddle that gives the name away. The letters in a
  clue and the names on a board can hold characters that print as nothing, which
  the package does not refuse
  ([#41](https://github.com/psyberone/wrong-person/issues/41));
- a case as JSON text, in plain ASCII: `engine.case_to_json`;
- a chapter as a record, a `builder.Setup`, from `builder.build_board`: its
  board, its killer, its victim, the person arrested and each person named by
  riddle with the riddle drawn for them, every name without accents. Its fields
  cannot be set again, and its board, an `engine.Board`, holds its names, shape
  and tables as tuples, so it cannot be changed in place either. Two boards with
  the same names in the same order and the same shape are equal, and so two
  chapters built alike are equal. The same seed and choices give the same chapter
  on every supported Python;
- a case as a record, a `clues.Case`, from `clues.make_case`: its board, its
  clues in the order they print with the note last, its killer, its victim, the
  person arrested, the riddle for each of them a clue or the page names, and its
  seed. Like a chapter, it cannot be changed, and the same seed and choices give the
  same case on every supported Python. `clues.make_case` hands over only a case
  that `clues.prove` has passed in the same call, and `clues.prove` hands back the
  case it was given, or refuses it with a `ValueError` that says what failed;
- a case as saved text, from `casefile.save`: one JSON object in plain ASCII,
  the same bytes on every supported Python, that the engine's own reader can
  read as well; and a saved case read back, from `casefile.load`, as a
  `casefile.Saved` whose case `clues.prove` has passed on what was read. Text
  that is not a saved case of this format, or whose case is not proved, is
  refused with a `ValueError` that says what is wrong, and `casefile.save`
  refuses what `casefile.load` would refuse;
- the SHA-256 of some bytes, from `casefile.digest`;
- from `cli.main`, its exit code (0 when done, 1 when what it was given is
  refused, 2 when the command line cannot be read), with what it prints on
  standard output, a saved case in a new file where it is told to write one, and
  each refusal as one line on standard error, never a traceback. It writes a
  saved case only once `casefile.load` has read its text back, proved it, and
  found it the case that was made. Told to write a file, it writes one of its
  own in the same folder first and links it into place, never over a file that
  is there; on a file system with no hard links it makes the file new, never
  over one that is there, and takes it away again if the write does not end.
  So the file is there whole or not at all. Standard output that cannot
  be written, closed, a broken pipe or a full device, is told on standard error
  with exit code 1; standard error that cannot be written is let be;
- the rules a clue may be, from `clues.candidates`, on the letter sets in
  `clues.LETTER_SETS`: A to Z, then the crime words in `clues.CRIME_WORDS`;
- a name pool as a tuple of names without accents, from `builder.load_names`;
- riddles as records that cannot be changed, from `wording.load_riddles` and
  `wording.riddles_for`, and whether a riddle counts for a code, from
  `wording.counts_for`. A record's text, names to keep off and note on who it
  means are the table's own, as written, except the names the riddle prints,
  which are spelt as the table spells them;
- error messages, which can quote what they refuse. Most quote it in Python's
  own form, in quotes and with control and format characters written as escapes;
  some other characters that print as nothing are left as they are. A riddle
  table's problems also give each person's name as it is written, and
  `wording.load_riddles` and `builder.load_names` begin their messages with the
  file's name
  ([#38](https://github.com/psyberone/wrong-person/issues/38)).

### The tools, `tools/`

Scripts for development, which the package never imports. What they print goes to
a terminal, or on GitHub to the run's log.

`tools/planted_faults.py` plants the faults.

- In: its arguments; the lists in `tools/faults/`, which are Python files that it
  runs; git's list of the repository's files, and the files themselves, which it
  copies; the environment, which it hands on to git and to the Python it starts,
  without the variables that point git at one repository; and
  `PLANTED_FAULTS_DEPTH`, which it reads, and sets for what it starts.
- Out: it writes only in a temporary folder of its own, which it removes when it
  ends. It prints labels and the names of tests and files, never the text of an
  edit. A name from the disk or the command line is printed as it stands only if
  it is plain, and otherwise in quotes on one line, with `##[` broken up so that
  GitHub cannot take it as a command. A list's label or file name that holds
  `##[`, or a label that starts with `::`, is refused.

`tools/private_words.py` looks for the private words.

- In: the pattern, from the secret `PRIVATE_WORDS`; whether the pull request comes
  from a fork, from `PRIVATE_WORDS_FROM_FORK`; on GitHub, the file the runner
  writes the event to (`GITHUB_EVENT_PATH`), for the pull request's title,
  description and branch name, which anyone who opens a pull request can write;
  and, through git, every tracked file and its name, every commit's authors and
  message, and every version of every file and folder name that the history
  keeps; and git's grafts file, which it opens itself, where git says it is, to
  see whether it holds anything. It reads no arguments and scans the repository
  it is started in. It hands git the environment without the pattern.
- Out: how many things it looked at and where a match is, never what matched. A
  name it prints is in quotes on one line, with `##[` broken up. For a pull
  request from a fork it prints a notice for GitHub that the scan was skipped. It
  writes no file.

`tools/mutation_floor.py` holds a mutation run to the floor.

- In: one optional argument, the name of the summary file that the mutation tool
  writes, and that file.
- Out: one sentence, which can quote a value from the summary in Python's own
  form. Unlike the other scripts, it prints a file name it is given as it
  stands; on GitHub it is given none.

`tools/mutation_parts.py` sees that a mutation run is whole before it is counted.

- In: no arguments; the names of the package's Python files, found under
  `src/wrong_person/`, and for each the record the mutation tool keeps of it in
  the `mutants` folder, read to 16 MB at most. On GitHub those records come from
  the four `mutation-part` jobs.
- Out: one line for each module whose record is missing or has a mutant that
  was never tried, with the module's name and, for an untried mutant, the name
  of the first one; then a closing line that the run is not whole. Otherwise
  one line with the counts. A name that is not plain, a module's or a mutant's,
  is printed in quotes on one line, with `##[` broken up. It writes no file.

### The workflow, `.github/workflows/checks.yml`

- It runs for every pull request, from forks too, when it is opened, pushed to or
  reopened, and when its title or description is edited; and for every push to
  `main`.
- Its token can only read the repository.
- The secret goes to one step of the `private-words` job and nowhere else. GitHub
  gives no secret to a run for a pull request from a fork.
- It fetches the actions it uses, each pinned to one commit; Python itself; the
  development tools from the Python Package Index, each pinned to one version,
  though what they need in turn is not pinned; `setuptools`, at any version that
  `pyproject.toml` allows, to build the wheel; and, in the `private-words` job,
  the history behind the commit under test.
- Out: the run's log and its results; and each `mutation-part` job's records of
  its own modules, uploaded with GitHub's own action as an artifact of the run,
  kept for one day, and read back by the `mutation` job. Nothing is published or
  written back to the repository. What the tools leave behind (the `mutants`
  folder, the coverage data, the build folders) is ignored by git.

### Everything else

`pyproject.toml` holds the settings that pip, the build, coverage, pytest and
mutmut read. The tests in `tests/` read the files they check, run the example in
`README.md`, start git, bash and the tools, and write only in temporary folders of
their own. Python itself may leave `__pycache__` folders, which git ignores.
