"""The code checker: no model call, only the failing lines come back.

It answers four questions about a ledger and the deliverables written so far:

1. Is every quoted source sentence really on the page the row cites?
2. Do the deliverable's copied values equal the ledger's values (units converted)?
3. Do the deliverable's computed values equal what the ledger's formulas give?
4. Does every binding requirement hold, for every entity it applies to?

Each failure gets one of six classes, which is also the failure taxonomy the
write-up reports: misread, omitted, unit, calc, violated, early.
"""

from __future__ import annotations

import ast
import csv
import dataclasses
import io
import json
import re
from typing import Any

from .expr import ExprError, MissingName, _parse, evaluate
from .images import IMAGE_EXTENSIONS
from .ledger import Ledger, Row, target
from .pages import PageIndex, contains_quote
from .taskio import TaskIO, TaskIOError
from .units import NONE, Quantity, UnitError, as_quantity, show

CLASSES = ("misread", "omitted", "unit", "calc", "violated", "early")
MAX_LINES = 40
_PLAIN = re.compile(r"\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+")
_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


@dataclasses.dataclass
class Finding:
    cls: str          # one of CLASSES
    hard: bool        # blocks finishing
    key: str          # stable across runs, so repeats can be counted
    message: str      # one short line for the model
    row: str | None = None

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class Report:
    findings: list[Finding] = dataclasses.field(default_factory=list)
    citations: tuple[int, int] = (0, 0)       # matching, total
    hard: tuple[int, int] = (0, 0)            # hard checks passed, evaluated
    soft: tuple[int, int] = (0, 0)
    deliverables: tuple[int, int] = (0, 0)    # present, declared
    computed: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.hard]

    @property
    def passed(self) -> bool:
        return not self.blocking

    def summary(self) -> str:
        return (f"hard {self.hard[0]}/{self.hard[1]} · citations"
                f" {self.citations[0]}/{self.citations[1]} match the source ·"
                f" deliverables {self.deliverables[0]}/{self.deliverables[1]} present")

    def render(self) -> str:
        """What the model sees: a verdict line and the failing lines only."""
        if self.passed and not self.findings:
            return f"PASS · {self.summary()}"
        lines = [("PASS" if self.passed else f"FAIL: {len(self.blocking)} blocking")
                 + f" · {self.summary()}"]
        # the same check failing on many entities is one line with a count: the
        # model needs to know what is wrong, not to read it two hundred times
        groups: dict[tuple, list[Finding]] = {}
        for finding in sorted(self.findings, key=lambda f: (not f.hard, f.key)):
            groups.setdefault((finding.hard, finding.cls, finding.row or finding.key),
                              []).append(finding)
        shown = list(groups.values())
        for members in shown[:MAX_LINES]:
            first = members[0]
            mark = "HARD" if first.hard else "soft"
            more = f" (+{len(members) - 1} more of the same check)" if len(members) > 1 else ""
            lines.append(f"- [{mark} {first.cls}] {first.message}{more}")
        if len(shown) > MAX_LINES:
            lines.append(f"- ... and {len(shown) - MAX_LINES} more kinds of failure")
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {"passed": self.passed, "summary": self.summary(),
                "citations": list(self.citations), "hard": list(self.hard),
                "soft": list(self.soft), "deliverables": list(self.deliverables),
                "findings": [f.to_json() for f in self.findings],
                "computed": self.computed}


# --- citations -------------------------------------------------------------

def numbers_in(text: str) -> list[float]:
    """Every number in `text`, reading 1,150 both as 1150 and as 1 and 150."""
    out = [float(token.replace(",", "")) for token in _GROUPED.findall(text)]
    for token in _PLAIN.findall(text):
        try:
            out.append(float(token))
        except ValueError:
            continue
    return out


def _has_number(value: float, numbers: list[float]) -> bool:
    return any(abs(abs(value) - n) <= 1e-9 * max(1.0, abs(value)) for n in numbers)


