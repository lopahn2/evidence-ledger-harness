"""Finding a document's own clause numbers, in code.

A register of requirements is only useful if each row names the clause the way
the document numbers it: "6.1", "(a)(1)", "Table 4". A model asked for that
tends to write a page number or a paraphrase instead. Since every ledger row
already carries a quote that code has located on a page, code can also walk up
from that line to the heading it sits under, and can list every numbered clause
of a document so that none is left out of the register.

The numbering styles recognised are the ones most engineering documents use:
decimal sections ("6", "6.1", "3-6.4"), headings led by a word ("SECTION 5 -",
"Appendix B"), parenthesised paragraphs as regulations use them ("(a)(1)(ii)"),
numbered steps ("Step 4:") and tables ("Table 4"). A candidate heading is kept
only if it continues the sequence seen so far, which is what separates
"7. DRIFT" from a line of prose that happens to start with a number. Lines of a
table of contents are passed over.

Nothing here knows about any particular document or task.
"""

from __future__ import annotations

import copy
import dataclasses
import re

from .pages import _REQUIREMENT, squash
from .units import UnitError, parse_unit

MAX_TEXT = 4000         # characters of a clause kept as its text
MIN_CONTENTS = 4        # a contents list has at least this many entries
AHEAD_LINES = 600       # how far ahead a second reading of the numbering looks
AHEAD_ENOUGH = 8        # sections that settle it
MAX_SECOND_LOOKS = 300  # per document
_CONTENTS = re.compile(r"(?:\.\s?){4,}\s*\d+\s*$")     # dot leaders and a page number
_WORDED = re.compile(
    r"^(section|sect\.|clause|article|part|chapter|appendix|annex|note)\s+"
    r"(\d{1,3}(?:[.\-]\d{1,3}){0,3}|[A-Z])\s*(?:[-–—:.]\s*|$)(.*)$", re.I)
_STEP = re.compile(r"^step\s+(\d{1,2}[A-Z]?)\s*[:.\-–—]\s*(.*)$", re.I)
_HYPHEN = re.compile(r"^(\d{1,2})-(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(\S.*)$")
_OTHER_NUMBER = re.compile(r"^(?:\d{1,5}(?:\.\d{1,3}){1,4}|\d{3,5})\s+([A-Z].*)$")
_MARKUP = re.compile(r"^[#>*\s]+")
_TABLE = re.compile(
    r"^(?:table|tbl\.?)\s+([A-Za-z]{0,2}\d+(?:[.\-]\d+)*[A-Za-z]?|[A-Z])(?![\w.])(.*)$", re.I)
_DECIMAL = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){0,4})(\.?)[):]?\s+(\S.*)$")
_PAREN = re.compile(r"^\(([a-z]{1,5}|[A-Z]|\d{1,2})\)\s*")
_TITLE = re.compile(r"^[*_]{0,2}[A-Z][\w ,'/\-]{1,70}\.[*_]{0,2}\s*(?=\()")
_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii",
          "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx")
_NOT_A_HEADING = {"times", "percent", "and", "or", "to", "of", "per", "x", "inches",
                  "feet", "for", "is", "are", "in"}
_PAGE_REF = re.compile(
    r"^(?:pp?|pg|page)\.?\s*\d+(?:\s*[-–]\s*\d+)?(?![\w.])[\s,;:.\-]*", re.I)
_SEVERAL = re.compile(
    r";|\s/\s|\s&\s|,\s*(?=\(|\d+\.\d)|\band\b(?=\s+(?:\d|\(|table|section|clause|§))",
    re.I)
_NUMBER = re.compile(
    r"(?P<lead>=|≤|≥|<|>|\$|\b(?:exceed|least|most|than|(?:factor|ratio|value) of|"
    r"capped at|limited to|taken as)\b)?\s*"
    r"(?<![\w.(§\-/⁄])(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d,]*\.\d)(?!\d)"
    r"\s?(?P<unit>%|[A-Za-zµΩ°][A-Za-zµΩ°/0-9]{0,7})?")
_WORD_UNITS = {"times": "times", "percent": "%", "feet": "ft", "foot": "ft",
               "inches": "in", "inch": "in", "pounds": "lb", "days": "day",
               "hours": "h", "minutes": "min", "volts": "V", "meters": "m",
               "metres": "m", "years": "yr", "kips": "kip"}
