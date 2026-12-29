"""Reading project files one page at a time, and checking quotes against them.

The harness never puts a whole document into the conversation. It extracts the
text of each page once, serves single pages on request, and can tell in code
whether a quoted sentence really is on the page a ledger row cites.
"""

from __future__ import annotations

import dataclasses
import io
import re
import shlex
import unicodedata
import zipfile

from .taskio import TaskIO, TaskIOError, relative, resolve

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm",
    ".py", ".ini", ".toml", ".log", ".rst", ".tex", ".dxf", ".ifc", ".svg", ".sql"}
LINES_PER_PAGE = 60       # a plain-text file without form feeds is cut like this
MAX_FILE_BYTES = 80 << 20  # larger files are listed but not indexed
MAX_LISTED = 3000
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("“"): '"', ord("”"): '"', ord("‘"): "'", ord("’"): "'", 0xAD: None}
_GAP = re.compile(r"\s*(?:\.\.\.+|…)\s*")
_PAGE_NO = re.compile(r"\bpage\s+\d+(\s+of\s+\d+)?\b", re.I)
# words that mark a line as a requirement, a limit or a table worth opening
_REQUIREMENT = re.compile(
    r"\b(shall|must|required|requires?|not exceed|at least|not less|no less|not more|"
    r"no more|minimum|maximum|limit(ed)?|prohibited|table \d)", re.I)


def normalize(text: str) -> str:
    """Folds case, dashes, quotes and whitespace so quotes compare robustly."""
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).translate(_QUOTES)
    return " ".join(text.casefold().split())


def squash(text: str) -> str:
    """`normalize`, with all whitespace removed (PDF tables space irregularly)."""
    return normalize(text).replace(" ", "")


def contains_quote(page_text: str, quote: str) -> bool:
    """Whether `quote` appears on the page; `...` in the quote skips words."""
    haystack, at = squash(page_text), 0
    for part in _GAP.split(quote):
        needle = squash(part)
        if not needle:
            continue
        found = haystack.find(needle, at)
        if found < 0:
            return False
        at = found + len(needle)
    return True


@dataclasses.dataclass
class QuoteCheck:
    ok: bool
    message: str = ""          # one short line for the model when not ok
    found_page: int | None = None


@dataclasses.dataclass
class FileInfo:
    path: str    # relative to the working directory when inside it
    size: int