async def check_cite(index: PageIndex, row: Row) -> str | None:
    """Returns None when the row's citation holds, else one line saying why not."""
    cite = row.cite
    if cite is None:
        return None
    if await _is_picture(index, cite.file):
        # Words read off a picture cannot be matched by code. A value from a
        # drawing is held to the other rule instead: it counts when read twice.
        if row.kind == "value" and row.data.get("origin") != "drawing":
            return ("this file is a drawing: a value read from it needs"
                    " \"origin\":\"drawing\", and counts after a second reading")
        if row.kind == "table":
            return ("a table cannot be checked against a drawing: record its entries"
                    " as values with \"origin\":\"drawing\"")
        row.data["seen"] = True
        return None
    found = await index.check_quote(cite.file, cite.page, cite.quote)
    if not found.ok:
        return found.message
    if row.kind == "value":
        value = row.data["value"]
        if isinstance(value, str):
            if not contains_quote(cite.quote, value):
                return f"the quoted words do not contain '{value}'"
        elif not _has_number(float(value), numbers_in(cite.quote)):
            return (f"the quoted words do not contain the value {value:g};"
                    " quote the words that state it, in the source's own unit")
    if row.kind == "table":
        page_numbers = numbers_in(await index.page(cite.file, cite.page))
        missing = [k for k, v in row.data["rows"].items()
                   if not _has_number(float(v), page_numbers)]
        if missing:
            return (f"table values for {', '.join(missing[:5])} are not on"
                    f" {cite.file} p.{cite.page}")
    return None


async def _is_picture(index: PageIndex, file: str) -> bool:
    """Whether a cited file is a drawing without text: a picture, or a scanned PDF."""
    if file.startswith("@"):
        return False
    lower = file.lower()
    if lower.endswith(IMAGE_EXTENSIONS):
        return True
    if not lower.endswith(".pdf"):
        return False
    try:
        return not await index.pages(file)
    except TaskIOError:
        return False


# --- deliverable tables ----------------------------------------------------

def _cell_number(text: Any) -> tuple[float, int] | None:
    """Parses a cell as (number, decimals shown), or None when it is not numeric."""
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        shown = repr(float(text))
        return float(text), len(shown.split(".")[1]) if "." in shown else 0
    cleaned = str(text).strip().replace(",", "").rstrip("%").strip()
    cleaned = re.sub(r"^[$€£]\s*", "", cleaned)
    try:
        number = float(cleaned)
    except ValueError:
        return None
    decimals = len(cleaned.split(".")[1]) if "." in cleaned else 0
    return number, decimals


def _norm_key(value: Any) -> str:
    return " ".join(str(value).split()).casefold()


def sheet_names(data: bytes) -> list[str]:
    import openpyxl  # pylint: disable=import-outside-toplevel
    return list(openpyxl.load_workbook(io.BytesIO(data), read_only=True).sheetnames)


def parse_table(path: str, data: bytes, sheet: str | None) -> list[dict[str, Any]]:
    """Reads a deliverable table (csv, tsv, xlsx or json) as a list of records."""
    lower = path.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        import openpyxl  # pylint: disable=import-outside-toplevel
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = book[sheet] if sheet and sheet in book.sheetnames else book.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        rows = [r for r in rows if any(c is not None and str(c).strip() for c in r)]
        if not rows:
            return []
        header = [str(c).strip() if c is not None else "" for c in rows[0]]
        return [dict(zip(header, r)) for r in rows[1:]]
    if lower.endswith(".json"):
        loaded = json.loads(data.decode("utf-8-sig"))
        if isinstance(loaded, dict):
            for value in loaded.values():
                if isinstance(value, list):
                    loaded = value
                    break
        if not isinstance(loaded, list):
            raise ValueError("expected a JSON list of records")
        return [r for r in loaded if isinstance(r, dict)]
    text = data.decode("utf-8-sig", "replace")
    delimiter = "\t" if lower.endswith(".tsv") else ","
    return [dict(r) for r in csv.DictReader(io.StringIO(text), delimiter=delimiter)]


