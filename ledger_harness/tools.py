"""The tools the model works with, and the rules they enforce.

The model never gets a whole document and never gets to finish unchecked:

- `read_page` and `search` return one page or a few lines, not files.
- `ledger_add` refuses a row whose quote is not on the page it cites.
- long outputs are saved to a file; the conversation keeps head and tail.
- `finish` runs the checker and refuses while a hard check fails.
- every result passes the budget, which reserves the next call before it happens.

The same host serves both sessions; the role decides which tools are offered.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import posixpath
import re
import shlex
from typing import Any, Awaitable, Callable

from . import clauses, images
from .budget import Budget
from .checker import Checker, Report, check_cite, numbers_in, verify_attest
from .config import Config
from .expr import FUNCTIONS, ExprError, _parse
from .gate import Gate
from .journal import Journal
from .ledger import Ledger, LedgerError
from .pages import PageIndex
from .taskio import TaskIO, TaskIOError, relative, resolve

Handler = Callable[[dict[str, Any]], Awaitable[str]]
_EXTRA_FUNCTIONS = {"lookup", "total", "highest", "lowest", "count"}
_DOC_EXTENSIONS = (".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".txt", ".md", ".csv",
                   ".tsv", ".json", ".yaml", ".yml")
MAX_PAGES_PER_CALL = 5
MAX_ROWS_PER_CALL = 60
# documents whose clauses code lists: prose with numbered headings, of readable length
_CLAUSE_EXTENSIONS = (".pdf", ".docx", ".md", ".txt", ".rst", ".htm", ".html", ".dxf")
MAX_INVENTORY_PAGES = 40
MAX_CLAUSES_PER_FILE = 220
MAX_CLAUSE_ROWS = 450
# a file name that says the document is no longer, or never was, part of this job
_NOT_IN_FORCE = re.compile(
    r"supersed|obsolete|(?<![a-z])void(?![a-z])|withdrawn|withheld|cancel+ed|archive|"
    r"other[ _-]?scope|not[ _-]?in[ _-]?force|rejected", re.I)
_ANY_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
MAX_ROW_NUMBERS = 8        # a register row that sweeps up numbers states nothing
MAX_ROW_PROSE = 280
_ONE_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w]*\.\d)")


class ToolError(Exception):
    """A tool call that fails with a message for the model."""


def _obj(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


_S, _I = {"type": "string"}, {"type": "integer"}

SPECS: dict[str, dict[str, Any]] = {
    "list_files": {
        "description": "List the task's files with sizes and page counts. Start here.",
        "inputSchema": _obj({}, [])},
    "read_page": {
        "description": (
            "Read the text of one page of a file (PDF page, spreadsheet sheet, slide,"
            " or a block of lines). Use `pages` like \"3-5\" for up to 5 pages."),
        "inputSchema": _obj({"file": _S, "page": _I, "pages": _S}, ["file"])},
    "view_image": {
        "description": (
            "Look at a drawing: a picture file (PNG, JPEG, TIFF ...) or one page of a"
            " PDF drawn as a picture. The whole sheet is too coarse for small print:"
            " after a first look, pass `region` [left, top, right, bottom] in sheet"
            " pixels (or as fractions 0-1) to read a part of it enlarged. `grid` true"
            " draws rulers in sheet pixels on the edges, so that a position can be"
            " measured and found again in another view. Also shows a picture you made"
            " yourself, such as a plot of your layout."),
        "inputSchema": _obj({"file": _S, "page": _I,
                             "region": {"type": "array", "items": {"type": "number"}},
                             "grid": {"type": "boolean"}}, ["file"])},
    "outline": {
        "description": (
            "Map a long document without reading it: for each page its heading, its"
            " length in words and how many lines look like requirements, limits or"
            " tables. Use it to decide which pages to open."),
        "inputSchema": _obj({"file": _S}, ["file"])},
    "search": {
        "description": (
            "Find lines containing some words across all files (case-insensitive)."
            " Returns file, page and the line, so you can open just that page."),
        "inputSchema": _obj({"query": _S, "glob": _S}, ["query"])},
    "bash": {
        "description": (
            "Run a bash command in the task's Linux container (no internet). Each call"
            " starts in the working directory. Long output is saved to a file and"
            " shortened here."),
        "inputSchema": _obj({"command": _S, "timeout_sec": _I}, ["command"])},
    "read_file": {
        "description": "Read lines of a text file (default: the first 200 lines).",
        "inputSchema": _obj({"path": _S, "start_line": _I, "max_lines": _I}, ["path"])},
    "write_file": {
        "description": "Create or overwrite a text file; parent folders are created.",
        "inputSchema": _obj({"path": _S, "content": _S}, ["path", "content"])},
    "ledger_add": {
        "description": (
            "Add rows to the evidence ledger (up to 60 per call). Each row has `kind`:"
            " value | table | formula | constraint | deliverable | note | document."
            " A row whose quote is"
            " not on the cited page is rejected with the reason; resend only that row."
            " Re-adding a row replaces it."),
        "inputSchema": _obj({"rows": {"type": "array", "items": {"type": "object"}}},
                            ["rows"])},
    "ledger_extract": {
        "description": (
            "Copy many values into the ledger without retyping them. Give a file, its"
            " pages and a regular expression with named groups that matches one line"
            " per item; code copies every matching line into rows and cites that line."
            " `values` maps a group to {name, unit}; `entity` is a template such as"
            " circuit:{id}. Or build a lookup table with `table`: {name, key, value,"
            " key_unit, unit} (one page). Use it for schedules, lists and tables."),
        "inputSchema": _obj({"file": _S, "pages": _S, "pattern": _S, "entity": _S,
                             "values": {"type": "object"}, "table": {"type": "object"},
                             "origin": _S}, ["file", "pattern"])},
    "ledger_export": {
        "description": (
            "Write ledger rows to a csv or xlsx file by code, so none is left out or"
            " retyped. Use it when the task asks for a register or list of the"
            " requirements applied. `columns` maps each header the task asks for to a"
            " ledger field: id, document, clause, page, source, text, quote, value,"
            " unit, value_with_unit, binds, hard, check. `value` is the bare number"
            " when the requirement states one; use it with `unit` when the register"
            " has a unit column, else `value_with_unit`. One row is written per"
            " source: the requirements, the governing values a document fixes, and"
            " the clauses in force that code listed and you did not skip. Document"
            " and clause are filled by code from where each quote is. By default"
            " (`numbers`: \"stated\") a row carries only numbers its cited document"
            " prints, and a clause row (K) names its clause and heading without"
            " numbers: for a task where a number the clause does not state counts"
            " against the row. `numbers`: \"all\" writes rows as recorded, with the"
            " values you computed, gives each K row the numbers its clause states,"
            " and shows a percentage also as its ratio: for a task where only a"
            " row's source can count against it. Rows citing a"
            " document that is not in force are left out. Rows come most binding"
            " first; `max_rows` cuts the list where the task reads only so many."
            " `kinds` narrows the rows (constraint, value, clause); `hard_only` keeps"
            " binding rows only; `sheet` names the sheet of an xlsx (other sheets"
            " are kept). `applied` maps row ids to the value that requirement took"
            " in your design, as text (\"R = 4, Cd = 4\", \"Ta = 0.243 s\", \"15.5 ft"
            " as built\"): it is written into the row's value cell after what the"
            " clause states. `first` lists row ids to put at the top, in that order:"
            " what your design turned on, for a register that is read only so far."
            " A row named in either is written even if it is otherwise left out (the"
            " as-built dimension of one item, a clause row you skipped). `cells`"
            " maps row ids to cells you word yourself where the task's register"
            " wants its own wording: {\"C012\": {\"text\": \"...\", \"binds\":"
            " \"...\"}} replaces that row's requirement text or what it applies to;"
            " document and clause always come from code."),
        "inputSchema": _obj({"path": _S, "columns": {"type": "object"}, "sheet": _S,
                             "kinds": {"type": "array", "items": _S},
                             "hard_only": {"type": "boolean"}, "max_rows": _I,
                             "numbers": _S, "applied": {"type": "object"},
                             "first": {"type": "array", "items": _S},
                             "cells": {"type": "object"}},
                            ["path", "columns"])},
    "ledger_clauses": {
        "description": (
            "Mark clause rows (K...) that do not apply to this project's scope, for"
            " example rules for a kind of equipment or work the project does not"
            " have, so that they stay out of the register: `skip` is a list of ids"
            " or ranges such as K045-K090. `apply` takes them back in. Clause rows"
            " you leave alone are filed as requirements in force."),
        "inputSchema": _obj({"skip": {"type": "array", "items": _S},
                             "apply": {"type": "array", "items": _S}, "why": _S}, [])},
    "ledger_view": {
        "description": (
            "Show the ledger, optionally filtered by kind (value, table, formula,"
            " constraint, deliverable, note, document, clause), entity prefix"
            " (circuit:C-1) or a part of a name (for clause rows: of the file name)."),
        "inputSchema": _obj({"kind": _S, "entity": _S, "name": _S}, [])},
    "ledger_remove": {
        "description": "Remove ledger rows by id.",
        "inputSchema": _obj({"ids": {"type": "array", "items": _S}}, ["ids"])},
    "attest": {
        "description": (
            "For constraints that have no code check: point to the words in a"
            " deliverable that satisfy each one. Every quote is verified against its"
            " file. Attest all of them in ONE call: `items` is a list of"
            " {constraint, file, quote}."),
        "inputSchema": _obj({"items": {"type": "array", "items": {"type": "object"}},
                             "constraint": _S, "file": _S, "quote": _S}, [])},
    "check_script": {
        "description": (
            "Register an executable check for one requirement: `command` runs in the"
            " task container, exits 0 when the requirement holds and 1 when it does"
            " not, printing each failing item on its own line. The checker runs it on"
            " every check and before finish is accepted."),
        "inputSchema": _obj({"constraint": _S, "command": _S}, ["constraint", "command"])},
    "check": {
        "description": (
            "Run the code checker on the ledger and the deliverables written so far."
            " Returns only failing lines. Costs no model call: use it after every"
            " change."),
        "inputSchema": _obj({}, [])},
    "finish": {
        "description": (
            "Finish the task. Runs the checker first and refuses while any hard check"
            " fails. `summary` becomes the final message the graders read: each"
            " deliverable, where it is, the key results."),
        "inputSchema": _obj({"summary": _S}, ["summary"])},
    "task_mcp_tools": {
        "description": (
            "List tools of one of the task's MCP servers (project applications)."
            " `query` filters by words in the name or description."),
        "inputSchema": _obj({"server": _S, "query": _S}, [])},
    "task_mcp_call": {
        "description": "Call a tool on one of the task's MCP servers.",
        "inputSchema": _obj({"server": _S, "tool": _S, "arguments": {"type": "object"}},
                            ["tool"])},
}

READER_TOOLS = ("list_files", "outline", "read_page", "view_image", "search", "bash",
                "read_file", "ledger_add",
                "ledger_extract",
                "ledger_view", "ledger_remove")
SOLVER_TOOLS = READER_TOOLS + ("write_file", "ledger_export", "ledger_clauses", "attest",
                               "check", "finish")
TESTER_TOOLS = READER_TOOLS + ("write_file", "check_script", "check")
# the baseline: an agent with files, a shell and its eyes, and nothing of the ledger
PLAIN_TOOLS = ("list_files", "read_page", "view_image", "search", "bash", "read_file",
               "write_file", "finish")
MCP_TOOLS = ("task_mcp_tools", "task_mcp_call")


class ToolHost:
    """Executes tool calls for the current role and records them."""

    def __init__(self, task: TaskIO, ledger: Ledger, index: PageIndex, gate: Gate,
                 budget: Budget, journal: Journal, config: Config,
                 mcp_factory: Callable[[str], Any] | None = None):
        self.task, self.ledger, self.index = task, ledger, index
        self.gate, self.budget, self.journal, self.config = gate, budget, journal, config
        self.checker = Checker(ledger, index, task)
        self.role = "reader"
        self.finished = False
        self.forced = False            # finished without passing (budget or stuck)
        self.final_summary = ""
        self.restart = False
        self.stop = False
        self.wrapping = False
        self.last_report: Report | None = None
        self.rollover = False          # this conversation should hand over now
        self.can_roll = True           # false in the last conversation a stage may have
        self.produced = False          # this conversation wrote or checked something
        self.paused = False            # waiting for the operator's answer on the budget
        self.asker: Any = None         # set by the run when EL_BUDGET_ASK is on
        self.calls = 0
        self._spill = 0
        self._readings: dict[tuple, list] = {}
        self._scans: dict[str, list[clauses.Clause]] = {}
        self._printed: dict[str, set[float]] = {}
        self._register_first: list[str] = []
        self._register_empty: list[str] = []   # rows the design put first, still without a value
        self._register_asked = False
        self.images: list[dict[str, str]] = []   # pictures that go with the last result
        self.touched: set[str] = set()           # files some tool call has looked into
        self._written: set[str] = set()          # files this run wrote
        self.swept = False                       # the unopened files were handed back once
        self._named_asked = False                # ... and the files the task names, once
        self._mcp_factory = mcp_factory
        self._mcp: dict[str, Any] = {}
        self._handlers: dict[str, Handler] = {
            "list_files": self._list_files, "outline": self._outline,
            "read_page": self._read_page, "view_image": self._view_image,
            "search": self._search, "bash": self._bash, "read_file": self._read_file,
            "write_file": self._write_file, "ledger_add": self._ledger_add,
            "ledger_extract": self._ledger_extract,
            "ledger_view": self._ledger_view, "ledger_remove": self._ledger_remove,
            "attest": self._attest, "check": self._check, "finish": self._finish,
            "check_script": self._check_script, "ledger_export": self._ledger_export,
            "ledger_clauses": self._ledger_clauses,
            "task_mcp_tools": self._mcp_tools, "task_mcp_call": self._mcp_call,
        }

    # --- which files were looked into ------------------------------------

    def _touch(self, name: str, args: dict[str, Any]) -> None:
        """Notes the files a tool call looks into, as far as its arguments say."""
        for key in ("file", "path"):
            if isinstance(args.get(key), str) and name != "write_file":
                self.touched.add(self.index.key(resolve(self.task.workdir, args[key])))
        if name == "bash" and isinstance(args.get("command"), str):
            command = args["command"]
            for info in self.index._files or []:  # pylint: disable=protected-access
                base = posixpath.basename(info.path)
                if len(base) > 4 and base in command:
                    self.touched.add(info.path)

    async def undelivered(self) -> list[str]:
        """Files the task statement names that exist nowhere in the working directory.

        A deliverable nobody recorded is a deliverable nobody writes, and the gate,
        which counts the ledger's deliverables, passes without it. The statement
        itself is the one list code can read: a file name in it that matches no
        file on disk is either a deliverable still to write or an example.
        """
        pages = self.index._pages.get("@task") or []   # pylint: disable=protected-access
        named = {}
        for match in _FILE_NAME.finditer(" ".join(pages)):
            name = posixpath.basename(match.group(0).strip("`'\"()[]<>,;:"))
            if "*" in name or "{" in name or len(name) < 5:
                continue
            named.setdefault(name.lower(), name)
        if not named:
            return []
        try:
            listed = await self.index.files(refresh=True)
        except TaskIOError:
            return []
        present = {posixpath.basename(info.path).lower() for info in listed}
        return sorted(name for low, name in named.items() if low not in present)

    async def untouched(self, limit: int = 40) -> list[str]:
        """Files of the record that no tool call has looked into.

        A requirement, or the fact that something is absent from the record, is
        missed in the file nobody opened. Output folders, the scratch folder and
        files the run wrote itself are not part of the record.
        """
        files = await self.index.files()
        scratch = relative(self.task.workdir, self.config.scratch)
        outputs = {posixpath.dirname(self.index.key(r.data["path"]))
                   for r in self.ledger.of("deliverable")}
        skip = ("output/", "outputs/", "out/", "submission/", ".git/", "__pycache__/")
        left = []
        for info in files:
            path = info.path
            if path in self.touched or path.startswith(scratch) or info.size == 0:
                continue
            if any(f"/{d}" in f"/{path}" for d in skip) or posixpath.dirname(path) in outputs:
                continue
            if posixpath.basename(path).startswith(".") or path in self._written:
                continue
            left.append(path)
        return left[:limit] if len(left) <= limit else []

    # --- catalogue -------------------------------------------------------

    def names(self, role: str | None = None) -> tuple[str, ...]:
        role = role or self.role
        if role == "triage":
            return ()                  # one question, answered from the task text
        names = {"reader": READER_TOOLS, "tester": TESTER_TOOLS, "plain": PLAIN_TOOLS,
                 "direct": PLAIN_TOOLS}.get(role, SOLVER_TOOLS)
        if self.task.mcp_servers and self._mcp_factory is not None:
            names = names + MCP_TOOLS
        return names

    def specs(self, role: str | None = None) -> list[dict[str, Any]]:
        return [{"name": name, **SPECS[name]} for name in self.names(role)]

    # --- dispatch --------------------------------------------------------

    async def call(self, name: str, args: Any) -> tuple[str, bool]:
        """Runs one tool call. Returns (text for the model, ok)."""
        args = args if isinstance(args, dict) else {}
        self.calls += 1
        self.images = []
        if name in ("check", "write_file", "ledger_export", "check_script", "finish"):
            self.produced = True
        self._touch(name, args)
        if name not in self.names():
            text, ok = f"error: no tool named {name} in this session", False
        elif self.stop:
            text, ok = "error: the run is stopping; do not call more tools", False
        elif self.paused:
            text, ok = ("[budget] Paused until the operator answers. Stop now; you will"
                        " be asked to continue."), False
            self.journal.tool(self.role, name, args, text, ok)
            return text, ok
        elif self.rollover:
            text, ok = "[context] Reply with your handover note now, without a tool call.", False
            self.journal.tool(self.role, name, args, text, ok)
            return text, ok
        else:
            try:
                text, ok = await self._handlers[name](args), True
            except (ToolError, TaskIOError, LedgerError) as exc:
                text, ok = f"error: {exc}", False
            except KeyError as exc:
                text, ok = f"error: missing argument {exc}", False
        self.journal.tool(self.role, name, args, text, ok)
        text = await self._budget_notice(text)
        return text, ok

    async def _budget_notice(self, text: str) -> str:
        """Reserves the next model call; tells the model when it no longer fits."""
        if self.finished or self.restart:
            return text
        verdict = self.budget.admit()
        for _ in range(3):
            if verdict != "pause":
                break
            decision = ("stop" if self.asker is None else
                        await self.asker.wait(self.role, self.config.pause_grace_sec))
            if decision == "waiting":
                # no answer yet: end the model loop; the run resumes this conversation
                self.paused = True
                return text + ("\n[budget] Paused until the operator answers. Stop now;"
                               " you will be asked to continue.")
            if decision == "stop":
                self.budget.grace()
            verdict = self.budget.admit()
        if verdict == "pause":
            verdict = "wrap_up"
        limit = self.config.read_context_limit
        solve_limit = self.config.solve_context_limit
        # A conversation that has produced nothing yet is still finding its feet:
        # closing it only makes the next one find them again. It gets twice the room.
        room = solve_limit if self.produced else 2 * solve_limit
        if (verdict == "ok" and self.role in ("solver", "tester") and solve_limit
                and self.can_roll and not self.wrapping
                and self.budget.last_context > room):
            # The session's own scripts, their output and its reasoning pile up the
            # same way. Its work is in files, so a fresh conversation can carry on.
            self.rollover = True
            return text + (
                "\n[context] This conversation has grown long, and every further call"
                " re-reads all of it. Stop here. Reply now, without calling a tool, with"
                " a handover note of at most 25 lines: what is done, which scripts and"
                " files hold the work (full paths), what remains to do, and anything"
                " you learned that is in neither the ledger nor those files. A fresh"
                " session continues from the ledger, the files and your note.")
        if (verdict == "ok" and self.role == "reader" and limit
                and self.budget.last_context > limit):
            # Everything said so far is re-read on every later call. The ledger
            # already holds what matters, so a fresh conversation can carry on.
            self.rollover = True
            return text + (
                "\n[context] This conversation has grown long, and every further call"
                " re-reads all of it. Stop here. Reply now, without calling a tool, with"
                " a handover note of at most 15 lines: which files and pages are fully"
                " covered, and what is still to be read or recorded. A fresh session"
                " continues from the ledger and your note.")
        if verdict == "ok":
            return text
        if verdict == "stop":
            if not self.stop:
                await self.journal.budget("stop", self.budget.state())
            self.stop = True
            return text + "\n[budget] The budget is used up. Stop now."
        if not self.wrapping:
            await self.journal.budget("wrap_up", self.budget.state())
        self.wrapping = True
        if self.role in ("reader", "tester"):
            return text + ("\n[budget] Little budget is left. Stop reading and reply"
                           " with your summary now.")
        return text + ("\n[budget] Little budget is left. Write what you have and call"
                       " finish now.")

    # --- helpers ---------------------------------------------------------

    async def _clip(self, text: str, limit: int) -> str:
        """Keeps head and tail of a long output and saves all of it to a file."""
        if len(text) <= limit:
            return text
        self._spill += 1
        path = f"{self.config.scratch}/out/{self._spill:04d}.txt"
        try:
            await self.task.write_file(path, text)
            where = f"all of it is in {path} (read_file with start_line)"
        except TaskIOError:
            where = "it could not be saved"
        head, tail = int(limit * 0.6), int(limit * 0.4)
        return (f"{text[:head]}\n[... {len(text) - head - tail} characters left out;"
                f" {where} ...]\n{text[-tail:]}")

    async def sync_ledger(self) -> None:
        """Mirrors the ledger into the task container for the solver's scripts."""
        try:
            await self.task.write_file(
                f"{self.config.scratch}/ledger.json",
                json.dumps(export(self.ledger), ensure_ascii=False, indent=1))
        except TaskIOError:
            pass

    # --- files -----------------------------------------------------------

    async def _list_files(self, args: dict[str, Any]) -> str:
        files = await self.index.files(refresh=True)
        scratch = relative(self.task.workdir, self.config.scratch)
        files = [f for f in files if not f.path.startswith(scratch)]
        lines, counted = [], 0
        for info in files[:400]:
            pages = ""
            if info.path.lower().endswith(_DOC_EXTENSIONS) and counted < 150 \
                    and info.size <= 20 << 20:
                counted += 1
                try:
                    n = len(await self.index.pages(info.path))
                    pages = f"[{n} p]" if n else f"[{self.index.note(info.path)}]"
                except TaskIOError:
                    pages = "[unreadable]"
            elif images.is_image(info.path):
                pages = "[picture: view_image]"
            lines.append(f"{info.path}  {pages}  {_size(info.size)}".replace("    ", "  "))
        more = f"\n... and {len(files) - 400} more (use bash to explore)" \
            if len(files) > 400 else ""
        return (f"{len(files)} files under {self.task.workdir} (pages in brackets)\n"
                + "\n".join(lines) + more)

    async def _read_page(self, args: dict[str, Any]) -> str:
        file = str(args["file"])
        if args.get("pages"):
            first, _, last = str(args["pages"]).partition("-")
            try:
                numbers = list(range(int(first), int(last or first) + 1))
            except ValueError:
                raise ToolError("pages must look like 3-5") from None
        else:
            numbers = [int(args.get("page") or 1)]
        if not numbers or len(numbers) > MAX_PAGES_PER_CALL:
            raise ToolError(f"read at most {MAX_PAGES_PER_CALL} pages per call")
        total = len(await self.index.pages(file))
        parts = []
        for number in numbers:
            text = await self.index.page(file, number)
            parts.append(f"=== {self.index.key(file)} p.{number} of {total} ===\n"
                         f"{text.strip()}")
        return await self._clip("\n\n".join(parts), self.config.page_chars)

    async def _view_image(self, args: dict[str, Any]) -> str:
        file = str(args["file"])
        page = args.get("page")
        page = int(page) if isinstance(page, (int, float)) and page else None
        data = await self.task.read_file(resolve(self.task.workdir, file))
        try:
            shown = images.view(data, file, page, args.get("region"), bool(args.get("grid")))
        except images.ImageError as exc:
            raise ToolError(str(exc)) from None
        self.images = [{"data": shown.data, "mimeType": shown.mime}]
        return shown.describe(self.index.key(file), page)

    async def _outline(self, args: dict[str, Any]) -> str:
        file = str(args["file"])
        rows = await self.index.outline(file)
        if not rows:
            raise ToolError(f"{file} has no readable text ({self.index.note(file)})")
        lines = [f"{self.index.key(file)}: {len(rows)} pages"
                 " (page: heading · words · requirement lines)"]
        lines += [f"p.{n}: {heading or '(no text)'} · {words} w · {hits} req"
                  for n, heading, words, hits in rows]
        return await self._clip("\n".join(lines), self.config.page_chars)

    async def _search(self, args: dict[str, Any]) -> str:
        query = str(args["query"]).strip()
        if len(query) < 2:
            raise ToolError("the query is too short")
        hits = await self.index.search(query, args.get("glob") or None)
        if not hits:
            return f"no line contains '{query}'"
        return "\n".join(f"{f} p.{p}: {line}" for f, p, line in hits)

    async def _bash(self, args: dict[str, Any]) -> str:
        timeout = max(1, min(int(args.get("timeout_sec") or 120), 600))
        result = await self.task.exec(str(args["command"]), timeout)
        tail = " (timed out)" if result.get("timed_out") else ""
        text = f"exit code {result.get('exit_code')}{tail}\n{result.get('output', '')}"
        return await self._clip(text.rstrip(), self.config.output_chars)

    async def _read_file(self, args: dict[str, Any]) -> str:
        data = await self.task.read_file(str(args["path"]))
        if b"\x00" in data[:4096]:
            raise ToolError("that is a binary file: use read_page or bash")
        lines = data.decode("utf-8", "replace").splitlines()
        start = max(1, int(args.get("start_line") or 1))
        count = max(1, min(int(args.get("max_lines") or 200), 400))
        chunk = lines[start - 1:start - 1 + count]
        header = f"lines {start}-{start + len(chunk) - 1} of {len(lines)}"
        return await self._clip(header + "\n" + "\n".join(chunk), self.config.page_chars)

    async def _write_file(self, args: dict[str, Any]) -> str:
        path, content = str(args["path"]), args["content"]
        if not isinstance(content, str):
            raise ToolError("content must be text")
        size = await self.task.write_file(path, content)
        self._written.add(self.index.key(resolve(self.task.workdir, path)))
        self.index._pages.pop(self.index.key(path), None)  # pylint: disable=protected-access
        return f"wrote {size} bytes to {resolve(self.task.workdir, path)}"

    # --- ledger ----------------------------------------------------------

    async def _ledger_add(self, args: dict[str, Any]) -> str:
        rows = args.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ToolError("rows must be a non-empty list")
        if len(rows) > MAX_ROWS_PER_CALL:
            raise ToolError(f"send at most {MAX_ROWS_PER_CALL} rows per call")
        return await self._add_many(rows)

    async def _add_many(self, rows: list[Any], lead: str = "") -> str:
        added, confirmed, rejected = [], [], []
        for number, raw in enumerate(rows, 1):
            try:
                outcome, row_id = await self._add_row(raw)
            except (LedgerError, ToolError, ExprError, TaskIOError) as exc:
                rejected.append(f"row {number} ({_describe(raw)}): {exc}")
                continue
            (confirmed if outcome == "confirmed" else added).append(row_id)
        await self.sync_ledger()
        await self.journal.ledger(self.ledger.stats(), added + confirmed, rejected)
        parts = [lead] if lead else []
        if added:
            parts.append(f"added {len(added)}: {_ranges(added)}")
        if confirmed:
            parts.append(f"confirmed {len(confirmed)} drawing readings:"
                         f" {_ranges(confirmed)}")
        if rejected:
            parts.append(f"rejected {len(rejected)}:\n- " + "\n- ".join(rejected[:12])
                         + (f"\n- ... and {len(rejected) - 12} more" if len(rejected) > 12
                            else ""))
        stats = self.ledger.stats()
        parts.append(f"ledger now: {stats['values']} values, {stats['tables']} tables,"
                     f" {stats['formulas']} formulas, {stats['constraints']} constraints"
                     f" ({stats['hard']} hard), {stats['deliverables']} deliverables")
        return "\n".join(parts)

    async def _ledger_extract(self, args: dict[str, Any]) -> str:
        """Copies the lines a pattern matches into ledger rows; code does the typing."""
        file = str(args["file"])
        try:
            pattern = re.compile(str(args["pattern"]))
        except re.error as exc:
            raise ToolError(f"pattern: {exc}") from None
        values = args.get("values") if isinstance(args.get("values"), dict) else {}
        table = args.get("table") if isinstance(args.get("table"), dict) else None
        if not values and not table:
            raise ToolError("give `values` (group -> {name, unit}) or `table`")
        total = len(await self.index.pages(file))
        first, _, last = str(args.get("pages") or f"1-{total}").partition("-")
        try:
            numbers = list(range(int(first), int(last or first) + 1))
        except ValueError:
            raise ToolError("pages must look like 2 or 3-5") from None
        if len(numbers) > 30 or (table and len(numbers) != 1):
            raise ToolError("at most 30 pages per call, and exactly one page for a table")
        origin, template = str(args.get("origin") or "table"), args.get("entity")
        rows: list[dict[str, Any]] = []
        table_rows: dict[str, Any] = {}
        table_cite, matched, missed, examples = None, 0, 0, []
        for number in numbers:
            for line in (await self.index.page(file, number)).splitlines():
                clean = " ".join(line.split())
                if not clean or len(clean) > 2000:
                    continue
                match = pattern.search(clean)
                if match is None:
                    if any(ch.isdigit() for ch in clean):
                        missed += 1
                        if len(examples) < 2:
                            examples.append(clean[:70])
                    continue
                matched += 1
                groups = {k: v for k, v in match.groupdict().items() if v is not None}
                cite = {"file": self.index.key(file), "page": number, "quote": clean[:400]}
                if table and table.get("key") in groups and table.get("value") in groups:
                    table_rows[groups[table["key"]].strip()] = _number(groups[table["value"]])
                    table_cite = table_cite or cite
                for group, spec in values.items():
                    if group not in groups:
                        continue
                    spec = spec if isinstance(spec, dict) else {}
                    row = {"kind": "value", "name": spec.get("name") or group,
                           "value": _number(groups[group]), "unit": spec.get("unit") or "",
                           "origin": origin, "cite": cite}
                    if template:
                        row["entity"] = re.sub(r"\{(\w+)\}",
                                               lambda m: groups.get(m.group(1), ""),
                                               str(template))
                    rows.append(row)
        if table and table_rows:
            rows.append({"kind": "table", "name": table.get("name"),
                         "key_unit": table.get("key_unit") or "",
                         "unit": table.get("unit") or "", "rows": table_rows,
                         "cite": table_cite})
        if not matched:
            raise ToolError(
                f"the pattern matched no line on {self.index.key(file)} p.{first}"
                + (f"-{last}" if last else "") + "; a line there looks like: "
                + (f"'{examples[0]}'" if examples else "(no lines with numbers)"))
        lead = f"matched {matched} line(s)"
        if missed:
            lead += (f"; {missed} other line(s) with numbers did not match, for example"
                     f" '{examples[0]}'")
        return await self._add_many(rows, lead)

    async def _add_row(self, raw: Any) -> tuple[str, str]:
        probe = Ledger().add(raw)  # validates the shape without storing
        for key in ("expr",):
            if probe.data.get(key):
                _check_expr(probe.data[key])
        if probe.kind == "deliverable":
            probe.data["path"] = resolve(self.task.workdir, probe.data["path"])
            sheet = probe.data.get("sheet")
            raw = {**raw, "path": probe.data["path"] + (f"#{sheet}" if sheet else "")}
        if probe.kind == "document":
            key = self.index.key(resolve(self.task.workdir, probe.data["file"]))
            if key not in {f.path for f in await self.index.files()}:
                raise ToolError(f"no file {probe.data['file']}: give the path as"
                                " list_files shows it")
            raw = {**raw, "file": key}
        problem = await check_cite(self.index, probe)
        if problem:
            raise ToolError(problem)
        if probe.kind == "constraint" or (probe.kind == "value"
                                          and not probe.data.get("entity")):
            raw = await self._place(raw, probe)
        elif probe.kind in ("table", "formula") and probe.cite \
                and not probe.cite.file.startswith("@"):
            at, label = await self._locate(probe.cite)
            raw = {**raw, "at": at, "at_label": label}
        outcome = "added"
        if probe.kind == "value" and probe.data["origin"] == "drawing":
            outcome = self._drawing_reading(probe.data)
        row = self.ledger.add(raw, self.role)
        row.cite_ok = True if row.cite else None
        if probe.data.get("seen"):
            row.data["seen"] = True    # read off a picture: no words for code to match
        if probe.kind == "value" and probe.data["origin"] == "drawing":
            row.data["second_look"] = outcome == "confirmed" or bool(
                self._settled(probe.data))
        return outcome, row.id

    # --- where a row is written in its document ---------------------------

    def _scan(self, key: str, pages: list[str]) -> list[clauses.Clause]:
        if key not in self._scans:
            found = clauses.scan(pages) if key.lower().endswith(_CLAUSE_EXTENSIONS) else []
            if key.lower().endswith(".dxf"):
                for clause in found:       # a numbered item on a drawing is a note
                    if clause.id.isdigit():
                        clause.id = f"Note {clause.id}"
            self._scans[key] = found
        return self._scans[key]

    async def _locate(self, cite) -> tuple[str, str]:
        """(clause id, label) of the place a quote is at; code reads it off the page."""
        try:
            pages = await self.index.pages(cite.file)
        except TaskIOError:
            return "", ""
        spot = clauses.locate(pages, cite.page, cite.quote)
        if spot is None:
            return "", ""
        clause = clauses.clause_at(self._scan(self.index.key(cite.file), pages), *spot)
        if clause is not None:
            return clause.id, clause.label
        page_text = pages[spot[0] - 1]
        label = clauses.row_label(page_text, spot[1])
        first = page_text.splitlines()[0] if page_text.strip() else ""
        if label and first.startswith("# sheet: "):
            label = f"{first[9:].strip()} / {label}"
        return "", label or clauses.heading_above(page_text, spot[1])

    async def _place(self, raw: dict[str, Any], probe) -> dict[str, Any]:
        """Fixes where a requirement is written: one source, by its own numbering."""
        d = probe.data
        for key in ("document", "clause"):
            if clauses.several(d.get(key) or ""):
                raise ToolError(
                    f"'{key}' names more than one source ({d[key]}). One document and"
                    " one clause per row: keep this row for the source its quote is"
                    " from, and add a separate row with its own quote for each other"
                    " source that states the requirement")
        at, label = "", ""
        if probe.cite and not probe.cite.file.startswith("@"):
            at, label = await self._locate(probe.cite)
        clause = d.get("clause") or ""
        if clauses.is_page_ref(clause):
            clause = clauses.strip_page_ref(clause)   # a page number is not a clause
        return {**raw, "clause": clause, "at": at, "at_label": label}

    def standing(self, file: str) -> str:
        """Whether a file is in force: what the ledger says, else what its name says."""
        key = self.index.key(file)
        for row in self.ledger.of("document"):
            if row.data["file"] == key:
                return row.data["status"]
        return "superseded" if _NOT_IN_FORCE.search(key) else "in_force"

    async def inventory(self) -> int:
        """Lists every binding clause of the documents in force.

        A requirement nobody wrote down is one nobody applied. The reading session
        chooses what to record; this makes sure the clauses it did not choose, and
        whatever else the clauses it did choose also say, are still in front of
        the solving session, and in the register, by code.
        """
        outputs = {self.index.key(r.data["path"]) for r in self.ledger.of("deliverable")}
        # Which documents govern is a reading judgement, and a folder holds papers
        # that do not (another scope, a draft, a study never adopted). So only the
        # documents the reading session applied more than once are listed in full.
        applied: dict[str, int] = {}
        for row in self.ledger.of("constraint"):
            if row.cite and not row.cite.file.startswith("@"):
                key = self.index.key(row.cite.file)
                applied[key] = applied.get(key, 0) + 1
        for row in self.ledger.of("document"):       # or that it recorded as governing
            if row.data["status"] == "in_force":
                applied[row.data["file"]] = 2
                try:
                    await self.index.pages(row.data["file"])
                except TaskIOError:
                    pass
        added = 0
        for key, pages in sorted(self.index._pages.items()):  # pylint: disable=protected-access
            if (key.startswith("@") or key in outputs or not pages
                    or len(pages) > MAX_INVENTORY_PAGES or applied.get(key, 0) < 2
                    or self.standing(key) != "in_force"):
                continue
            listed = 0
            for clause in self._scan(key, pages):
                if not clause.binding:
                    continue
                if listed >= MAX_CLAUSES_PER_FILE or added >= MAX_CLAUSE_ROWS:
                    break
                # a row may only carry numbers its clause states as its limit: when
                # the clause states several, the row names the clause and no number
                stated = clauses.quantities(clause.text, limit=12)
                value, unit = clauses.value_text(stated) if len(stated) == 1 else ("", "")
                row = self.ledger.add({
                    "kind": "clause", "file": key, "clause": clause.id,
                    "label": clause.label, "text": clauses.words(clause), "value": value,
                    "about": clauses.excerpt(clause),
                    "stated": [list(q) for q in stated],
                    "unit": unit,
                    "hard": bool(re.search(r"\b(shall|must|required)\b", clause.text, re.I)),
                    "cite": {"file": key, "page": clause.page,
                             "quote": clause.text[:160]}}, "code")
                row.cite_ok = True
                listed += 1
                added += 1
        if added:
            await self.sync_ledger()
            await self.journal.ledger(self.ledger.stats(), [], [])
        return added

    def uncovered(self, limit: int = 140, limits_only: bool = False) -> str:
        """The listed clauses that the ledger has not taken everything from.

        A clause is open when no requirement, value or table row was read from
        it, and also when it states a number that no row read from it carries:
        the second limit in a clause whose first limit was recorded is the one
        that goes missing. When there are more than `limit`, clauses that state a
        limit in binding words come first. `limits_only` keeps nothing else.
        """
        carried: dict[tuple[str, str], set[float]] = {}
        for row in self.ledger.rows:
            if row.kind not in ("constraint", "value") or not row.cite:
                continue
            at = row.data.get("at")
            if not at:
                continue
            numbers = carried.setdefault((self.index.key(row.cite.file), at), set())
            if row.kind == "value":
                if not isinstance(row.data["value"], str):
                    numbers.add(round(float(row.data["value"]), 9))
            else:
                numbers.update(round(float(n.replace(",", "")), 9) for n in
                               _ANY_NUMBER.findall(row.data.get("value") or ""))
        tables = {(self.index.key(r.cite.file), r.cite.page)
                  for r in self.ledger.of("table") if r.cite}
        open_rows = []
        for order, row in enumerate(self.ledger.of("clause")):
            d = row.data
            if d["skip"] or (d["clause"].startswith("Table ")
                             and (d["file"], row.cite.page) in tables):
                continue
            stated = d.get("stated") or []
            have = carried.get((d["file"], d["clause"]))
            missing = [(n, u) for n, u in stated
                       if have is None or not ({round(n, 9), round(n / 100, 9)} & have)]
            if have is not None and not missing:
                continue           # every number it states is in some row
            if have is not None and not d["hard"]:
                continue           # a row was read from it and it binds nothing more
            if limits_only and not (missing and d["hard"]):
                continue
            weight = 0 if missing and d["hard"] else 1 if d["hard"] else 2
            note = ""
            if have is not None:
                note = (" [a row covers this clause, but none carries "
                        + ", ".join(f"{n:g} {u}".strip() for n, u in missing[:5]) + "]")
            open_rows.append((weight, order, row, note))
        shown = sorted(sorted(open_rows, key=lambda item: item[:2])[:limit],
                       key=lambda item: item[1])
        lines: list[str] = []
        last = None
        for _, _, row, note in shown:
            d = row.data
            if d["file"] != last:
                last = d["file"]
                lines.append(f"{last}:")
            lines.append(f"- p.{row.cite.page} {d['clause']}{note}: {d['text'][:320]}")
        if len(open_rows) > len(shown):
            lines.append(f"- ... and {len(open_rows) - len(shown)} more:"
                         " ledger_view kind=clause")
        return "\n".join(lines)

    async def _ledger_clauses(self, args: dict[str, Any]) -> str:
        rows = {r.id: r for r in self.ledger.of("clause")}
        changed = {"skip": 0, "apply": 0}
        for verb in ("skip", "apply"):
            for item in args.get(verb) or []:
                first, _, last = str(item).upper().replace(" ", "").partition("-")
                try:
                    low, high = int(first.lstrip("K")), int((last or first).lstrip("K"))
                except ValueError:
                    raise ToolError(f"'{item}' is not a clause id or range such as"
                                    " K012 or K045-K090") from None
                for number in range(low, high + 1):
                    row = rows.get(f"K{number:03d}")
                    if row is not None:
                        row.data["skip"] = verb == "skip"
                        changed[verb] += 1
        await self.sync_ledger()
        left = sum(1 for r in rows.values() if not r.data["skip"])
        return (f"skipped {changed['skip']}, took back {changed['apply']}; {left} of"
                f" {len(rows)} clause rows will be filed in the register")

    def _drawing_reading(self, data: dict[str, Any]) -> str:
        """A value read from a drawing counts once two readings agree."""
        key = (data["entity"], data["name"])
        readings = self._readings.setdefault(key, [])
        reading = (data["value"], data["unit"])
        readings.append(reading)
        if readings.count(reading) >= 2:
            return "confirmed"
        if len(readings) >= 2:
            earlier = ", ".join(f"{v} {u}".strip() for v, u in readings[:-1])
            raise ToolError(
                f"this reading ({reading[0]} {reading[1]}) disagrees with the earlier"
                f" one ({earlier}); open the drawing again and resend the value you"
                " can see")
        return "added"

    def _settled(self, data: dict[str, Any]) -> bool:
        readings = self._readings.get((data["entity"], data["name"]), [])
        return any(readings.count(r) >= 2 for r in readings)

    async def _ledger_view(self, args: dict[str, Any]) -> str:
        kind = args.get("kind") or None
        kinds = (kind,) if kind else ("note", "document", "value", "table", "formula",
                                      "constraint", "deliverable")
        text = self.ledger.render(kinds, args.get("entity") or None,
                                  args.get("name") or None)
        return await self._clip(text, self.config.page_chars)

    async def _ledger_remove(self, args: dict[str, Any]) -> str:
        ids = [str(i) for i in args.get("ids") or []]
        gone = [i for i in ids if self.ledger.remove(i)]
        await self.sync_ledger()
        await self.journal.ledger(self.ledger.stats(), [], [])
        return f"removed {len(gone)}: {', '.join(gone) or 'none'}"

    async def _ledger_export(self, args: dict[str, Any]) -> str:
        """Writes the register of requirements; code does the copying.

        One row per source. Document and clause come from where each row's quote
        is, so the register cites clauses the way the documents number them.
        """
        columns = args.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise ToolError("columns must map each header to a ledger field")
        path = str(args["path"])
        kinds = args.get("kinds") if isinstance(args.get("kinds"), list) else [
            "constraint", "value", "table", "formula", "clause"]
        hard_only = bool(args.get("hard_only"))
        # the rows a reader of the register needs first come first, because some
        # registers are only read up to a stated number of rows
        rows = [r for r in self.ledger.of("constraint")
                if r.data["hard"]] if "constraint" in kinds else []
        if "value" in kinds:
            # a value a document fixes for the whole project is a requirement too
            rows += [r for r in self.ledger.of("value") if not r.data.get("entity")
                     and r.cite and r.data.get("origin") != "assumption"]
        # a lookup table or a prescribed formula the design used is a requirement
        # source as well: the catalogue it chose from, the method it followed
        for kind in ("table", "formula"):
            if kind in kinds:
                rows += [r for r in self.ledger.of(kind) if r.cite]
        if "constraint" in kinds and not hard_only:
            rows += [r for r in self.ledger.of("constraint") if not r.data["hard"]]
        # What the design says about a row is kept on the row: a register is
        # exported more than once (after a fix, in a later conversation), and a
        # value given once must not be lost because a later call left it out.
        if isinstance(args.get("applied"), dict):
            for key, value in args["applied"].items():
                row = self.ledger.get(str(key))
                if row is not None:
                    row.data["applied"] = " ".join(str(value).split())
        if isinstance(args.get("cells"), dict):
            for key, value in args["cells"].items():
                row = self.ledger.get(str(key))
                if row is not None and isinstance(value, dict):
                    row.data["worded"] = {**(row.data.get("worded") or {}), **{
                        k: " ".join(str(v).split()) for k, v in value.items()
                        if k in ("text", "binds")}}
        if isinstance(args.get("first"), list):
            self._register_first = [str(i) for i in args["first"]]
        applied = {r.id: r.data["applied"] for r in self.ledger.rows if r.data.get("applied")}
        cells = {r.id: r.data["worded"] for r in self.ledger.rows if r.data.get("worded")}
        first = list(self._register_first)
        named = set(applied) | set(first) | set(cells)
        if "clause" in kinds:
            listed = [r for r in self.ledger.of("clause")
                      if not r.data["skip"] or r.id in named]
            rows += [r for r in listed if r.data["hard"]]
            rows += [r for r in listed if not r.data["hard"] and not hard_only]
        # a row the design names is written whatever its kind: the as-built size of
        # one item is a value of an entity, and the register is where it is shown
        extra = [r for r in self.ledger.rows if r.id in named and r not in rows
                 and r.kind in ("constraint", "value", "table", "formula", "clause")
                 and r.cite]
        for row in extra:      # rows of a list are not placed when added: place these now
            if row.kind != "clause" and not (row.data.get("at") or row.data.get("at_label")) \
                    and not row.cite.file.startswith("@"):
                row.data["at"], row.data["at_label"] = await self._locate(row.cite)
        rows += extra
        dropped = [r for r in rows if r.cite and not r.cite.file.startswith("@")
                   and self.standing(r.cite.file) in ("superseded", "other_scope")]
        rows = [r for r in rows if r not in dropped]
        numbered = str(args.get("numbers") or "stated").lower() == "all"
        # A row that names no place in its document cites nothing a reader could
        # look up: it is left out, and the caller is told which rows those are.
        unplaced = [r for r in rows if r.kind != "clause" and not (
            r.data.get("at") or r.data.get("clause") or r.data.get("at_label"))]
        rows = [r for r in rows if r not in unplaced]
        # what the design turned on comes first, then the rows it gave a value to
        order = {row_id: n for n, row_id in enumerate(first)}
        rows = (sorted((r for r in rows if r.id in order), key=lambda r: order[r.id])
                + [r for r in rows if r.id not in order and r.id in applied]
                + [r for r in rows if r.id not in order and r.id not in applied])
        cut = 0
        if isinstance(args.get("max_rows"), int) and 0 < args["max_rows"] < len(rows):
            cut, rows = len(rows) - args["max_rows"], rows[:args["max_rows"]]
        written = {r.id for r in rows}
        lost = sorted(i for i in named if i not in written)

        def field(row, name: str) -> Any:
            made = self._register_cells(row, numbered, applied.get(row.id, ""))
            if name not in made:
                raise ToolError(f"no ledger field '{name}'; there is: {', '.join(made)}")
            worded = cells.get(row.id) or {}
            if name in ("text", "binds") and str(worded.get(name) or "").strip():
                return " ".join(str(worded[name]).split())
            return made[name]

        table = [list(columns)] + [[field(r, str(f)) for f in columns.values()] for r in rows]
        if path.lower().endswith((".xlsx", ".xlsm")):
            import openpyxl  # pylint: disable=import-outside-toplevel
            sheet = str(args.get("sheet") or "Register")
            try:
                book = openpyxl.load_workbook(io.BytesIO(await self.task.read_file(path)))
            except Exception:  # pylint: disable=broad-exception-caught
                book = openpyxl.Workbook()
                book.remove(book.active)
            if sheet in book.sheetnames:
                book.remove(book[sheet])
            ws = book.create_sheet(sheet)
            for line in table:
                ws.append(line)
            out = io.BytesIO()
            book.save(out)
            data: bytes | str = out.getvalue()
        else:
            out = io.StringIO()
            csv.writer(out).writerows(table)
            data = out.getvalue()
        size = await self.task.write_file(path, data)
        self.index._pages.pop(self.index.key(path), None)  # pylint: disable=protected-access
        blank: list[str] = []
        by_kind = {k: sum(1 for r in rows if r.kind == k)
                   for k in ("constraint", "value", "table", "formula", "clause")}
        # a binding row that names its clause and no value is not credited where
        # the requirement is a number: say which rows those are
        empty = [r.id for r in rows if (r.kind == "clause" or r.data.get("hard", True))
                 and r.kind in ("constraint", "clause", "table", "formula")
                 and not str(self._register_cells(
                     r, numbered, applied.get(r.id, ""))["value_with_unit"]).strip()]
        note = (f"; {len(blank)} have no clause ({_ranges(blank)}): add the clause as the"
                " document numbers it and export again" if blank else "")
        if dropped:
            note += (f"; left out {len(dropped)} row(s) citing a document that is not in"
                     f" force ({_ranges([r.id for r in dropped])})")
        if cut:
            note += f"; {cut} rows beyond max_rows were left out (least binding last)"
        # what the gate asks about once, at finish: the rows the design itself put
        # first (or every binding requirement, when it named none) that say no value
        turned_on = set(first) or {r.id for r in rows if r.kind == "constraint"
                                   and r.data.get("hard")}
        self._register_empty = [i for i in empty if i in turned_on]
        if applied or cells:
            note += (f"; {len([i for i in applied if i in written])} rows carry a value you"
                     " gave (kept from earlier calls until you give another)")
        if empty:
            shown = empty[:60]
            note += (f"; {len(empty)} binding rows have no value ({_ranges(shown)}"
                     f"{' ...' if len(empty) > len(shown) else ''}): for each one your"
                     " design turned on, give in `applied` the value it took")
        if lost:
            note += (f"; not written though you named them: {_ranges(lost)} (no such"
                     " row, a document not in force, no place in its document, or"
                     " beyond max_rows)")
        if unplaced:
            note += (f"; left out {len(unplaced)} row(s) that sit under no numbered clause"
                     f" ({_ranges([r.id for r in unplaced])}): they cite the task"
                     " statement, a picture or a file without headings. Give `clause` on"
                     " the ones that belong in the register (the note, table or item"
                     " number as printed)")
        return (f"wrote {len(rows)} rows to {resolve(self.task.workdir, path)} ({size}"
                f" bytes): {by_kind['constraint']} requirements, {by_kind['value']}"
                f" governing values, {by_kind['table'] + by_kind['formula']} tables and"
                f" formulas, {by_kind['clause']} other clauses in force{note}")

    def _stated(self, file: str) -> set[float]:
        """Every number the cited document prints."""
        key = self.index.key(file)
        if key not in self._printed:
            found: set[float] = set()
            for page in self.index._pages.get(key) or []:  # pylint: disable=protected-access
                found.update(round(n, 9) for n in numbers_in(page))
                found.update(round(float(m.replace(",", "")), 9)
                             for m in _ANY_NUMBER.findall(page))
            self._printed[key] = found
        return self._printed[key]

    def _register_cells(self, row, numbered: bool = False,
                        applied: str = "") -> dict[str, Any]:
        """One ledger row as the cells of a register line.

        Unless `numbered`, a row carries only numbers its cited document prints:
        a register row says what a clause requires, and a number the clause does
        not state (a derived figure, a cross-reference) makes the row say
        something the clause does not.
        """
        d, cite = row.data, row.cite
        base = (posixpath.basename(cite.file)
                if cite and not cite.file.startswith("@") else "")
        if row.kind == "clause":
            # A clause listed by code points at the clause: its number and heading,
            # no copied sentences and, unless asked for, no numbers. What a row
            # claims about a clause is for whoever read it to say.
            heading = d["label"][len(d["clause"]):].strip()
            plain = bool(heading) and not re.search(r"\d", heading)
            clause = d["label"] if plain else d["clause"]
            text = d.get("about") or (heading if plain else f"Clause {d['clause']}")
            hard, binds, check, named = d["hard"], "", "", ""
            value, unit = "", ""
            if numbered and len(d.get("stated") or []) == 1:
                value, unit = d["value"], d["unit"]
            elif numbered and d.get("stated"):
                value = "; ".join(clauses.with_ratio(f"{n:g}", u) for n, u in d["stated"][:6])
        else:
            named = d.get("document") or ""
            clause = self._clause_cell(d, self.index.key(cite.file) if base else "",
                                       cite.page if cite else 0)
            if row.kind in ("table", "formula"):
                words = d["name"].replace("_", " ").replace(".", " ")
                text = f"{words}: {d['note']}" if d.get("note") else words
                hard, binds, check = True, d.get("scope") or "", d.get("expr") or ""
                # a formula's constants are what its clause states
                stated = clauses.quantities(cite.quote) if row.kind == "formula" else []
                value, unit = (clauses.value_text(stated)
                               if numbered or len(stated) == 1 else ("", ""))
            elif row.kind == "value":
                words = d["name"].replace("_", " ").replace(".", " ")
                text = f"{words}: {d['note']}" if d.get("note") else words
                hard, binds, check = True, "", ""
                value, unit = ((d["value"], "") if isinstance(d["value"], str)
                               else (f"{d['value']:g}", d["unit"]))
                if not numbered and not isinstance(d["value"], str) and cite:
                    value = _as_printed(float(d["value"]), cite.quote)
            else:
                text, hard = d["text"], d["hard"]
                binds, check = d.get("binds") or d.get("scope") or "", d.get("expr") or ""
                value, unit = _value_cells(d.get("value") or "", plain=numbered)
                if cite and (not value or (base and not numbered and not _all_stated(
                        f"{value} {unit}", self._stated(cite.file)))):
                    # no limit was given, or not one the document prints: the quoted
                    # words state it, when they state exactly one
                    stated = clauses.quantities(cite.quote)
                    value, unit = (clauses.value_text(stated)
                                   if numbered or len(stated) == 1 else ("", ""))
            if base and not numbered:
                room = MAX_ROW_NUMBERS - len(_ANY_NUMBER.findall(f"{value} {unit}"))
                text = _stated_only(text, self._stated(cite.file), max(room, 0))
        if base and named and _same_document(named, base):
            document = named if _plain(base) in _plain(named) else f"{named} [{base}]"
        else:
            # a row names one document, the one its quote is from
            document = base or named or ("task statement" if cite else "")
        if numbered and row.kind == "constraint" and d.get("value"):
            with_unit = clauses.ratios(d["value"])
        elif numbered:
            with_unit = clauses.with_ratio(str(value), unit) if value != "" else ""
        else:
            with_unit = f"{value} {unit}".strip()
        if applied and base and not numbered:
            # under the strict reading a row carries only numbers its document
            # prints: the table entry the design selected stays, what the design
            # computed goes
            printed = self._stated(cite.file)
            parts = [part.strip() for part in re.split(r"\s*[;,]\s+", applied) if part.strip()]
            kept, room = [], MAX_ROW_NUMBERS - len(_ANY_NUMBER.findall(str(with_unit)))
            for part in parts:
                count = len(_ANY_NUMBER.findall(part))
                if _all_stated(part, printed) and count <= room:
                    kept.append(part)
                    room -= count
            applied = "; ".join(kept)
        if applied:
            # the value the requirement took in this design, after what the clause states
            stated = str(with_unit).strip()
            both = (applied if not stated or _plain(stated) in _plain(applied)
                    else f"{stated}; {applied}")
            value, unit, with_unit = both, "", both
        return {"id": row.id, "text": text, "document": document, "clause": clause,
                "value": value, "unit": unit, "value_with_unit": with_unit,
                "binds": binds, "hard": "hard" if hard else "soft", "check": check,
                "page": cite.page if cite else "", "quote": cite.quote if cite else "",
                "source": cite.short() if cite else ""}

    def _clause_cell(self, d: dict[str, Any], key: str, page: int = 0) -> str:
        """The clause as the document numbers it, with its heading after it.

        Code knows which heading the quote sits under. What the model wrote is
        kept when code can bear it out: it names a clause the scan found, or
        narrows the one code found, or the document prints that number at or
        above the quoted words. Otherwise the cell holds what code found: one
        clause that exists in the cited document, and nothing else.
        """
        wrote, at, label = d.get("clause") or "", d.get("at") or "", d.get("at_label") or ""
        known = {c.id: c.label for c in self._scans.get(key, [])}
        if wrote in known:
            at, label = wrote, known[wrote]
        elif wrote and at and _plain(wrote).startswith(_plain(at)) and len(wrote) <= len(at) + 12:
            return wrote
        elif wrote and key and self._printed_clause(wrote, key, page):
            return wrote
        if not at:
            return label or wrote
        # a heading that carries numbers of its own would read as more clauses
        return label if not re.search(r"\d", label[len(at):]) else at

    def _printed_clause(self, wrote: str, key: str, page: int) -> bool:
        """Whether the cited document prints the clause a row names, on the page
        the row quotes or as a heading on the few pages before it."""
        pages = self.index._pages.get(key) or []   # pylint: disable=protected-access
        if not pages or len(wrote) > 80:
            return False
        numbers = _CLAUSE_NUMBER.findall(wrote)
        named = _NAMED_CLAUSE.search(wrote)
        if numbers:
            # the last number is the clause; one before it is often the document's own
            token = re.escape(numbers[-1]).replace(r"\-", "[-–]")
            lead = r"(?:[A-Za-z§]+\.?\s+)?"
        elif named:
            token = (re.escape(named.group(1)[:3]) + r"[a-z]*\.?\s*\(?"
                     + re.escape(named.group(2)))
            lead = ""
        else:
            return False
        body = r"(?<![\w.\-–])" + token + r"(?![\w\-–]|\.\d)"
        last = min(max(page, 1), len(pages))
        for number_ in range(last, max(last - 6, 0), -1):
            pattern = body if number_ == last else r"(?m)^[\s#>*(]*" + lead + body
            if re.search(pattern, pages[number_ - 1], re.I):
                return True
        return False

    async def _check_script(self, args: dict[str, Any]) -> str:
        row = self.ledger.get(str(args["constraint"]))
        if row is None or row.kind != "constraint":
            raise ToolError("no constraint with that id")
        command = str(args["command"]).strip()
        if not command:
            raise ToolError("command is empty")
        row.data["script"] = {"command": command, "by": self.role}
        await self.sync_ledger()
        return f"{row.id} will be checked by: {command[:160]}"

    async def _attest(self, args: dict[str, Any]) -> str:
        items = args.get("items") if isinstance(args.get("items"), list) else [args]
        done, problems = [], []
        for item in items:
            if not isinstance(item, dict):
                continue
            row = self.ledger.get(str(item.get("constraint")))
            if row is None or row.kind != "constraint":
                problems.append(f"{item.get('constraint')}: no constraint with that id")
                continue
            row.data["attest"] = {
                "file": resolve(self.task.workdir, str(item.get("file") or "")),
                "quote": " ".join(str(item.get("quote") or "").split())}
            problem = await verify_attest(self.index, row)
            if problem:
                problems.append(f"{row.id}: {problem}")
            else:
                done.append(row.id)
        if not done and problems:
            raise ToolError("; ".join(problems[:12]))
        text = f"attested {len(done)}: {_ranges(done)}"
        if problems:
            text += f"\nnot attested {len(problems)}:\n- " + "\n- ".join(problems[:12])
        return text

    # --- checking and finishing ------------------------------------------

    async def run_checker(self, trigger: str) -> Report:
        for row in self.ledger.of("deliverable"):
            self.index._pages.pop(  # pylint: disable=protected-access
                self.index.key(row.data["path"]), None)
        report = await self.checker.run()
        self.last_report = report
        await self.journal.check(trigger, report.to_json())
        return report

    async def _judge(self, report: Report, claimed_done: bool) -> str:
        decision = self.gate.judge(report, claimed_done)
        if decision.kind in ("restart", "stop"):
            await self.journal.gate(decision.kind, decision.message, decision.stuck)
        if decision.kind == "restart":
            self.restart = True
            return "\nRESTART: " + decision.message + ". Stop now."
        if decision.kind == "stop":
            # keep the work and the summary: the next finish is accepted as it is
            self.wrapping = True
            return ("\nSTOP: " + decision.message + ". Do not try again. Call finish now"
                    " with your summary; it is accepted with the open failures listed.")
        warn = [f.key for f in report.blocking
                if self.gate.repeats(f.key) == self.gate.same_check_limit - 1]
        if warn:
            return (f"\n({len(warn)} of these failed {self.gate.same_check_limit - 1}"
                    " times already: change the approach, not just the number)")
        return ""

    async def _check(self, args: dict[str, Any]) -> str:
        if not self.config.use_checker:
            return "the checker is switched off in this run"
        before = len(self.last_report.blocking) if self.last_report else None
        report = await self.run_checker("check")
        progress = (f"\n(blocking lines: {before} at the last check, {len(report.blocking)}"
                    " now)" if before is not None and report.blocking else "")
        return report.render() + progress + await self._judge(report, claimed_done=False)

    async def _finish(self, args: dict[str, Any]) -> str:
        summary = str(args.get("summary") or "").strip()
        if len(summary) < 20:
            raise ToolError("summary: describe each deliverable, where it is, and the"
                            " key results")
        if self.config.direct and not self.swept and not self.wrapping:
            # Code cannot judge a memo, but it knows which files nobody opened.
            self.swept = True
            left = await self.untouched()
            if left:
                await self.journal.gate("retry", f"{len(left)} files never opened", [])
                return ("NOT YET. These files of the record were never opened:\n- "
                        + "\n- ".join(left) + "\nWhat a record lacks, and what it"
                        " corrects, is found in the files nobody opens. Open the ones"
                        " that could bear on this task (several per call), revise your"
                        " deliverables where they change anything, then call finish"
                        " again with your summary.")
        if not self.config.plain and not self._named_asked and not self.wrapping:
            self._named_asked = True
            missing = await self.undelivered()
            if missing:
                await self.journal.gate("retry", f"{len(missing)} files the task names"
                                        " are not there", [])
                return ("NOT YET. The task statement names these files, and none of them"
                        " exists in the working directory:\n- " + "\n- ".join(missing[:30])
                        + "\nRead the statement again. Write every one of them that the"
                        " task asks you to deliver, exactly where it says; leave out only"
                        " names it gives as examples or as inputs you were not given."
                        " Then call finish again with your summary.")
        if not self.config.use_checker or self.config.plain or self.config.direct:
            self.finished, self.final_summary = True, summary
            await self.journal.gate("pass", "checker switched off", [])
            return "ACCEPTED. Reply with the single word done."
        if (self._register_empty and not self._register_asked and not self.wrapping
                and len(self._register_empty) >= 3):
            # A register row that names its clause and no value is not credited where
            # the requirement is a number. Code cannot know the design's values; it
            # does know which of the rows the design turned on still say none.
            self._register_asked = True
            await self.journal.gate("retry", f"{len(self._register_empty)} register rows"
                                    " without a value", [])
            return ("NOT YET. The register you exported names these requirements and gives"
                    f" no value for them: {_ranges(self._register_empty[:60])}. For each one"
                    " that is a number in your design (the table entry for what you"
                    " selected, the capacity, the limit, the load, the dimension), pass"
                    " that value in `applied` and export the register again with the same"
                    " arguments; leave out the ones that have no number. Then call finish"
                    " again with your summary.")
        report = await self.run_checker("finish")
        if report.passed:
            self.gate.judge(report)
            self.finished, self.final_summary = True, summary
            await self.journal.gate("pass", report.summary(), [])
            return f"ACCEPTED · {report.summary()}. Reply with the single word done."
        if self.wrapping:
            self.finished, self.forced, self.final_summary = True, True, summary
            await self.journal.gate("forced", "budget: finished with open failures",
                                    [f.key for f in report.blocking])
            return ("ACCEPTED WITH OPEN FAILURES (no budget left to fix them)."
                    " Reply with the single word done.")
        note = await self._judge(report, claimed_done=True)
        if self.wrapping:
            self.finished, self.forced, self.final_summary = True, True, summary
            return ("ACCEPTED WITH OPEN FAILURES (the same check kept failing)."
                    " Reply with the single word done.")
        return ("NOT FINISHED. Fix only these lines, then call finish again.\n"
                + report.render() + note)

    # --- the task's own MCP servers ----------------------------------------

    async def _client(self, server: str | None):
        servers = self.task.mcp_servers
        if not servers or self._mcp_factory is None:
            raise ToolError("this task has no MCP servers")
        name = server or servers[0].get("name")
        if name not in self._mcp:
            match = next((s for s in servers if s.get("name") == name), None)
            if match is None:
                known = ", ".join(str(s.get("name")) for s in servers)
                raise ToolError(f"no MCP server '{name}'; there is: {known}")
            client = self._mcp_factory(match["url"])
            await client.initialize()
            self._mcp[name] = client
        return self._mcp[name]

    async def _mcp_tools(self, args: dict[str, Any]) -> str:
        client = await self._client(args.get("server") or None)
        tools = await client.list_tools()
        words = str(args.get("query") or "").casefold().split()
        if words:
            tools = [t for t in tools if all(
                w in (t["name"] + " " + t["description"]).casefold() for w in words)]
        lines = [f"{len(tools)} tools" + (" match" if words else "")]
        for tool in tools[:60]:
            params = ", ".join((tool["inputSchema"].get("properties") or {}).keys())
            lines.append(f"- {tool['name']}({params}): {tool['description'][:160]}")
        if len(tools) > 60:
            lines.append(f"... and {len(tools) - 60} more: narrow the query")
        return "\n".join(lines)

    async def _mcp_call(self, args: dict[str, Any]) -> str:
        client = await self._client(args.get("server") or None)
        arguments = args.get("arguments") if isinstance(args.get("arguments"), dict) else {}
        try:
            result = await client.call_tool(str(args["tool"]), arguments)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            raise ToolError(f"{type(exc).__name__}: {exc}") from None
        parts = []
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            else:
                parts.append(json.dumps(block, ensure_ascii=False)[:2000])
        if not parts and "structuredContent" in result:
            parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
        text = "\n".join(parts) or "(no content)"
        if result.get("isError"):
            raise ToolError(text[:2000])
        return await self._clip(text, self.config.page_chars)