_ODD_LETTERS = set("CFHKSJtl")   # units by the book, but after a number rarely meant so
_CELLS = re.compile(r"\s*\|\s*|\s*,\s*|\t+")
_GAP = re.compile(r"\s*(?:\.\.\.+|…)\s*")


@dataclasses.dataclass
class Clause:
    """One numbered unit of a document."""

    id: str            # as the document numbers it
    page: int          # 1-based
    line: int          # index of its first line on that page
    title: str         # the heading, or the first words
    text: str = ""     # its words, up to the next clause

    @property
    def label(self) -> str:
        """The id with the heading after it, as a citation is usually written."""
        title = self.title.strip(" .:-")
        return f"{self.id} {title}".strip() if title else self.id

    @property
    def binding(self) -> bool:
        """Whether the words state a requirement or a limit, not only a heading."""
        return bool(_REQUIREMENT.search(self.text) or quantities(self.text))


class _Sequence:
    """The running position in each numbering style."""

    def __init__(self) -> None:
        self.decimal: list[int] = []
        self.label = ""                 # the current section as the document writes it
        self.weak = False               # the last number was taken on thin evidence
        self.anywhere = False           # a second reading: may open at any number
        self.base: tuple[list[int], str] | None = None   # where it stood before those
        self.paren: list[str] = []      # letter, number, roman, capital
        self.step = 0
        self.in_table = False

    # --- decimal sections ----------------------------------------------

    def decimal_ok(self, parts: list[int], dotted: bool, rest: str, marked: bool) -> bool:
        """Whether "6.1 Something" continues the numbering seen so far."""
        if parts[0] == 0 or not (rest[0].isalpha() or rest[0] in "*_`\"'["):
            return False
        written = re.sub(r"[^\w%]", "", rest.split()[0])
        first = written.lower()
        if first in _NOT_A_HEADING or _is_unit(first) or (
                len(written) > 1 and not written.isupper() and _is_unit(written)):
            return False
        current = self.decimal
        self.weak = False
        if len(parts) == 1:
            words = rest.split()
            capitals = sum(1 for w in words[:4] if w.isupper() and len(w) > 1)
            strong = marked or capitals >= min(2, len(words))
            self.weak = not strong
            if not strong and (not dotted or len(rest) > 90):
                return False       # prose, or a list item running on
            if not strong and (self.in_table or (
                    len(current) > 1 and parts[0] != current[0] + 1)):
                return False       # a numbered row or list item, not the next section
            if strong and dotted:  # a real heading may also restart the count
                return parts[0] <= (current[0] + 3 if current else 30)
            if not current:
                # "29 CFR ..." in a title is a designation, not section 29
                return parts[0] <= (20 if capitals and not marked else 2)
            return current[0] < parts[0] <= current[0] + 3
        # a document quoted in part may open at 1.4 and go on at 2.2
        low = 9 if rest[0].isupper() else 2
        if not current:
            if self.anywhere:      # what follows has to bear it out (see _again)
                return parts[0] <= 30
            return parts[0] <= 30 and parts[1] <= low and all(p <= 2 for p in parts[2:])
        if parts[0] != current[0]:
            # "7.1" straight after section 6: the heading line itself was not seen
            return (current[0] < parts[0] <= current[0] + 2 and parts[1] <= low
                    and all(p <= 2 for p in parts[2:]))
        shared = 0
        while shared < min(len(parts), len(current)) and parts[shared] == current[shared]:
            shared += 1
        if shared == len(parts):
            return False           # the same number again: a reference, not a heading
        if shared == len(current):
            return len(parts) <= shared + 2 and all(p <= low for p in parts[shared:])
        return current[shared] < parts[shared] <= current[shared] + 4 and all(
            p <= 2 for p in parts[shared + 1:])

    # --- parenthesised paragraphs --------------------------------------

    def _level(self, token: str, stack: list[str]) -> int:
        if token.isdigit():
            return 1
        if token.isupper():
            return 3
        if token in _ROMAN and len(stack) >= 2:
            if len(stack) == 2 and token == "i":
                return 2
            if len(stack) > 2 and stack[2] in _ROMAN and (
                    _ROMAN.index(token) - _ROMAN.index(stack[2]) in (1, 2)):
                return 2
        return 0 if len(token) == 1 else -1

    def paren_ok(self, tokens: list[str]) -> list[str] | None:
        """The full paragraph id after these leading tokens, or None if they do not fit."""
        stack = list(self.paren)
        last_level = None
        for token in tokens:
            level = self._level(token, stack)
            if level < 0 or level > len(stack):
                return None        # "(2)" with no "(a)" above it
            if last_level is not None and level != last_level + 1:
                return None        # "(a)(1)" goes one level down, never sideways
            previous = stack[level] if level < len(stack) else None
            opening = previous is None or last_level is not None
            if not _follows(level, None if opening else previous, token,
                            first_ever=not self.paren and not stack):
                return None
            stack = stack[:level] + [token]
            last_level = level
        return stack


