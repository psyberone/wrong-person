"""
clues.py - picks a case's clues on a chapter's board, and proves the case before it is handed over.

The clues a case may use are the engine's rules (engine.rule_space) on the letter sets
below, less the rules about a named person that a clue may not be: a riddle clue points
at the riddle person's line, or beside them, never at a whole page or chapter.

For speed while choosing, each rule's survivors on a board are held as one whole number,
bit i set when suspect i satisfies the rule. Only the choosing reads them: the proof of a
case uses the engine and the wording alone.

The clues are chosen by a walk down a curve, from everyone to the killer and the arrested
person, as the old prototype chose them; every draw comes from one random.Random through
its random() alone (builder._below), and every score is a whole number, so a seed gives
the same clues on every Python and every machine.
"""
import string
from dataclasses import dataclass

from . import builder, engine, wording

# Compound letter sets: crime words of three to five letters, none with a letter twice
CRIME_WORDS = ("RIP", "GUN", "AXE", "SPY", "COP", "DNA", "FBI", "JAIL", "HELP", "CLUE", "STAB", "TRAP", "ROPE",
               "DUSK", "LOCK", "MASK", "TOMB", "SLAY", "FANG", "KNIFE", "GUILT", "CRIME", "DEATH", "GHOST", "NIGHT",
               "BLAME", "VENOM", "PROWL", "SNEAK", "GRAVE", "CRYPT")
LETTER_SETS = tuple(string.ascii_uppercase) + CRIME_WORDS       # A to Z, then the crime words
RIDDLE_SCOPES = ("line", "next_to", "near")                     # where a riddle clue may point (decision 17)
# The walk's mix: a clue for (not against) scores as if 5/4 times nearer the curve's aim; the best few are the first
# BEST that fit within 9/7 times the best fit (about the old prototype's 0.2 and 0.25 on a log scale, and its eight)
POSITIVE, WITHIN, BEST = (5, 4), (9, 7), 8
_SCALE = 1 << 256           # a fit is a ratio times this, as a whole number: far finer than any two fits differ


def candidates(board, named):
    """Every rule a clue may be on `board`, as a tuple in engine.rule_space's order: each
    place and match for each of LETTER_SETS, for and against, and for each person in
    `named` (a list or a tuple of names on the board) "is" rules about their line, and
    about who is next to or near them, for and against.

    Refuses what engine.rule_space refuses, in its words."""
    return tuple(rule for rule in engine.rule_space(board, LETTER_SETS, named)
                 if rule.match != "is" or rule.scope in RIDDLE_SCOPES)


def _masks(board, rules):
    """Each rule's survivors on the board, as a tuple of whole numbers: bit i of a rule's
    number is set when suspect i satisfies it (engine.holds)."""
    everyone = (1 << len(board)) - 1
    seen = {scope: [sum(1 << j for j in board.cells(scope, i)) for i in range(len(board))] for scope in engine.SCOPES}
    found = {}          # (match, value) -> the names that match, as bits
    masks = []
    for rule in rules:
        key = (rule.match, rule.value)
        if key not in found:
            found[key] = sum(1 << j for j, name in enumerate(board.upper) if engine.matches(rule.match, rule.value, name))
        hit = sum(1 << i for i, cells in enumerate(seen[rule.scope]) if cells & found[key])
        masks.append(hit if rule.positive else everyone & ~hit)
    return tuple(masks)


def _fit(kept, r, left, positive):
    """How far a clue that leaves `kept` of `r` falls from the curve's aim, as a whole number that sorts as the score
    abs(log(kept / aim)) does, less the bonus for a clue for (POSITIVE). The aim after this clue, with `left` clues to go
    counting it, is r * (2 / r) ** (1 / left). The number is worked out in whole numbers, so it is the same on every
    machine and two clues that fit equally well tie exactly: (kept / aim) ** left is kept ** left / (2 * r ** (left - 1))."""
    above, below = kept ** left, 2 * r ** (left - 1)
    far, near = max(above, below), min(above, below)
    if positive:
        far, near = far * POSITIVE[1] ** left, near * POSITIVE[0] ** left
    return far * _SCALE // near