def _check_expr(source: str) -> None:
    """Rejects an expression that cannot be parsed or calls an unknown function."""
    tree = _parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None)
            if name not in FUNCTIONS and name not in _EXTRA_FUNCTIONS:
                known = ", ".join(sorted(set(FUNCTIONS) | _EXTRA_FUNCTIONS))
                raise ExprError(f"function '{name}' is not available; there is: {known}")


def _same_document(named: str, base: str) -> bool:
    """Whether a document's given name is a name for the cited file."""
    stem = _plain(base.rsplit(".", 1)[0])
    tokens = re.findall(r"[A-Za-z0-9]+", named)
    marks = [t for t in tokens if any(ch.isdigit() for ch in t)]
    if marks:
        return all(t.lower() in stem for t in marks)
    return any(len(t) >= 4 and t.lower() in stem for t in tokens)


def _is_stated(number: str, printed: set[float]) -> bool:
    return round(float(number.replace(",", "")), 9) in printed


def _all_stated(text: str, printed: set[float]) -> bool:
    return all(_is_stated(n, printed) for n in _ANY_NUMBER.findall(text))


def _stated_only(text: str, printed: set[float], room: int) -> str:
    """A requirement's words with only numbers its document prints.

    The citation in front ("Criteria 8.3:") goes, because the document and the
    clause have cells of their own. The words then run up to the first number
    the document does not print, or one number too many. If that leaves next to
    nothing, the words are kept and the numbers dropped.
    """
    lead = re.match(r"^[^:(]{0,28}\d[^:(]{0,10}:\s+", text)
    body = text[lead.end():] if lead and len(lead.group(0).split()) <= 5 else text
    end, kept = len(body), 0
    for match in _ANY_NUMBER.finditer(body):
        if kept >= room or not _is_stated(match.group(0), printed):
            end = match.start()
            break
        kept += 1
    cut = body[:end]
    if end < len(body):
        cut = re.sub(r"[\s(\[{<>=~≤≥:;,/\-–—+*×@$]+$", "", cut)
        if cut.count("(") > cut.count(")"):
            cut = cut[:cut.rindex("(")].rstrip(" ,;:")
        if len(cut.split()) < 4:
            # too little is left: say it in words, without the numbers
            cut = " ".join(re.sub(r"[-+]?\d[\d,]*(?:\.\d+)?\s?%?", " ", body).split())
            cut = re.sub(r"\(\s*\)|\s+(?=[,;:.)])", "", cut)
    if len(cut) > MAX_ROW_PROSE:
        cut = cut[:MAX_ROW_PROSE].rsplit(" ", 1)[0]
    return cut.strip()