def _follows(level: int, previous: str | None, token: str, first_ever: bool) -> bool:
    if level == 1:
        return int(token) <= 2 if previous is None else (
            int(previous) < int(token) <= int(previous) + 4)
    if level == 2:
        return token == "i" if previous is None else (
            _ROMAN.index(token) - _ROMAN.index(previous) in (1, 2))
    if previous is None:
        # a document quoted in part may open at (b) or (c), not later
        return ord(token) - ord("A" if level == 3 else "a") <= (2 if first_ever else 1)
    return 0 < ord(token) - ord(previous) <= 3


def _is_unit(word: str) -> bool:
    if not word or word in ("a", "an", "the"):
        return False
    try:
        parse_unit(word)
    except UnitError:
        return False
    return len(word) > 1 or word in "mVAW%"


def _strip(line: str) -> str:
    return " ".join(_MARKUP.sub("", line).replace("**", "").split())


def scan(pages: list[str]) -> list[Clause]:
    """Every numbered clause of a document, in reading order."""
    lines: list[tuple[int, int, str, bool]] = []
    for page_no, page in enumerate(pages, 1):
        for line_no, raw in enumerate(page.splitlines()):
            line = _strip(raw)
            if line and not line.startswith("```"):
                lines.append((page_no, line_no, line, raw.lstrip().startswith("#")))
    seq = _Sequence()
    found: list[Clause] = []
    bodies: list[list[str]] = []
    weak_from: int | None = None    # the first heading of a run taken on thin evidence
    looks = 0
    for at, (page_no, line_no, line, marked) in enumerate(lines):
        clause = _heading(seq, line, page_no, line_no, marked)
        if clause is None and looks < MAX_SECOND_LOOKS and _numbered(line):
            looks += 1
            again = _again(seq, lines, at, found, bodies, weak_from)
            if again is not None:
                seq, clause, keep, merge = again
                if merge and keep:      # list items: their words belong to the clause above
                    for body in bodies[keep:]:
                        bodies[keep - 1].extend(body)
                del found[keep:], bodies[keep:]
        if clause is not None:
            if seq.base is None:
                weak_from = None
            elif weak_from is None:
                weak_from = len(found)
            found.append(clause)
            bodies.append([line])
        elif bodies:
            bodies[-1].append(line)
    for clause, body in zip(found, bodies):
        clause.text = " ".join(body)[:MAX_TEXT]
    return found


def _numbered(line: str) -> tuple[str, list[int], bool, str] | None:
    """(as written, parts, dotted, the rest) of a line that opens with a section number."""
    hyphen = _HYPHEN.match(line)
    if hyphen:
        return (f"{hyphen.group(1)}-{hyphen.group(2)}",
                [int(hyphen.group(1))] + [int(p) for p in hyphen.group(2).split(".")],
                True, hyphen.group(3))
    decimal = _DECIMAL.match(line)
    if decimal:
        written = decimal.group(1)
        return (written, [int(p) for p in written.split(".")], bool(decimal.group(2)),
                decimal.group(3))
    return None


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _sections_ahead(seq: _Sequence, lines: list[tuple[int, int, str, bool]],
                    start: int, stop: int, enough: int) -> tuple[int, int]:
    """How many sections a sequence would take from the lines ahead, counting only
    those taken on firm evidence ("1.2 Scope", not "2." which a list item also is)."""
    seq = copy.deepcopy(seq)
    taken, at = 0, start
    for at in range(start, min(stop, len(lines))):
        page, line_no, line, marked = lines[at]
        numbered = _numbered(line)
        clause = _heading(seq, line, page, line_no, marked)
        if clause is not None and numbered and clause.id == numbered[0] and not seq.weak:
            taken += 1
            if taken >= enough:
                break
    return taken, at + 1


