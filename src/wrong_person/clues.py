"""
clues.py - picks a case's clues on a chapter's board, and proves the case before it is handed over.

The clues a case may use are the engine's rules (engine.rule_space) on the letter sets
below, less the rules about a named person that a clue may not be: a riddle clue points
at the riddle person's line, or beside them, never at a whole page or chapter.

For speed while choosing, each rule's survivors on a board are held as one whole number,
bit i set when suspect i satisfies the rule. Only the choosing reads them: the proof of a
case uses the engine and the wording alone.
"""
import string

from . import engine

# Compound letter sets: crime words of three to five letters, none with a letter twice
CRIME_WORDS = ("RIP", "GUN", "AXE", "SPY", "COP", "DNA", "FBI", "JAIL", "HELP", "CLUE", "STAB", "TRAP", "ROPE",
               "DUSK", "LOCK", "MASK", "TOMB", "SLAY", "FANG", "KNIFE", "GUILT", "CRIME", "DEATH", "GHOST", "NIGHT",
               "BLAME", "VENOM", "PROWL", "SNEAK", "GRAVE", "CRYPT")
LETTER_SETS = tuple(string.ascii_uppercase) + CRIME_WORDS       # A to Z, then the crime words
RIDDLE_SCOPES = ("line", "next_to", "near")                     # where a riddle clue may point (decision 17)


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