def _as_printed(value: float, quote: str) -> str:
    """A number the way its source writes it ("310,000"), found in the quoted words."""
    for token in _ANY_NUMBER.findall(quote):
        try:
            if abs(float(token.replace(",", "")) - value) <= 1e-9 * max(1.0, abs(value)):
                return token.rstrip(",")
        except ValueError:
            continue
    return f"{value:g}"


_FILE_NAME = re.compile(
    r"[\w./\-]*[\w\-]\.(?:csv|xlsx|xlsm|json|md|txt|pdf|docx|ifc|dxf|yaml|yml|xml|py|png|svg|"
    r"geojson|zip|html)\b", re.I)
_CLAUSE_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.\-–]\d+)+[A-Za-z]?(?!\w)")
_NAMED_CLAUSE = re.compile(
    r"\b(table|figure|note|equation|eq|amendment|appendix|annex|item|detail|exhibit|"
    r"attachment|schedule|section|article|step|paragraph|para)\.?\s*\(?"
    r"([A-Z]?\d+[A-Za-z]?|[A-Z])\b", re.I)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def _value_cells(text: str, plain: bool = True) -> tuple[str, str]:
    """(value, unit) of a limit as written: a bare number when it states exactly one.

    `plain` drops thousands separators (310000); otherwise the number stays the
    way it was written (310,000), which is the way its document prints it.
    """
    numbers = _ONE_NUMBER.findall(text)
    if len(numbers) != 1:
        return text, ""
    rest = text.replace(numbers[0], " ", 1)
    rest = re.sub(r"^[\s=<>≤≥~:,]+|^(?:max(?:imum)?|min(?:imum)?|at least|at most|not"
                  r" (?:more|less) than|up to)\b[\s.:=]*", "", rest.strip(), flags=re.I)
    number = numbers[0].replace(",", "") if plain else numbers[0]
    return number.lstrip("+"), rest.strip(" ,;:=<>≤≥~")