def _again(seq: _Sequence, lines: list[tuple[int, int, str, bool]], at: int,
           found: list[Clause], bodies: list[list[str]], weak_from: int | None):
    """A numbered line the sequence refused: was the sequence itself misled?

    Three things mislead it. Numbered list items inside a section read as the
    next sections ("2.", "3." under 1.6), after which the real "1.7" no longer
    fits. A table of contents printed without dot leaders reads as the document,
    after which the document itself, starting again at 1, no longer fits. And a
    volume of several parts starts its numbering again in each.

    The line is tried against where the sequence stood before the list, and
    against a fresh start. Either is taken only if it explains clearly more of
    the numbering that follows than staying the course does.

    Returns (sequence, clause, how many clauses found so far to keep, whether the
    dropped ones' words go to the clause above), or None.
    """
    page, line_no, line, marked = lines[at]
    numbered = _numbered(line)
    options: list[tuple[_Sequence, int | None]] = []
    if (seq.base is not None and seq.base[0] and weak_from is not None
            and len(numbered[1]) > 1 and page - found[weak_from].page <= 3
            and len(found) - weak_from <= 40):
        before = _Sequence()
        before.decimal, before.label = list(seq.base[0]), seq.base[1]
        options.append((before, weak_from))
    fresh = _Sequence()
    fresh.anywhere = True
    options.append((fresh, None))
    for trial, keep in options:
        clause = _heading(trial, line, page, line_no, marked)
        if clause is None or clause.id != numbered[0]:
            continue
        ahead, stop = _sections_ahead(trial, lines, at + 1, at + 1 + AHEAD_LINES, AHEAD_ENOUGH)
        ahead += 0 if trial.weak else 1
        stay, _ = _sections_ahead(seq, lines, at + 1, stop, AHEAD_ENOUGH)
        # going back to where the numbering stood needs less to bear it out than
        # starting over does
        if ahead < (2 if keep is not None else 3) or ahead < stay + 2:
            continue
        if keep is not None:
            return trial, clause, keep, True
        return trial, clause, _contents_from(clause, found, bodies), False
    return None


def _contents_from(clause: Clause, found: list[Clause], bodies: list[list[str]]) -> int:
    """Where a contents list began, if what was found so far was one; else all of it.

    An entry of a contents list is a heading and little else, and its number
    comes again in the document.
    """
    first = next((i for i, c in enumerate(found) if c.id == clause.id), None)
    if first is None or len(found) - first < MIN_CONTENTS:
        return len(found)
    was, now = _letters(found[first].title), _letters(clause.title)
    if was and now and not (was.startswith(now) or now.startswith(was)):
        return len(found)
    thin = sum(1 for c, body in zip(found[first:], bodies[first:])
               if len(body) <= 2 and (c.title or len(" ".join(body)) < 80))
    return first if thin >= 0.7 * (len(found) - first) else len(found)


def words(clause: Clause, limit: int = 420) -> str:
    """The clause's words, cut for a list."""
    return clause.text if len(clause.text) <= limit else clause.text[:limit].rstrip() + " ..."


