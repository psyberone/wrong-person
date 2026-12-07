# Wrong Person

*You've Got the Wrong Person!* A mystery puzzle generator.

Each puzzle is a board of first names and a short list of clues. Every clue is
true of the killer. Cross off the names the clues rule out and one name is
left. The police, as usual, arrested somebody else.

## Computer made, proved solvable

The generator, the part that puts puzzles together, now composes a case from a
starting number and proves it before handing it over, and a command saves a
case as a file, checks a saved case and shows it as plain text to solve by
hand. Printing a case as a page is still to come (see Status). The first two
points below are the rules it is built to.

**Computer generated, not AI generated.** Every puzzle is put together and
checked by an ordinary computer program, the kind that follows fixed rules. No
AI writes, picks or solves a puzzle, and none is running when one is made. It
is repeatable: the same starting number always gives the same puzzle.

**Proved solvable.** No puzzle may be printed until the program has proved it
can be solved. It checks every name on the board against the clues, not a
sample of them. Exactly one name must be left, and every clue must be needed to
get there. It gives the same answer every time. A puzzle that fails must be
thrown away. An unsolvable puzzle, or one with two answers, is a bug in this
project, never bad luck.

**AI is used to build the software, and that is said plainly.** The code, the
tests and this page are written with an AI coding assistant (Claude) under the
author's direction, and the commit history records it. That includes the small
example under "Try it", which was written to show the checking and is not a
generated puzzle. The riddles are words, not logic, so the proof does not cover
them: the starter table was drafted with AI help and has not yet been checked
line by line by a person.

## Status

Early. What is here, and tested:

- the rule engine, which decides who each clue rules out and checks that a
  case has exactly one answer and no wasted clue;
- the wording, which turns a rule into the sentence printed on the page;
- a starter table of riddles, small pieces of trivia that stand in for a name
  ("the singer of Thriller");
- the board builder, which fills a board with names and picks the killer, the
  victim and the person the police arrest. A riddle can be marked as one that
  never names the victim, and the starter table marks every riddle for someone
  under 21 or a child, an animal, a story of self-harm, a famous or public
  death, or a death in the last year. A riddle can also be marked as one that
  never names the person the police arrest, and the starter table marks two,
  as the owner ruled;
- the generator, which composes a case from a starting number: it picks the
  clues, then proves the case with the rule engine and the wording before it
  hands it over. The same number gives the same case on every Python the
  package supports;
- the saved case, a case written as a file of plain text that says how to make
  it again; reading one back is strict, and the case is proved again;
- the command, `wrong-person`, which makes a case and saves it, checks a saved
  case, and shows one as plain text to solve by hand (see "Make a case").

Not built yet: the printable pages (sized for a 7 x 9.25 inch planner page).

The package needs Python 3.10 or newer and nothing outside the standard
library.

## How a puzzle works

The board is laid out like a very small book: chapters hold pages, pages hold
lines, lines hold names. A clue looks at one of six places relative to the
killer:

| Place | What it covers |
| --- | --- |
| `name` | the killer's own name |
| `line`, `page`, `chapter` | every name there, the killer's included |
| `next_to` | the names immediately left and right on the same line, never above or below |
| `near` | the names touching in any direction on the same page, diagonals included |

`next_to` and `near` are about other names, never the killer's own.

A case the program makes never leans on the killer's own name, nor on the
arrested person's: no clue next to or near either of them is one their own name
fits as well, and a clue that there is such a name on their line, page or
chapter is always met by some other name there.

A clue then says what is, or is not, to be found there: a name containing,
beginning with or ending in a letter (a list of letters means any one of
them), or one particular name.

A clue about one particular person never prints the name. It prints that
person's riddle, and the riddle opens the sentence: "The singer of Thriller is
not near the killer."

The last clue of every case is the same sentence: "The police arrested the
wrong person." The person they arrested is named once, by riddle, before the
clues begin.

A case is sound when exactly one suspect fits every clue and no clue can be
dropped without letting someone else through.

## Try it

Save this as `example.py` in the repository root:

```python
from wrong_person import engine, wording

names = "Michael Maxwell Amber Carrie Edith Oscar Linda Simon Dennis Holly Jack Ruth".split()
board = engine.Board(names, (1, 2, 2, 3))  # 1 chapter, 2 pages, 2 lines a page, 3 names a line

# The police arrested Michael. The page only ever names him by a riddle.
print(wording.arrest("the singer of Thriller"))

clues = [
    engine.Rule("page", "begins", "L", False),
    engine.Rule("next_to", "contains", "A", True),
    engine.Rule("name", "begins", "A", False),
    engine.Rule("near", "begins", "HELP", True),
]
for clue in clues:
    print(wording.sentence(clue))
print([board.names[i] for i in engine.survivors(clues, board)])

# Two names are left. The last clue removes the one the police arrested.
last = engine.Rule("name", "is", "Michael", False)
print(wording.sentence(last))
report = engine.audit(clues + [last], board)
print(report.sound, board.names[report.killer])
```

Then run it:

```console
$ PYTHONPATH=src python3 example.py
Police have arrested the singer of Thriller.
There is no name beginning with L on the killer's page.
The killer is next to a name containing A.
The killer's name does not begin with A.
The killer is near a name beginning with H, E, L or P.
['Michael', 'Maxwell']
The police arrested the wrong person.
True Maxwell
```

## Make a case

From the repository root (or, with the package installed, as `wrong-person`):

```console
$ PYTHONPATH=src python3 -m wrong_person case 1 -o case1.json
$ PYTHONPATH=src python3 -m wrong_person check case1.json
case1.json: proved, and rebuilt the same from seed 1
$ PYTHONPATH=src python3 -m wrong_person show case1.json
```

`case` makes the case for a starting number (the seed) and saves it, to the
screen or, with `-o`, to a new file; it never writes over a file that is there.
The file is read back and proved before it is written. Options choose the
number of clues (`--clues`), how many are about a person named by riddle
(`--riddle-clues`), the board's shape (`--shape`), where the riddles must make
sense (`--place`), how hard they are (`--level`), names to put on the board or
keep off it (`--include`, `--exclude`), the killer or the killer's first letter
(`--killer`, `--killer-initial`), and other riddle or name files
(`--riddle-table`, `--name-pool`). `check` proves a saved case and, when the
riddle and name files are the ones it was made from, makes it again and
compares. `show` prints it to solve: the premise, the rules, the clues and the
board, never the answer. The command reads at most 1 MiB of any file and builds
or reads a board of at most 400 names. `wrong-person --help` lists everything.

## Tests

From the repository root:

```console
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Branch-aware coverage, which must stay at or above 85%:

```console
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m coverage run -m unittest discover -s tests
python3 -m coverage report
```

The tests need Python and git, and nothing else. The coverage commands need the
`coverage` package, which is not part of the standard library:
`python3 -m pip install --group dev` installs it, at the version this project is
measured with (pip 25.1 or newer).

The standard the code is held to, what GitHub checks on every change, and how a
change is reviewed are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT. See [LICENSE](LICENSE).