class PageIndex:
    """Page texts of the task's files, extracted on demand and kept."""

    def __init__(self, task: TaskIO, exclude: tuple[str, ...] = ()):
        self.task = task
        self.exclude = exclude
        self._pages: dict[str, list[str]] = {}
        self._notes: dict[str, str] = {}
        self._files: list[FileInfo] | None = None
        self.pages_served = 0
        self.opened: dict[str, set[int]] = {}

    def add_virtual(self, name: str, pages: list[str]) -> None:
        """Registers text that is not a file, such as the task statement ("@task")."""
        self._pages[name] = pages
        self._notes[name] = "virtual"

    # --- files -----------------------------------------------------------

    async def files(self, refresh: bool = False) -> list[FileInfo]:
        if self._files is not None and not refresh:
            return self._files
        find = "find . -type f ! -path '*/.git/*' ! -path '*/node_modules/*'"
        listed = await self.task.exec(
            f"({find} -exec stat -c '%s\t%n' {{}} + 2>/dev/null"
            f" || {find} -exec stat -f '%z\t%N' {{}} +) | head -n {MAX_LISTED}", 120)
        out: list[FileInfo] = []
        for line in listed.get("output", "").splitlines():
            size, _, path = line.partition("\t")
            if not size.isdigit() or not path:
                continue
            path = path[2:] if path.startswith("./") else path
            if any(path.startswith(prefix) for prefix in self.exclude):
                continue
            out.append(FileInfo(path, int(size)))
        self._files = sorted(out, key=lambda f: f.path)
        return self._files

    def key(self, path: str) -> str:
        return path if path.startswith("@") else relative(self.task.workdir, path)

    # --- pages -----------------------------------------------------------

    async def pages(self, path: str) -> list[str]:
        key = self.key(path)
        if key not in self._pages:
            self._pages[key], self._notes[key] = await self._extract(key)
        return self._pages[key]

    def note(self, path: str) -> str:
        return self._notes.get(self.key(path), "")

    async def page(self, path: str, number: int) -> str:
        pages = await self.pages(path)
        if not pages:
            raise TaskIOError(
                f"{path} has no readable text ({self.note(path) or 'binary file'})")
        if not 1 <= number <= len(pages):
            raise TaskIOError(f"{path} has pages 1..{len(pages)}, not {number}")
        self.pages_served += 1
        self.opened.setdefault(self.key(path), set()).add(number)
        return pages[number - 1]

    def unopened(self, max_pages: int = 40) -> dict[str, list[int]]:
        """Pages of the shorter documents that were never opened, by file.

        Long reference works are left out: nobody reads a 400-page standard cover
        to cover, the clauses the project cites in it are searched for instead.
        """
        gaps: dict[str, list[int]] = {}
        for key, pages in self._pages.items():
            if key.startswith("@") or not pages or len(pages) > max_pages:
                continue
            if not key.lower().endswith((".pdf", ".docx", ".md", ".txt", ".xlsx", ".csv",
                                         ".pptx")):
                continue
            seen = self.opened.get(key, set())
            missing = [n for n in range(1, len(pages) + 1)
                       if n not in seen and pages[n - 1].strip()]
            if missing:
                gaps[key] = missing
        return gaps

    def coverage(self) -> str:
        """Which pages have been opened so far, one line per file."""
        lines = []
        for key in sorted(self.opened):
            if key.startswith("@"):
                continue
            pages, total = sorted(self.opened[key]), len(self._pages.get(key, []))
            runs, start, prev = [], pages[0], pages[0]
            for number in pages[1:] + [None]:
                if number is not None and number == prev + 1:
                    prev = number
                    continue
                runs.append(str(start) if start == prev else f"{start}-{prev}")
                if number is not None:
                    start = prev = number
            lines.append(f"- {key}: p.{', '.join(runs)} of {total}")
        return "\n".join(lines)

    async def _extract(self, key: str) -> tuple[list[str], str]:
        path = resolve(self.task.workdir, key)
        lower = key.lower()
        ext = lower[lower.rfind("."):] if "." in lower.rsplit("/", 1)[-1] else ""
        sized = await self.task.exec(
            f"stat -c %s {shlex.quote(path)} 2>/dev/null || stat -f %z {shlex.quote(path)}",
            60)
        size_text = sized.get("output", "").strip().splitlines()[-1:] or [""]
        if sized.get("exit_code") != 0 or not size_text[0].isdigit():
            raise TaskIOError(f"{key}: no such file")
        if int(size_text[0]) > MAX_FILE_BYTES:
            return [], f"{int(size_text[0])} bytes: too large to index, use bash"
        data = await self.task.read_file(path)
        try:
            if ext == ".pdf" or data[:5] == b"%PDF-":
                return await self._pdf(path, data)
            if ext in (".xlsx", ".xlsm"):
                return _xlsx(data), "one page per sheet"
            if ext == ".docx":
                return _docx(data), "a .docx has no fixed pages: cut by page breaks"
            if ext == ".pptx":
                return _pptx(data), "one page per slide"
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return [], f"could not extract text: {type(exc).__name__}: {exc}"
        if ext == ".dxf":
            drawn = _dxf(data.decode("utf-8", "replace"))
            if drawn:
                return drawn, ("dxf drawing: its notes and labels, then its geometry as"
                               " coordinates; the file itself is for scripts")
        if ext in TEXT_EXTENSIONS or _looks_like_text(data):
            return _plain(data.decode("utf-8", "replace")), "plain text"
        return [], "binary file"

    async def _pdf(self, path: str, data: bytes) -> tuple[list[str], str]:
        try:
            import pypdf  # pylint: disable=import-outside-toplevel
        except ImportError:
            pypdf = None
        if pypdf is not None:
            reader = pypdf.PdfReader(io.BytesIO(data))
            pages = [(page.extract_text() or "") for page in reader.pages]
            if any(p.strip() for p in pages):
                return pages, "pdf"
        # No text layer, or no pypdf: try the task container's own pdftotext.
        scratch = "/tmp/evidence-ledger/pdftotext.txt"
        made = await self.task.exec(
            f"mkdir -p /tmp/evidence-ledger && pdftotext -layout {shlex.quote(path)}"
            f" {scratch}", 300)
        if made.get("exit_code") == 0:
            text = (await self.task.read_file(scratch)).decode("utf-8", "replace")
            pages = text.split("\f")
            return (pages[:-1] if pages and not pages[-1].strip() else pages), "pdf"
        return [], "pdf without a text layer (a scanned drawing?): look at it with view_image"

    async def outline(self, path: str) -> list[tuple[int, str, int, int]]:
        """One line per page: (page, first own line, words, requirement lines).

        Lines repeated on most pages (running headers and footers) are skipped,
        so the first line shown is the page's own heading.
        """
        pages = await self.pages(path)
        seen: dict[str, int] = {}
        for text in pages:
            for line in {normalize(l) for l in text.splitlines() if l.strip()}:
                seen[line] = seen.get(line, 0) + 1
        common = {l for l, n in seen.items() if len(pages) > 2 and n > len(pages) * 0.6}
        out = []
        for number, text in enumerate(pages, 1):
            lines = [l for l in text.splitlines() if l.strip()]
            own = [l for l in lines if normalize(_PAGE_NO.sub("", l)) not in common
                   and not _PAGE_NO.search(l)]
            heading = " ".join((own[0] if own else "").split())[:90]
            hits = sum(1 for l in lines if _REQUIREMENT.search(l))
            out.append((number, heading, len(text.split()), hits))
        return out

    # --- quotes ----------------------------------------------------------

    async def check_quote(self, file: str, page: int, quote: str) -> QuoteCheck:
        """Checks in code that `quote` is on `page` of `file`."""
        try:
            pages = await self.pages(file)
        except TaskIOError as exc:
            return QuoteCheck(False, str(exc))
        if not pages:
            return QuoteCheck(False, f"{file} has no readable text ({self.note(file)})")
        if 1 <= page <= len(pages) and contains_quote(pages[page - 1], quote):
            return QuoteCheck(True, found_page=page)
        for number, text in enumerate(pages, 1):
            if contains_quote(text, quote):
                return QuoteCheck(
                    False, f"the quote is on page {number} of {file}, not page {page}",
                    found_page=number)
        if not 1 <= page <= len(pages):
            return QuoteCheck(False, f"{file} has pages 1..{len(pages)}, not {page}")
        nearest = _nearest_line(pages[page - 1], quote)
        hint = f"; nearest line there: \"{nearest}\"" if nearest else ""
        return QuoteCheck(False, f"quote not found on {file} p.{page}{hint}")

    # --- search ----------------------------------------------------------

    async def search(self, query: str, glob: str | None = None,
                     max_hits: int = 30) -> list[tuple[str, int, str]]:
        """Finds lines containing `query` (case-insensitive) as (file, page, line)."""
        needle = normalize(query)
        pattern = None
        if glob:
            pattern = re.compile(
                "^" + re.escape(glob).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.I)
        hits: list[tuple[str, int, str]] = []
        for info in await self.files():
            if pattern and not pattern.match(info.path):
                continue
            try:
                pages = await self.pages(info.path)
            except TaskIOError:
                continue
            for number, text in enumerate(pages, 1):
                for line in text.splitlines():
                    if needle in normalize(line):
                        hits.append((info.path, number, " ".join(line.split())[:240]))
                        if len(hits) >= max_hits:
                            return hits
        return hits