def _heading(seq: _Sequence, line: str, page: int, line_no: int,
             marked: bool) -> Clause | None:
    if _CONTENTS.search(line):
        return None                # a line of the table of contents
    table = _TABLE.match(line)
    if table:
        rest = table.group(2).strip()
        if (not rest or rest[0] in "-–—:.(" or line[:5].isupper()
                or (rest[0].isupper() and not rest.endswith("."))):
            seq.in_table = True
            return Clause(f"Table {table.group(1)}", page, line_no,
                          rest.strip(" -–—:.")[:80])
    worded = _WORDED.match(line)
    if worded:
        word, number, rest = worded.group(1), worded.group(2), worded.group(3).strip()
        titled = bool(rest) and rest[0].isupper() and len(rest) <= 90
        if word.lower() == "note":         # a note on a drawing: its text is the note
            if rest and number.isdigit():
                seq.paren, seq.step, seq.in_table = [], 0, False
                return Clause(f"Note {number}", page, line_no, "")
            return None
        # "Section 12.8.1. This will be ..." is a sentence that wrapped, not a heading
        after = line[worded.start(3) - 3:worded.start(3)] if rest else ""
        if "." in after and not line.isupper():
            titled = False
        if (titled or (not rest and line.isupper())) and not rest.endswith(","):
            plain = word.lower().rstrip(".") in ("section", "sect", "clause", "article")
            seq.label = number if plain else f"{word.capitalize()} {number}"
            if plain and re.fullmatch(r"\d+(?:\.\d+)*", number):
                seq.decimal = [int(p) for p in number.split(".")]
            seq.paren, seq.step, seq.in_table, seq.base = [], 0, False, None
            return Clause(seq.label, page, line_no, _title(rest))
    step = _STEP.match(line)
    if step:
        number = int(re.match(r"\d+", step.group(1)).group(0))
        if number == 1 or seq.step <= number <= seq.step + 2:
            seq.step = number
            prefix = f"{seq.label} " if seq.label else ""
            return Clause(f"{prefix}Step {step.group(1)}", page, line_no,
                          _title(step.group(2)))
    numbered = _numbered(line)
    if numbered:
        written, parts, dotted, rest = numbered
        if len(parts) >= 3:
            # "2-4.7.1 1808.2 Design for capacity. [Supplement]": a paragraph that
            # amends a section of another code names that section before its title
            other = _OTHER_NUMBER.match(rest)
            if other:
                rest = other.group(1)
        before = (list(seq.decimal), seq.label)
        if seq.decimal_ok(parts, dotted, rest, marked):
            if not seq.weak:
                seq.base = None
            elif seq.base is None:
                seq.base = before
            seq.decimal, seq.label = parts, written
            seq.paren, seq.step, seq.in_table = [], 0, False
            return Clause(written, page, line_no, _title(rest))
    tokens, rest = [], line
    while len(tokens) < 4:
        paren = _PAREN.match(rest)
        if not paren:
            break
        tokens.append(paren.group(1))
        rest = rest[paren.end():]
        titled = _TITLE.match(rest)
        if titled:
            rest = rest[titled.end():]
    if tokens and not re.match(r"(?:of|and|or|through|to|in)\b|[,;.)]", rest):
        stack = seq.paren_ok(tokens)
        if stack is not None:
            seq.paren = stack
            return Clause(seq.label + "".join(f"({t})" for t in stack), page, line_no, "")
    return None


_SENTENCE = re.compile(r"\b(shall|must|will|may|is|are|be|was|were|has|have|does|do)\b", re.I)


def _title(rest: str) -> str:
    """The heading words of a clause, when it has a heading.

    "6.1 Zone design shear. The design unit shear ..." has one; "4.4 A scaffold
    with a height to base width ratio of more than four ..." is a sentence, and
    a sentence is not a name for a clause.
    """
    rest = rest.strip(" *_")
    cut = re.search(r"(?<=[a-z)])[.:](?:\s|$)", rest)
    head = (rest[:cut.start()] if cut else rest).strip()
    if len(head) > 70 or len(head.split()) > 7 or _SENTENCE.search(head):
        return ""
    if not cut and not head.isupper() and len(head.split()) > 4:
        return ""                  # a line of running text that did not end yet
    return head


def excerpt(clause: Clause, limit: int = 160) -> str:
    """What a clause is about, in its own first words and without its numbers."""
    text = clause.text
    for lead in (clause.id, clause.title):
        at = text.find(lead) if lead else -1
        if 0 <= at <= 12:
            text = text[at + len(lead):]
    text = re.sub(r"^[\s.:()\-–—*]+", "", text)
    text = re.sub(r"\([a-z0-9]{1,4}\)\s*", "", text[:400])
    number = re.search(r"\d", text)
    if number and len(text[:number.start()].split()) >= 6:
        text = text[:number.start()]
    else:
        text = " ".join(re.sub(r"\S*\d\S*", " ", text).split())
    text = re.sub(r"[\s(\[,;:\-–—]+$", "", text)
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0]
    return text.strip()


def locate(pages: list[str], page: int, quote: str) -> tuple[int, int] | None:
    """Where a quote starts: (page, line index), looking on the cited page first."""
    first = next((squash(p) for p in _GAP.split(quote) if squash(p)), "")
    if not first:
        return None
    for number in [page] + [n for n in range(1, len(pages) + 1) if n != page]:
        if not 1 <= number <= len(pages):
            continue
        joined, starts = "", []
        for line in pages[number - 1].splitlines():
            starts.append(len(joined))
            joined += squash(line)
        at = joined.find(first)
        if at >= 0:
            return number, max(i for i, start in enumerate(starts) if start <= at)
    return None