def _walk(setup, rules, masks, k, rng, *, riddles=(1, 2)):
    """Choose `k` clues from `rules` (with their survivors, `masks`) for the chapter `setup` -> their positions in
    `rules`, in the order chosen, or None when this walk cannot finish.

    Every clue is true of the killer and of the arrested person and strikes someone; the last leaves exactly those
    two. Each clue strikes a witness, someone other than the victim whom no other clue strikes, so with the victim
    struck for free every clue is still needed. With r suspects left and `left` clues to go, the aim is
    r * (2 / r) ** (1 / left) after the clue; the best few by fit (_fit) are drawn from with `rng`. At most two
    clues have one scope, one is a crime word, and no two share their match and letters. From `riddles[0]` to
    `riddles[1]` clues are about a person named by riddle, never the arrested person; the ones owed come first.
    """
    board = setup.board
    killer, decoy, victim = (1 << board.index(name) for name in (setup.killer, setup.decoy, setup.victim))
    both, (low, high) = killer | decoy, riddles
    usable = [at for at, rule in enumerate(rules) if masks[at] & both == both
              and not (rule.match == "is" and rule.value.upper() == setup.decoy.upper())]
    remaining = (1 << len(board)) - 1
    chosen, witnesses, scopes, said, words = [], [], [], 0, 0
    for step in range(k):
        left, r = k - step, remaining.bit_count()
        options = []
        for at in usable:
            rule, mask = rules[at], masks[at]
            riddle = rule.match == "is"
            if (said < low and not riddle) or (said >= high and riddle):
                continue
            if scopes.count(rule.scope) >= 2 or (not riddle and len(rule.value) > 1 and words) or any(
                    (rules[before].match, rules[before].value) == (rule.match, rule.value) for before in chosen):
                continue
            kept = remaining & mask
            if not remaining & ~mask & ~victim or (left == 1 and kept != both) or any(not w & mask for w in witnesses):
                continue
            options.append((_fit(kept.bit_count(), r, left, rule.positive), at))
        if not options:
            return None
        options.sort()
        best = [at for fit, at in options[:BEST] if fit * WITHIN[1] ** left <= options[0][0] * WITHIN[0] ** left]
        at = best[builder._below(rng, len(best))]
        rule, mask = rules[at], masks[at]
        witnesses = [w & mask for w in witnesses] + [remaining & ~mask & ~victim]
        remaining &= mask
        chosen.append(at)
        scopes.append(rule.scope)
        said += rule.match == "is"
        words += rule.match != "is" and len(rule.value) > 1
    return chosen


@dataclass(frozen=True)
class Case:
    """A chapter's case. `rules` are in printed order: the clues, then the note, Rule("name", "is", decoy, False).
    `riddles` holds (name, wording.Riddle) for the victim, the arrested person (`decoy`), then each person a clue is
    about who is not one of those two, in the order of the clues. Every name is on `board`. A record cannot be
    changed once made; make_case hands over only a case that prove passed."""
    board: engine.Board
    rules: tuple
    killer: str
    victim: str
    decoy: str
    riddles: tuple
    seed: int


def _kind(given):
    """The name of what came, for a message: its type's name, never the value."""
    return type(given).__name__


def _printed(what, rule, riddle):
    """wording.sentence(rule, riddle), or a ValueError that starts with `what`."""
    try:
        return wording.sentence(rule, riddle)
    except ValueError as error:
        raise ValueError(f"{what} cannot be printed: {error}") from error


