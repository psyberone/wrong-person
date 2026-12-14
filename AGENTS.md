# Wrong Person

A mystery puzzle generator. Each puzzle is a board of first names and a short list of clues;
cross off the names the clues rule out and one name is left (`README.md`).

## Checking a change

Run `make setup` once, then `make check`: the tests, branch coverage of at least 85%, the
installed wheel and the planted faults. `make mutation` (about twelve minutes) and the
private-words scan run on GitHub. `CONTRIBUTING.md` says what each check proves and
`make help` lists the words.

## How a change lands

A pull request to `main` whose `All checks` passes; the owner merges it. Nobody pushes to `main` directly.

## Rules for this repository

- Tests first: a test is seen to fail before the code that makes it pass.
- Standard library only: the package needs nothing but Python 3.10 or newer.
- Never write a word from the private word list in a file, a commit, a branch name or a pull
  request. GitHub's `private-words` job checks every change.