def _looks_like_text(data: bytes) -> bool:
    head = data[:4096]
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return len(data) > 0 and sum(b < 9 for b in head) == 0 and len(head) < 4096
    return True


def _plain(text: str) -> list[str]:
    if "\f" in text:
        pages = text.split("\f")
        return pages[:-1] if not pages[-1].strip() else pages
    lines = text.splitlines()
    if len(lines) <= LINES_PER_PAGE:
        return [text]
    return ["\n".join(lines[i:i + LINES_PER_PAGE])
            for i in range(0, len(lines), LINES_PER_PAGE)]


_DXF_TEXT = ("TEXT", "MTEXT", "ATTRIB", "ATTDEF")
_DXF_SHAPES = ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "INSERT", "DIMENSION",
               "POINT", "ELLIPSE", "SPLINE", "HATCH", "SOLID", "LEADER")
_DXF_MAX_SHAPES = 600


def _dxf_words(raw: str) -> list[str]:
    """The lines of a drawing text, without the drawing program's formatting codes."""
    text = raw.replace("\\P", "\n").replace("\\X", "\n").replace("^J", "\n")
    text = re.sub(r"\\[ACFHQTWfLlOoKk][^;\\]*;", "", text)
    text = re.sub(r"\\S([^;^/#]*)[\^/#]([^;]*);", r"\1/\2", text)
    text = text.replace("%%d", "°").replace("%%D", "°").replace("%%c", "⌀").replace(
        "%%C", "⌀").replace("%%p", "±").replace("%%P", "±").replace("\\~", " ")
    text = re.sub(r"[{}]", "", text)
    return [" ".join(line.split()) for line in text.split("\n") if line.strip()]