def prove(case):
    """The case, if the engine and the wording prove it; else a ValueError naming the first thing that fails.

    What is proved, with engine.audit, engine.decoys and engine.survivors, never with the walk's own reckoning: exactly
    one suspect, the killer, fits every rule, and no rule can be dropped; the note is the last rule and the only one,
    and the person it strikes is the arrested person, who fits every clue; with the victim struck, as a solver strikes
    them for free, every clue is still needed; the victim is on the board and is neither the killer nor the arrested
    person. Each riddle clue is about the killer's line, or who is next to or near the killer, and never about the
    arrested person. And with wording: each person a clue is about has a riddle, the riddles come in the order Case
    gives, every rule prints (wording.sentence), and so do the arrest (wording.arrest) and the victim's riddle, neither
    of which may hold the person's name, as no clue's riddle may.

    Parts of the wrong kind are refused as well: a case that is not a Case, a board that is not an engine.Board, rules
    that are not a tuple of engine.Rule, names that are not text, riddles that are not a tuple of (name,
    wording.Riddle) pairs, and a seed that is not a whole number 0 or more.
    """
    if not isinstance(case, Case):
        raise ValueError(f"case must be a clues.Case, got {_kind(case)}")
    board, rules = case.board, case.rules
    if not isinstance(board, engine.Board):
        raise ValueError(f"the board must be an engine.Board, got {_kind(board)}")
    if not isinstance(rules, tuple):
        raise ValueError(f"the rules must be a tuple of engine.Rule, got {_kind(rules)}")
    for rule in rules:
        if not isinstance(rule, engine.Rule):
            raise ValueError(f"the rules must be a tuple of engine.Rule, got {_kind(rule)} in it")
    if type(case.seed) is not int or case.seed < 0:
        got = case.seed if type(case.seed) is int else _kind(case.seed)
        raise ValueError(f"the seed must be a whole number 0 or more, got {got}")
    at = {}
    for what, name in (("killer", case.killer), ("victim", case.victim), ("arrested person", case.decoy)):
        if not isinstance(name, str):
            raise ValueError(f"the {what} must be a name, got {_kind(name)}")
        if name.upper() not in board.upper:
            raise ValueError(f"the {what}, {name!r}, is not on the board")
        at[what] = board.index(name)
    killer, victim, decoy = at["killer"], at["victim"], at["arrested person"]
    if victim == killer:
        raise ValueError("the victim is the killer")
    if victim == decoy:
        raise ValueError("the victim is the arrested person")
    if decoy == killer:
        raise ValueError("the arrested person is the killer")

    notes = [number for number, rule in enumerate(rules, 1) if (rule.scope, rule.match, rule.positive) == ("name", "is", False)]
    if len(notes) != 1:
        raise ValueError(f"the case holds {len(notes)} notes; it must hold one, as its last rule")
    if notes[0] != len(rules):
        raise ValueError(f"the note is rule {notes[0]} of {len(rules)}; it must be the last")
    told = rules[:-1]
    for number, rule in enumerate(told, 1):
        if rule.match == "is" and rule.scope not in RIDDLE_SCOPES:
            raise ValueError(f"rule {number} points a riddle at the killer's {rule.scope}; a riddle clue is about the "
                             "killer's line, or who is next to or near the killer")
        if rule.match == "is" and rule.value.upper() == board.upper[decoy]:
            raise ValueError(f"rule {number} is about the arrested person, whose riddle only the arrest prints")
    report = engine.audit(rules, board)
    if len(report.survivors) != 1:
        raise ValueError(f"the case has {len(report.survivors)} answers; it must have one")
    if report.killer != killer:
        raise ValueError(f"the case's answer is {board.names[report.killer]!r}, not the killer {case.killer!r}")
    if report.redundant:
        raise ValueError(f"rule {report.redundant[0] + 1} can be dropped, and the case still has one answer")
    struck = engine.decoys(rules, board, killer)
    if struck != [decoy]:
        raise ValueError(f"the note strikes {', '.join(repr(board.names[i]) for i in struck)}, "
                         f"not the arrested person {case.decoy!r}")
    free = engine.Rule("name", "is", board.names[victim], False)        # the victim, struck by the solver for free
    for number in range(1, len(rules)):
        if engine.survivors(rules[:number - 1] + rules[number:] + (free,), board) == [killer]:
            raise ValueError(f"rule {number} is needed only to strike the victim, whom a solver strikes for free")

    riddles = case.riddles
    if not isinstance(riddles, tuple) or not all(
            isinstance(pair, tuple) and len(pair) == 2 and isinstance(pair[0], str)
            and isinstance(pair[1], wording.Riddle) for pair in riddles):
        raise ValueError("the riddles must be a tuple of (name, wording.Riddle) pairs")
    given = {name.upper(): riddle for name, riddle in riddles}
    wanted = [board.names[victim], board.names[decoy]]
    for number, rule in enumerate(told, 1):
        if rule.match == "is":
            if rule.value.upper() not in given:
                raise ValueError(f"rule {number} is about {rule.value!r}, who has no riddle in the case")
            if rule.value.upper() not in map(str.upper, wanted):
                wanted.append(rule.value)
    for what, name in (("victim", wanted[0]), ("arrested person", wanted[1])):
        if name.upper() not in given:
            raise ValueError(f"the {what}, {name!r}, has no riddle in the case")
    if [name.upper() for name, _ in riddles] != [name.upper() for name in wanted]:
        raise ValueError(f"the riddles must be for {', '.join(map(repr, wanted))}, in that order; "
                         f"got {', '.join(repr(name) for name, _ in riddles)}")
    for number, rule in enumerate(rules, 1):
        _printed(f"rule {number}", rule, given[rule.value.upper()].text if rule.match == "is" and number < len(rules) else None)
    arrested = given[board.upper[decoy]].text
    # the arrest prints the riddle as sentence does, and sentence refuses one that holds the name as well
    _printed("the arrest", engine.Rule("line", "is", board.names[decoy]), arrested)
    wording.arrest(arrested)
    _printed("the victim's riddle", engine.Rule("line", "is", board.names[victim]), given[board.upper[victim]].text)
    return case