# --- the checker -----------------------------------------------------------

class Checker:
    """Runs every check the ledger supports against the task container."""

    def __init__(self, ledger: Ledger, index: PageIndex, task: TaskIO):
        self.ledger, self.index, self.task = ledger, index, task

    async def run(self) -> Report:
        report = Report()
        await self._citations(report)
        tables = await self._deliverables(report)
        self._bindings_and_constraints(report, tables)
        await self._scripts(report)
        for row in self.ledger.of("constraint"):
            if not row.data["expr"] and row.data.get("attest"):
                await verify_attest(self.index, row)
        self._coverage(report)
        return report

    # 1. citations
    async def _citations(self, report: Report) -> None:
        ok = total = 0
        for row in self.ledger.rows:
            if row.cite is None or row.kind == "clause" or row.data.get("seen"):
                continue           # copied from the page by code, or read off a picture
            total += 1
            if row.cite_ok is None:
                problem = await check_cite(self.index, row)
                row.cite_ok = problem is None
                row.data["cite_problem"] = problem or ""
            if row.cite_ok:
                ok += 1
            else:
                report.findings.append(Finding(
                    "misread", True, f"cite:{row.id}",
                    f"{row.id} {_label(row)}: {row.data.get('cite_problem')}", row.id))
        report.citations = (ok, total)

    # 2. deliverables exist, and bound tables parse
    async def _deliverables(self, report: Report) -> dict[str, list[dict[str, Any]]]:
        tables: dict[str, list[dict[str, Any]]] = {}
        outs = self.ledger.of("deliverable")
        present = 0
        files: dict[str, bytes] = {}
        for row in outs:
            path, sheet = row.data["path"], row.data.get("sheet")
            if path not in files:
                try:
                    files[path] = await self.task.read_file(path)
                except TaskIOError:
                    files[path] = b""
            data = files[path]
            if not data.strip():
                report.findings.append(Finding(
                    "early", True, f"out:{row.id}",
                    f"{row.id} deliverable {path} is missing or empty", row.id))
                continue
            if sheet and path.lower().endswith((".xlsx", ".xlsm")):
                try:
                    names = sheet_names(data)
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    names = None
                    report.findings.append(Finding(
                        "early", True, f"out:{row.id}:parse",
                        f"{row.id} {path} cannot be opened as a workbook: {exc}", row.id))
                    continue
                if sheet not in names:
                    report.findings.append(Finding(
                        "early", True, f"out:{row.id}:sheet",
                        f"{row.id} {path} has no sheet '{sheet}' (it has:"
                        f" {', '.join(names[:12])})", row.id))
                    continue
            present += 1
            binding = row.data.get("binding")
            if not binding:
                continue
            try:
                tables[row.id] = parse_table(path, data, sheet)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                report.findings.append(Finding(
                    "early", True, f"out:{row.id}:parse",
                    f"{row.id} {target(row.data)} cannot be read as a table: {exc}",
                    row.id))
        if not outs:
            report.findings.append(Finding(
                "early", True, "out:none",
                "no deliverable is declared: add a deliverable row for each file"
                " the task asks for"))
        report.deliverables = (present, len(outs))
        return tables

    # 3 + 4. copied values, computed values, constraints
    def _bindings_and_constraints(self, report: Report,
                                  tables: dict[str, list[dict[str, Any]]]) -> None:
        ledger = self.ledger
        entity_values: dict[str, dict[str, Any]] = {}   # "type:key" -> name -> value
        global_values: dict[str, Any] = {}
        sources: dict[tuple[str | None, str], Row] = {}
        for row in ledger.of("value"):
            d = row.data
            value = d["value"] if isinstance(d["value"], str) else Quantity.of(
                d["value"], d["unit"])
            if d["entity"]:
                etype, key = d["entity"].split(":", 1)
                entity_values.setdefault(f"{etype}:{_norm_key(key)}", {})[d["name"]] = value
            else:
                global_values[d["name"]] = value
            sources[(d["entity"], d["name"])] = row
        table_rows = {r.data["name"]: r for r in ledger.of("table")}
        formulas: dict[tuple[str | None, str], Row] = {
            (r.data["scope"], r.data["name"]): r for r in ledger.of("formula")}

        # design values chosen in the deliverables, per entity
        design: dict[str, dict[str, Any]] = {}
        cells: list[tuple[Row, str, str, str, dict, Any]] = []
        labels: dict[str, str] = {}  # normalised entity -> as written in the ledger
        for etype, keys in ledger.entities().items():
            for key in keys:
                labels[f"{etype}:{_norm_key(key)}"] = f"{etype}:{key}"
        for out in ledger.of("deliverable"):
            binding = out.data.get("binding")
            if not binding or out.id not in tables:
                continue
            records, etype = tables[out.id], binding["entity"]
            seen = set()
            # a key of several columns is written a+b
            key_columns = [_norm_key(k) for k in (binding["key"] or "").split("+") if k.strip()]
            for record in records:
                lowered = {_norm_key(k): v for k, v in record.items() if k is not None}
                if etype:
                    parts = [lowered.get(k) for k in key_columns]
                    if any(part is None or not str(part).strip() for part in parts):
                        continue
                    raw_key = "+".join(str(part).strip() for part in parts)
                    entity = f"{etype}:{_norm_key(raw_key)}"
                    labels.setdefault(entity, f"{etype}:{raw_key}")
                    seen.add(entity)
                else:
                    entity = ""
                for column, spec in binding["columns"].items():
                    if _norm_key(column) not in lowered:
                        report.findings.append(Finding(
                            "omitted", True, f"col:{out.id}:{column}",
                            f"{out.id} {target(out.data)} has no column '{column}'",
                            out.id))
                        continue
                    cell = lowered[_norm_key(column)]
                    cells.append((out, entity, column, spec["role"], spec, cell))
                    if spec["role"] == "design":
                        design.setdefault(entity, {})[spec["name"]] = _cell_value(
                            cell, spec["unit"])
            if etype and records and not seen:
                report.findings.append(Finding(
                    "omitted", True, f"key:{out.id}",
                    f"{out.id} {target(out.data)}: no row has the key column(s)"
                    f" '{binding['key']}' (columns: {', '.join(list(records[0])[:12])})",
                    out.id))
            if etype:
                for entity in labels:
                    if entity.startswith(f"{etype}:") and entity not in seen:
                        report.findings.append(Finding(
                            "omitted", True, f"row:{out.id}:{entity}",
                            f"{out.id} {target(out.data)} has no row for"
                            f" {labels[entity]}", out.id))

        memo: dict[tuple[str, str], Any] = {}
        active: set[tuple[str, str]] = set()

        def lookup(table_name, key):
            name = table_name if isinstance(table_name, str) else None
            row = table_rows.get(name or "")
            if row is None:
                raise ExprError(f"no table named '{table_name}'")
            unit, key_unit = row.data["unit"], row.data["key_unit"]
            for raw, value in row.data["rows"].items():
                if isinstance(key, str):
                    if _norm_key(raw) == _norm_key(key):
                        return Quantity.of(value, unit)
                    continue
                try:
                    if abs(float(raw.replace(",", "")) - as_quantity(key).to(key_unit)) \
                            <= 1e-9 * max(1.0, abs(float(raw.replace(",", "")))):
                        return Quantity.of(value, unit)
                except ValueError:
                    continue
            shown = key if isinstance(key, str) else show(as_quantity(key), key_unit)
            raise ExprError(f"table {name} has no row for {shown}")

        def members(scope) -> list[str]:
            return [e for e in labels if e.startswith(f"{scope}:")]

        def resolver(entity: str):
            def resolve(name: str):
                if entity:
                    if name in design.get(entity, {}):
                        return design[entity][name]
                    if name in entity_values.get(entity, {}):
                        return entity_values[entity][name]
                    etype = entity.split(":", 1)[0]
                    if (etype, name) in formulas:
                        return compute(entity, name, formulas[(etype, name)])
                if name in design.get("", {}):
                    return design[""][name]
                if name in global_values:
                    return global_values[name]
                if (None, name) in formulas:
                    return compute("", name, formulas[(None, name)])
                return None
            return resolve

        def aggregate(fn):
            def call(scope, name):
                values = []
                for e in members(scope):
                    value = resolver(e)(name)
                    values.append(as_quantity(
                        value if value is not None else _missing(name, labels[e])))
                if not values:
                    raise ExprError(f"no {scope} entities to aggregate")
                return fn(values)
            return call

        def _sum(values):
            total = values[0]
            for value in values[1:]:
                total = total + value
            return total

        extra = {
            "lookup": lookup,
            "total": aggregate(_sum),
            "highest": aggregate(lambda vs: max(vs, key=lambda q: q.si)),
            "lowest": aggregate(lambda vs: min(vs, key=lambda q: q.si)),
            "count": lambda scope: Quantity(float(len(members(scope))), NONE),
        }

        def compute(entity: str, name: str, row: Row):
            key = (entity, name)
            if key in memo:
                return memo[key]
            if key in active:
                raise ExprError(f"formula {name} depends on itself")
            active.add(key)
            try:
                memo[key] = evaluate(row.data["expr"], resolver(entity), extra)
            finally:
                active.discard(key)
            return memo[key]

        # copied and computed cells
        for out, entity, column, role, spec, cell in cells:
            label = labels.get(entity, "") or out.data["path"]
            where = f"{label} {column}"
            if role == "design":
                continue
            try:
                if role == "copy":
                    expected = (entity_values.get(entity, {}).get(spec["name"])
                                if entity else None)
                    if expected is None:
                        expected = global_values.get(spec["name"])
                    if expected is None:
                        raise MissingName(spec["name"])
                    source = sources.get((labels.get(entity) or None, spec["name"])) \
                        or sources.get((None, spec["name"]))
                    problem = _differs(cell, spec["unit"], expected, exact=True)
                    if problem:
                        report.findings.append(Finding(
                            "misread", True, f"copy:{out.id}:{entity}:{column}",
                            f"{where}: sheet has {problem[0]}, the ledger has"
                            f" {problem[1]} [{_ref(source)}]", out.id))
                else:
                    expected = resolver(entity)(spec["name"])
                    if expected is None:
                        raise MissingName(spec["name"])
                    problem = _differs(cell, spec["unit"], expected, exact=False)
                    if problem:
                        report.findings.append(Finding(
                            "calc", True, f"calc:{out.id}:{entity}:{column}",
                            f"{where}: sheet has {problem[0]}, recomputed from the"
                            f" ledger it is {problem[1]}", out.id))
                    if entity and not isinstance(expected, (str, bool)):
                        report.computed.setdefault(label, {})[spec["name"]] = show(
                            as_quantity(expected), spec["unit"])
            except MissingName as exc:
                report.findings.append(Finding(
                    "omitted", True, f"bind:{out.id}:{entity}:{column}",
                    f"{where}: cannot check, {exc} in the ledger", out.id))
            except UnitError as exc:
                report.findings.append(Finding(
                    "unit", True, f"unit:{out.id}:{entity}:{column}",
                    f"{where}: {exc}", out.id))
            except (ExprError, ZeroDivisionError) as exc:
                report.findings.append(Finding(
                    "calc", True, f"expr:{out.id}:{entity}:{column}",
                    f"{where}: {exc}", out.id))

        # constraints
        hard_ok = hard_all = soft_ok = soft_all = 0
        for row in ledger.of("constraint"):
            d = row.data
            hard = d["hard"]
            if not d["expr"]:
                continue  # handled by _coverage (attestation)
            scope = d["scope"]
            targets = members(scope) if scope else [""]
            if scope and not targets:
                report.findings.append(Finding(
                    "omitted", hard, f"con:{row.id}:none",
                    f"{row.id}: no {scope} entities in the ledger to check", row.id))
            for entity in targets:
                label = labels.get(entity, "")
                key = f"con:{row.id}:{entity}"
                prefix = f"{row.id} {label}".strip()
                if hard:
                    hard_all += 1
                else:
                    soft_all += 1
                try:
                    ok = evaluate(d["expr"], resolver(entity), extra)
                    if not isinstance(ok, bool):
                        raise ExprError("the check must be a comparison")
                except MissingName as exc:
                    report.findings.append(Finding(
                        "omitted", hard, key,
                        f"{prefix}: cannot check '{d['expr']}', {exc}", row.id))
                    continue
                except UnitError as exc:
                    report.findings.append(Finding(
                        "unit", hard, key, f"{prefix}: {exc} in '{d['expr']}'", row.id))
                    continue
                except (ExprError, ZeroDivisionError) as exc:
                    report.findings.append(Finding(
                        "calc", hard, key, f"{prefix}: {exc}", row.id))
                    continue
                if ok:
                    if hard:
                        hard_ok += 1
                    else:
                        soft_ok += 1
                    continue
                detail = _sides(d["expr"], resolver(entity), extra, formulas,
                                entity, sources, labels)
                source = f" <- {row.cite.short()}" if row.cite else ""
                report.findings.append(Finding(
                    "violated", hard, key,
                    f"{prefix}: {detail or d['expr'] + ' is false'}{source}", row.id))
        report.hard, report.soft = (hard_ok, hard_all), (soft_ok, soft_all)

    # 4b. checks written as scripts before the design existed
    async def _scripts(self, report: Report) -> None:
        """Runs each registered check script; a non-zero exit is a violation."""
        hard_ok, hard_all = report.hard
        for row in self.ledger.of("constraint"):
            script = row.data.get("script")
            if not script:
                continue
            if row.data["hard"]:
                hard_all += 1
            try:
                result = await self.task.exec(script["command"], 300)
            except TaskIOError as exc:
                result = {"exit_code": 1, "output": str(exc)}
            script["ok"] = result.get("exit_code") == 0
            if script["ok"]:
                if row.data["hard"]:
                    hard_ok += 1
                continue
            lines = [" ".join(l.split()) for l in str(result.get("output", "")).splitlines()
                     if l.strip()]
            shown = "; ".join(lines[:4])[:420] or f"exit code {result.get('exit_code')}"
            more = f" (+{len(lines) - 4} more lines)" if len(lines) > 4 else ""
            report.findings.append(Finding(
                "violated", row.data["hard"], f"script:{row.id}",
                f"{row.id} {row.data['text'][:70]}: check script says: {shown}{more}"
                + (f" <- {row.cite.short()}" if row.cite else ""), row.id))
        report.hard = (hard_ok, hard_all)

    # 5. what the ledger itself still owes
    def _coverage(self, report: Report) -> None:
        hard_ok, hard_all = report.hard
        for row in self.ledger.of("constraint"):
            d = row.data
            if d["expr"] or d.get("script"):
                continue
            attest = d.get("attest")
            if d["hard"]:
                hard_all += 1
            if attest and attest.get("ok"):
                if d["hard"]:
                    hard_ok += 1
                continue
            if not d["hard"] and not attest:
                continue  # a preference without a check is not chased
            why = (attest or {}).get("problem") or (
                "has no code check: attest where the deliverable satisfies it"
                " (attest tool: constraint id, file, quoted words)")
            report.findings.append(Finding(
                "omitted", d["hard"], f"attest:{row.id}",
                f"{row.id} {d['text'][:90]}: {why}", row.id))
        report.hard = (hard_ok, hard_all)
        for row in self.ledger.of("value"):
            if row.data.get("origin") == "drawing" and not row.data.get("second_look"):
                report.findings.append(Finding(
                    "misread", True, f"look:{row.id}",
                    f"{row.id} {_label(row)} was read from a drawing once: read the"
                    " drawing again and add the same row to confirm it", row.id))