def clause_at(found: list[Clause], page: int, line: int) -> Clause | None:
    """The innermost clause that starts at or above a position."""
    best = None
    for clause in found:
        if (clause.page, clause.line) > (page, line):
            break
        best = clause
    return best


def row_label(page_text: str, line: int) -> str:
    """For a line of a schedule or a data file: the words that name the row.

    A row of a table has no clause number; what identifies it is its key, which
    is how such a row is cited ("entry EY-1", "key sds").
    """
    lines = page_text.splitlines()
    if not 0 <= line < len(lines):
        return ""
    text = lines[line].strip()
    key = re.match(r'^[{\s,]*"([^"]{1,40})"\s*:', text)
    if key:
        return key.group(1)
    cells = [c.strip(" \"'") for c in _CELLS.split(text) if c.strip(" \"'")]
    if len(cells) < 2:
        return ""
    named = [c for c in cells[:3] if not re.fullmatch(r"[-+]?[\d.,]+%?", c) and len(c) <= 60]
    return " / ".join(named[:2])


def heading_above(page_text: str, line: int, reach: int = 40) -> str:
    """The nearest unnumbered heading above a line: a short line in capitals or
    ending in a colon ("RESPONSE", "Notes:"). Used where nothing is numbered."""
    lines = page_text.splitlines()
    for at in range(min(line, len(lines) - 1), max(line - reach, -1), -1):
        text = _strip(lines[at]).strip()
        words = text.rstrip(":").split()
        if not 1 <= len(words) <= 6 or len(text) > 60 or text.endswith((".", ",", ";")):
            continue
        letters = [ch for ch in text if ch.isalpha()]
        if len(letters) < 3:
            continue
        if text.endswith(":") or all(ch.isupper() for ch in letters):
            return text.rstrip(":").strip()
    return ""


def is_page_ref(clause: str) -> bool:
    """Whether a "clause" is only a page number, which locates nothing in a register."""
    clause = clause.strip()
    rest = _PAGE_REF.sub("", clause, count=1)
    return rest != clause and not re.search(r"\d|\([a-z]\)", rest)


def strip_page_ref(clause: str) -> str:
    return _PAGE_REF.sub("", clause.strip(), count=1).strip(" ,;:-()")


def several(text: str) -> bool:
    """Whether a document or clause cell names more than one source."""
    return bool(_SEVERAL.search(text or ""))


def quantities(text: str, limit: int = 6) -> list[tuple[float, str]]:
    """The numbers a clause states as limits, with their units, without repeats.

    A number counts when a unit follows it, or when the words in front of it
    make it a limit ("= 1.25", "not exceed 2.5"). Numbers that are part of a
    reference ("Section 12.10.1", "Table 3-1") are left out.
    """
    out: list[tuple[float, str]] = []
    for match in _NUMBER.finditer(text):
        lead, unit = match.group("lead") or "", match.group("unit") or ""
        if unit.lower() in _WORD_UNITS:
            unit = _WORD_UNITS[unit.lower()]
        elif unit and unit != "%" and (unit in _ODD_LETTERS or not _is_unit(unit)):
            unit = ""
        if lead == "$":
            unit = "$"
        if not unit:
            symbol = lead in ("=", "≤", "≥", "<", ">")
            if not symbol and not (lead and "." in match.group("num")):
                continue
        entry = (float(match.group("num").replace(",", "")), unit)
        if entry not in out:
            out.append(entry)
        if len(out) >= limit:
            break
    return out


def value_text(found: list[tuple[float, str]]) -> tuple[str, str]:
    """(value cell, unit cell): a bare number when the clause states exactly one."""
    if not found:
        return "", ""
    if len(found) == 1:
        return f"{found[0][0]:g}", found[0][1]
    return "; ".join(f"{n:g} {u}".strip() for n, u in found), ""


def ratios(text: str) -> str:
    """A limit as written, with each percentage also given as its ratio."""
    return re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s?%(?!\s*\()",
                  lambda m: f"{m.group(1)} % ({float(m.group(1)) / 100:g})", text)


def with_ratio(value: str, unit: str) -> str:
    """A value with its unit; a percentage also as the ratio it stands for."""
    if unit == "%":
        try:
            return f"{value} % ({float(value) / 100:g})"
        except ValueError:
            pass
    return f"{value} {unit}".strip()