def _number(text: str) -> Any:
    """A matched group as a number when it is one, else as the words it holds."""
    cleaned = text.strip().replace(",", "")
    try:
        value = float(cleaned)
    except ValueError:
        return text.strip()
    return int(value) if value.is_integer() and "." not in cleaned else value


def _describe(raw: Any) -> str:
    if not isinstance(raw, dict):
        return "not an object"
    label = raw.get("name") or raw.get("text") or raw.get("path") or ""
    entity = f"{raw.get('entity')}." if raw.get("entity") else ""
    return f"{raw.get('kind', '?')} {entity}{str(label)[:50]}".strip()


def _ranges(ids: list[str]) -> str:
    """V001, V002, V003, C01 -> V001–V003, C01."""
    out, start, prev = [], None, None
    for row_id in ids:
        head, number = row_id[0], int(row_id[1:])
        if prev and prev[0] == head and number == prev[1] + 1:
            prev = (head, number, row_id)
            continue
        if start:
            out.append(start if start == prev[2] else f"{start}–{prev[2]}")
        start, prev = row_id, (head, number, row_id)
    if start:
        out.append(start if start == prev[2] else f"{start}–{prev[2]}")
    return ", ".join(out)


def _size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1 << 20:
        return f"{size / 1024:.1f} kB"
    return f"{size / (1 << 20):.1f} MB"