async def verify_attest(index: PageIndex, row: Row) -> str | None:
    """Checks that an attestation's quote is in the deliverable it points to."""
    attest = row.data.get("attest") or {}
    index._pages.pop(index.key(attest.get("file", "")), None)  # pylint: disable=protected-access
    try:
        pages = await index.pages(attest["file"])
    except (TaskIOError, KeyError) as exc:
        problem = f"cannot read {attest.get('file')}: {exc}"
    else:
        found = any(contains_quote(page, attest["quote"]) for page in pages)
        problem = None if found else f"the quoted words are not in {attest['file']}"
    attest["ok"], attest["problem"] = problem is None, problem or ""
    return problem


def _missing(name: str, label: str):
    raise MissingName(f"{name} of {label}")


def _label(row: Row) -> str:
    d = row.data
    if row.kind == "value":
        return f"{d['entity']}.{d['name']}" if d["entity"] else d["name"]
    if row.kind == "constraint":
        return d["text"][:60]
    return d.get("name") or d.get("path") or ""


def _ref(row: Row | None) -> str:
    if row is None:
        return "no ledger row"
    return f"{row.id} <- {row.cite.short()}" if row.cite else row.id


def _cell_value(cell: Any, unit: str):
    parsed = _cell_number(cell)
    if parsed is None:
        return str(cell).strip()
    return Quantity.of(parsed[0], unit)