def _dxf(text: str) -> list[str]:
    """A DXF drawing as pages a reader can use.

    The file is thousands of lines of group codes. What a reader needs from it
    is what is written on the sheet (notes, labels, dimensions) and where
    things are. So: a summary, then every text in reading order, one line each
    with its layer and position after it, then the geometry as coordinates.
    """
    lines = text.splitlines()
    if len(lines) < 4 or "SECTION" not in text[:4000]:
        return []
    pairs = [(lines[i].strip(), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]
    entities: list[dict] = []
    section, current, expect_name = "", None, False
    for code, value in pairs:
        if code == "0":
            if value == "SECTION":
                expect_name = True
            elif value == "ENDSEC":
                section = ""
            current = None
            if section in ("ENTITIES", "BLOCKS") and value in _DXF_TEXT + _DXF_SHAPES:
                current = {"type": value, "layer": "0", "text": "", "more": "",
                           "x": [], "y": [], "v": {}}
                entities.append(current)
            continue
        if expect_name and code == "2":
            section, expect_name = value, False
            continue
        if current is None:
            continue
        if code == "8":
            current["layer"] = value
        elif code == "1":
            current["text"] = value
        elif code == "3":
            current["more"] += value
        elif code in ("10", "11", "13", "14"):
            current["x"].append((code, value))
        elif code in ("20", "21", "23", "24"):
            current["y"].append((code, value))
        elif code in ("2", "40", "42", "50", "51", "70"):
            current["v"].setdefault(code, value)

    def num(value: str) -> float:
        try:
            return float(value)
        except ValueError:
            return 0.0

    def point(entity: dict, code: str, nth: int = 0) -> tuple[float, float] | None:
        xs = [v for c, v in entity["x"] if c == code]
        ys = [v for c, v in entity["y"] if c == str(int(code) + 10)]
        if nth < len(xs) and nth < len(ys):
            return num(xs[nth]), num(ys[nth])
        return None

    def at(p) -> str:
        return f"({p[0]:g}, {p[1]:g})" if p else "(?)"

    texts, shapes = [], []
    counts: dict[str, dict[str, int]] = {}
    for entity in entities:
        kind = entity["type"]
        per = counts.setdefault(entity["layer"], {})
        per[kind] = per.get(kind, 0) + 1
        if kind in _DXF_TEXT:
            words = _dxf_words(entity["more"] + entity["text"])
            if words:
                texts.append((entity["layer"], point(entity, "10") or (0.0, 0.0), words))
        elif kind == "DIMENSION":
            label = " ".join(_dxf_words(entity["text"])) if entity["text"] else ""
            measured = entity["v"].get("42")
            shapes.append(f"DIMENSION [{entity['layer']}] {label or '<measured>'}"
                          + (f" = {num(measured):g}" if measured else "")
                          + f" from {at(point(entity, '13'))} to {at(point(entity, '14'))}")
            if label and label != "<>":
                texts.append((entity["layer"], point(entity, "10") or (0.0, 0.0),
                              [f"{label} (dimension)"]))
        elif kind == "LINE":
            shapes.append(f"LINE [{entity['layer']}] {at(point(entity, '10'))} to"
                          f" {at(point(entity, '11'))}")
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            count = sum(1 for c, _ in entity["x"] if c == "10")
            points = [at(point(entity, "10", n)) for n in range(min(count, 24))]
            closed = " closed" if int(num(entity["v"].get("70", "0"))) & 1 else ""
            shapes.append(f"POLYLINE [{entity['layer']}]{closed} {count} points: "
                          + " ".join(points) + (" ..." if count > 24 else ""))
        elif kind in ("CIRCLE", "ARC"):
            sweep = (f" from {num(entity['v'].get('50', '0')):g}° to"
                     f" {num(entity['v'].get('51', '0')):g}°" if kind == "ARC" else "")
            shapes.append(f"{kind} [{entity['layer']}] centre {at(point(entity, '10'))}"
                          f" radius {num(entity['v'].get('40', '0')):g}{sweep}")
        elif kind == "INSERT":
            shapes.append(f"INSERT [{entity['layer']}] block {entity['v'].get('2', '?')}"
                          f" at {at(point(entity, '10'))}"
                          + (f" rotated {num(entity['v']['50']):g}°"
                             if "50" in entity["v"] else ""))
    if not texts and not shapes:
        return []
    summary = [f"DXF drawing: {len(texts)} texts, {len(shapes)} listed shapes."
               " Layers (entities by type):"]
    for layer in sorted(counts):
        summary.append(f"- {layer}: " + ", ".join(
            f"{kind} {n}" for kind, n in sorted(counts[layer].items())))
    out = list(summary) + ["", "## Text on the sheet (layer and position after each)"]
    # reading order: by layer, then top to bottom, then left to right
    for layer, (x, y), words in sorted(texts, key=lambda t: (t[0], -t[1][1], t[1][0])):
        out.append(f"{words[0]}   [{layer} at {x:g}, {y:g}]")
        out.extend(words[1:])
    if shapes:
        out += ["", "## Geometry (drawing units)"] + shapes[:_DXF_MAX_SHAPES]
        if len(shapes) > _DXF_MAX_SHAPES:
            out.append(f"... {len(shapes) - _DXF_MAX_SHAPES} more shapes: read the file"
                       " with a script")
    return ["\n".join(out[i:i + 90]) for i in range(0, len(out), 90)]


def _xlsx(data: bytes) -> list[str]:
    import openpyxl  # pylint: disable=import-outside-toplevel
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages = []
    for sheet in book.worksheets:
        lines = [f"# sheet: {sheet.title}"]
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                lines.append(" | ".join(cells))
        pages.append("\n".join(lines))
    return pages


_XML_TEXT = re.compile(r"<(?:w|a):t(?:\s[^>]*)?>(.*?)</(?:w|a):t>", re.S)
_ENTITIES = {"&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'", "&amp;": "&"}


def _xml_text(fragment: str) -> str:
    text = "".join(_XML_TEXT.findall(fragment))
    for entity, char in _ENTITIES.items():
        text = text.replace(entity, char)
    return text


def _docx(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", "replace")
    pages, current = [], []
    for paragraph in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        if ('w:type="page"' in paragraph or "<w:lastRenderedPageBreak" in paragraph) \
                and current:
            pages.append("\n".join(current))
            current = []
        text = _xml_text(paragraph)
        if text.strip():
            current.append(text)
    if current:
        pages.append("\n".join(current))
    if len(pages) == 1:
        return _plain(pages[0])
    return pages


def _pptx(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(
            (n for n in archive.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
            key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        return [
            "\n".join(_xml_text(p) for p in re.findall(
                r"<a:p[ >].*?</a:p>", archive.read(n).decode("utf-8", "replace"), re.S))
            for n in names]


def _nearest_line(page_text: str, quote: str) -> str:
    """The page line sharing the most words with the quote, for a short hint."""
    words = set(re.findall(r"[a-z0-9.]+", normalize(quote)))
    best, best_score = "", 0
    for line in page_text.splitlines():
        score = len(words & set(re.findall(r"[a-z0-9.]+", normalize(line))))
        if score > best_score:
            best, best_score = line, score
    return " ".join(best.split())[:160] if best_score >= 2 else ""