def export(ledger: Ledger) -> dict[str, Any]:
    """The ledger shaped for scripts: load inputs from it instead of retyping them."""
    values: dict[str, Any] = {}
    entities: dict[str, dict[str, dict[str, Any]]] = {}
    for row in ledger.of("value"):
        d = row.data
        cell = {"value": d["value"], "unit": d["unit"], "id": row.id}
        if row.cite:
            cell["source"] = row.cite.short()
        if d["entity"]:
            etype, key = d["entity"].split(":", 1)
            entities.setdefault(etype, {}).setdefault(key, {})[d["name"]] = cell
        else:
            values[d["name"]] = cell
    return {
        "values": values,
        "entities": entities,
        "tables": {r.data["name"]: {"key_unit": r.data["key_unit"],
                                    "unit": r.data["unit"], "rows": r.data["rows"]}
                   for r in ledger.of("table")},
        "formulas": [{"id": r.id, "name": r.data["name"], "scope": r.data["scope"],
                      "expr": r.data["expr"], "unit": r.data["unit"]}
                     for r in ledger.of("formula")],
        "constraints": [{"id": r.id, "text": r.data["text"], "hard": r.data["hard"],
                         "scope": r.data["scope"], "expr": r.data["expr"],
                         "source": r.cite.short() if r.cite else None,
                         "quote": r.cite.quote if r.cite else None}
                        for r in ledger.of("constraint")],
        "notes": [r.data["text"] for r in ledger.of("note")],
        "deliverables": [{"id": r.id, "path": r.data["path"], "sheet": r.data.get("sheet"),
                          "binding": r.data.get("binding")}
                         for r in ledger.of("deliverable")],
    }


def scratch_dir(config: Config) -> str:
    return posixpath.normpath(config.scratch)


def quote(path: str) -> str:
    return shlex.quote(path)