def _differs(cell: Any, unit: str, expected: Any, exact: bool) -> tuple[str, str] | None:
    """Returns (shown, expected) when the cell disagrees with `expected`."""
    if isinstance(expected, (str, bool)):
        same = _norm_key(cell) == _norm_key(expected)
        return None if same else (f"'{cell}'", f"'{expected}'")
    parsed = _cell_number(cell)
    expected_q = as_quantity(expected)
    want = expected_q.to(unit)  # raises UnitError on a wrong dimension
    if parsed is None:
        return (f"'{cell}'", show(expected_q, unit))
    number, decimals = parsed
    tolerance = 1e-9 * max(1.0, abs(want)) if exact else max(
        0.5 * 10 ** (-decimals) * 1.0001, 0.005 * abs(want))
    if abs(number - want) <= tolerance:
        return None
    return (f"{number:g} {unit}".strip(), show(expected_q, unit))


def _sides(source: str, resolve, extra, formulas, entity: str, sources, labels) -> str:
    """Describes a failed simple comparison as 'left = 3.38 % > right 3 %'."""
    try:
        node = _parse(source).body
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            return ""
        left_src = ast.unparse(node.left)
        right_src = ast.unparse(node.comparators[0])
        left = evaluate(left_src, resolve, extra)
        right = evaluate(right_src, resolve, extra)
        if isinstance(left, (str, bool)) or isinstance(right, (str, bool)):
            return f"{left_src} is '{left}', needs {ast.unparse(node)}"
        unit = _display_unit(left_src, right_src, formulas, entity, sources, labels)
        return (f"{left_src} = {show(as_quantity(left), unit)}, required"
                f" {_SYMBOL[type(node.ops[0])]} {show(as_quantity(right), unit)}")
    except Exception:  # pylint: disable=broad-exception-caught
        return ""


_SYMBOL = {ast.LtE: "<=", ast.GtE: ">=", ast.Lt: "<", ast.Gt: ">", ast.Eq: "==",
           ast.NotEq: "!="}


def _display_unit(left: str, right: str, formulas, entity: str, sources, labels) -> str:
    etype = entity.split(":", 1)[0] if entity else None
    for name in (left, right):
        for scope in (etype, None):
            if (scope, name) in formulas:
                return formulas[(scope, name)].data["unit"]
        for owner in (labels.get(entity) or None, None):
            row = sources.get((owner, name))
            if row is not None and not isinstance(row.data["value"], str):
                return row.data["unit"]
    return ""
