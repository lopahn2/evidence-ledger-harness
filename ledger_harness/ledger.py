"""The evidence ledger: every value and every binding requirement, with its source.

The ledger is the only thing the reading session hands to the solving session.
It is plain JSON with these kinds of rows:

    value        a number or word read from the project files, with unit and citation
    table        a lookup table (for example resistance by conductor size)
    formula      how a quantity is computed from values, as an expression
    constraint   a requirement, hard or soft, as a checkable expression where possible
    deliverable  a file the task asks for, and how its columns bind to ledger names
    note         a fact later work depends on that is not a number
    document     a file that is not in force (superseded, another scope), and why
    clause       a numbered clause of a document in force, listed by code

Nothing in this file knows about any particular task.
"""

from __future__ import annotations

import dataclasses
import json
import re
from typing import Any

from .units import UnitError, parse_unit

KINDS = ("value", "table", "formula", "constraint", "deliverable", "note", "document",
         "clause")
PREFIX = {"value": "V", "table": "T", "formula": "F", "constraint": "C",
          "deliverable": "O", "note": "N", "document": "D", "clause": "K"}
STANDINGS = ("in_force", "superseded", "other_scope", "reference")
ORIGINS = ("text", "table", "drawing", "instruction", "assumption")
ROLES = ("design", "copy", "computed")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_ENTITY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:.+$")


class LedgerError(ValueError):
    """A row does not fit the ledger's schema."""


@dataclasses.dataclass
class Cite:
    """Where a row comes from: a file, a page, and the words quoted from it."""

    file: str
    page: int
    quote: str

    @classmethod
    def parse(cls, raw: Any, required: bool) -> "Cite | None":
        if raw is None:
            if required:
                raise LedgerError("needs cite {file, page, quote}")
            return None
        if not isinstance(raw, dict):
            raise LedgerError("cite must be an object {file, page, quote}")
        file, page, quote = raw.get("file"), raw.get("page", 1), raw.get("quote")
        if not isinstance(file, str) or not file.strip():
            raise LedgerError("cite.file is missing")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise LedgerError("cite.page must be a page number starting at 1")
        if not isinstance(quote, str) or len(quote.strip()) < 3:
            raise LedgerError("cite.quote must quote the source words")
        return cls(file.strip(), page, " ".join(quote.split()))

    def short(self) -> str:
        return f"{self.file} p.{self.page}"


@dataclasses.dataclass
class Row:
    """One ledger row. `data` holds the kind-specific fields."""

    id: str
    kind: str
    data: dict[str, Any]
    cite: Cite | None = None
    cite_ok: bool | None = None  # None: not checked against the source yet
    added_by: str = ""

    def to_json(self) -> dict[str, Any]:
        out = {"id": self.id, "kind": self.kind, **self.data}
        if self.cite:
            out["cite"] = dataclasses.asdict(self.cite)
            out["cite_ok"] = self.cite_ok
        if self.added_by:
            out["added_by"] = self.added_by
        return out


def _text(raw: dict, key: str, required: bool = True) -> str | None:
    value = raw.get(key)
    if value is None or value == "":
        if required:
            raise LedgerError(f"'{key}' is missing")
        return None
    if not isinstance(value, str):
        raise LedgerError(f"'{key}' must be text")
    return value.strip()


def _unit(raw: dict, key: str = "unit") -> str:
    unit = raw.get(key) or ""
    if not isinstance(unit, str):
        raise LedgerError(f"'{key}' must be text")
    try:
        parse_unit(unit)
    except UnitError as exc:
        raise LedgerError(str(exc)) from None
    return unit.strip()


def _name(raw: dict, key: str = "name") -> str:
    name = _text(raw, key)
    if not _NAME.match(name):
        raise LedgerError(
            f"'{key}' must be a dotted identifier such as limits.vd_max, got '{name}'")
    return name


def _entity(raw: dict, required: bool = False) -> str | None:
    entity = _text(raw, "entity", required)
    if entity is not None and not _ENTITY.match(entity):
        raise LedgerError("'entity' must look like type:key, for example circuit:C-12")
    return entity


def _scope(raw: dict) -> str | None:
    scope = _text(raw, "scope", required=False)
    if scope is not None and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", scope):
        raise LedgerError("'scope' must be an entity type such as circuit")
    return scope


def _normalize(kind: str, raw: dict[str, Any]) -> tuple[dict[str, Any], Cite | None]:
    """Validates one raw row and returns its stored fields and citation."""
    if kind == "value":
        value = raw.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise LedgerError("'value' must be a number or a word")
        origin = raw.get("origin") or "text"
        if origin not in ORIGINS:
            raise LedgerError(f"'origin' must be one of {', '.join(ORIGINS)}")
        data = {"name": _name(raw), "entity": _entity(raw), "value": value,
                "unit": _unit(raw) if not isinstance(value, str) else "",
                "origin": origin, "note": _text(raw, "note", False) or "",
                "document": str(raw.get("document") or "").strip(),
                "clause": str(raw.get("clause") or "").strip(),
                # where code found the quote: the clause id and its heading
                "at": str(raw.get("at") or ""), "at_label": str(raw.get("at_label") or "")}
        if origin == "drawing":
            data["second_look"] = bool(raw.get("second_look"))
        return data, Cite.parse(raw.get("cite"), required=origin != "assumption")
    if kind == "table":
        rows = raw.get("rows")
        if not isinstance(rows, dict) or not rows:
            raise LedgerError("'rows' must map each key to a number")
        clean = {}
        for key, value in rows.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise LedgerError(f"rows['{key}'] must be a number")
            clean[str(key).strip()] = value
        data = {"name": _name(raw), "key_unit": _unit(raw, "key_unit"),
                "unit": _unit(raw), "rows": clean,
                "note": _text(raw, "note", False) or "",
                "at": str(raw.get("at") or ""), "at_label": str(raw.get("at_label") or "")}
        return data, Cite.parse(raw.get("cite"), required=True)
    if kind == "formula":
        data = {"name": _name(raw), "scope": _scope(raw), "expr": _text(raw, "expr"),
                "unit": _unit(raw), "note": _text(raw, "note", False) or "",
                "at": str(raw.get("at") or ""), "at_label": str(raw.get("at_label") or "")}
        return data, Cite.parse(raw.get("cite"), required=False)
    if kind == "constraint":
        hard = raw.get("hard")
        if not isinstance(hard, bool):
            raise LedgerError("'hard' must be true (binding) or false (preference)")
        data = {"text": _text(raw, "text"), "hard": hard, "scope": _scope(raw),
                "expr": _text(raw, "expr", False),
                "note": _text(raw, "note", False) or "",
                # what a register of requirements is asked for: where it is written
                # (as the document numbers it), the limit, and what it binds
                "document": str(raw.get("document") or "").strip(),
                "clause": str(raw.get("clause") or "").strip(),
                "value": str(raw.get("value") if raw.get("value") is not None else "").strip(),
                "binds": str(raw.get("binds") or "").strip(),
                "at": str(raw.get("at") or ""), "at_label": str(raw.get("at_label") or "")}
        return data, Cite.parse(raw.get("cite"), required=True)
    if kind == "deliverable":
        # "book.xlsx#Piers" names one sheet of a workbook: one row per sheet
        path, _, sheet = _text(raw, "path").partition("#")
        data = {"path": path.strip(), "sheet": sheet.strip() or None,
                "description": _text(raw, "description", False) or ""}
        binding = raw.get("binding")
        if binding is not None:
            data["binding"] = _binding(binding)
            data["sheet"] = data["sheet"] or data["binding"]["sheet"]
            data["binding"]["sheet"] = data["sheet"]
        return data, Cite.parse(raw.get("cite"), required=False)
    if kind == "note":
        return {"text": _text(raw, "text")}, Cite.parse(raw.get("cite"), required=False)
    if kind == "document":
        status = raw.get("status")
        if status not in STANDINGS:
            raise LedgerError(f"'status' must be one of {', '.join(STANDINGS)}")
        return ({"file": _text(raw, "file"), "status": status,
                 "why": _text(raw, "why", False) or ""},
                Cite.parse(raw.get("cite"), required=False))
    if kind == "clause":
        data = {"file": _text(raw, "file"), "clause": _text(raw, "clause"),
                "label": _text(raw, "label", False) or "",
                "text": _text(raw, "text"), "value": str(raw.get("value") or ""),
                "unit": str(raw.get("unit") or ""), "hard": bool(raw.get("hard")),
                "about": str(raw.get("about") or ""), "skip": bool(raw.get("skip")),
                # every number the clause states as a limit: [[5, "%"], [3, ""]]
                "stated": [[float(n), str(u)] for n, u in (raw.get("stated") or [])]}
        return data, Cite.parse(raw.get("cite"), required=False)
    raise LedgerError(f"'kind' must be one of {', '.join(KINDS)}")


def _binding(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise LedgerError("'binding' must be an object")
    columns = raw.get("columns")
    if not isinstance(columns, dict) or not columns:
        raise LedgerError("binding.columns must map each column to {name, unit, role}")
    out_cols = {}
    for column, spec in columns.items():
        if not isinstance(spec, dict):
            raise LedgerError(f"binding.columns['{column}'] must be an object")
        role = spec.get("role") or "copy"
        if role not in ROLES:
            raise LedgerError(f"role must be one of {', '.join(ROLES)}")
        out_cols[str(column)] = {"name": _name(spec), "unit": _unit(spec), "role": role}
    entity = _text(raw, "entity", required=False)
    return {"entity": entity, "key": _text(raw, "key", required=entity is not None),
            "sheet": _text(raw, "sheet", False), "columns": out_cols}


class Ledger:
    """Rows in insertion order, with stable ids per kind."""

    def __init__(self) -> None:
        self.rows: list[Row] = []
        self._counts = {kind: 0 for kind in KINDS}

    # --- writing ---------------------------------------------------------

    def add(self, raw: dict[str, Any], added_by: str = "") -> Row:
        """Validates `raw`, replaces a row describing the same thing, and stores it."""
        if not isinstance(raw, dict):
            raise LedgerError("a row must be an object")
        kind = raw.get("kind")
        if kind not in KINDS:
            raise LedgerError(f"'kind' must be one of {', '.join(KINDS)}")
        data, cite = _normalize(kind, raw)
        key = self._identity(kind, data)
        for row in self.rows:
            if row.kind == kind and self._identity(kind, row.data) == key:
                row.data, row.cite, row.cite_ok, row.added_by = data, cite, None, added_by
                return row
        self._counts[kind] += 1
        width = 3 if kind in ("value", "clause") else 2
        row = Row(f"{PREFIX[kind]}{self._counts[kind]:0{width}d}", kind, data, cite,
                  None, added_by)
        self.rows.append(row)
        return row

    @staticmethod
    def _identity(kind: str, data: dict[str, Any]) -> tuple:
        if kind == "value":
            return (data["entity"], data["name"])
        if kind in ("table", "formula"):
            return (data.get("scope"), data["name"])
        if kind == "constraint":
            return (data["scope"], " ".join(data["text"].lower().split()))
        if kind == "note":
            return (" ".join(data["text"].lower().split()),)
        if kind == "document":
            return (data["file"],)
        if kind == "clause":
            return (data["file"], data["clause"])
        return (data["path"], data.get("sheet"))

    def remove(self, row_id: str) -> bool:
        before = len(self.rows)
        self.rows = [r for r in self.rows if r.id != row_id]
        return len(self.rows) < before

    # --- reading ---------------------------------------------------------

    def of(self, kind: str) -> list[Row]:
        return [r for r in self.rows if r.kind == kind]

    def get(self, row_id: str) -> Row | None:
        return next((r for r in self.rows if r.id == row_id), None)

    def entities(self, kind: str | None = None) -> dict[str, list[str]]:
        """Returns entity keys by type, in first-seen order."""
        out: dict[str, list[str]] = {}
        for row in self.of("value"):
            entity = row.data.get("entity")
            if not entity:
                continue
            etype, key = entity.split(":", 1)
            if kind and etype != kind:
                continue
            out.setdefault(etype, [])
            if key not in out[etype]:
                out[etype].append(key)
        return out

    def stats(self) -> dict[str, int]:
        constraints = self.of("constraint")
        cited = [r for r in self.rows if r.cite and r.kind != "clause"]
        return {
            "values": len(self.of("value")),
            "tables": len(self.of("table")),
            "formulas": len(self.of("formula")),
            "constraints": len(constraints),
            "hard": sum(1 for r in constraints if r.data["hard"]),
            "deliverables": len(self.of("deliverable")),
            "notes": len(self.of("note")),
            "clauses": len(self.of("clause")),
            "cited": len(cited),
            "cite_ok": sum(1 for r in cited if r.cite_ok),
            "rows": len(self.rows),
        }

    def to_json(self) -> dict[str, Any]:
        return {"format": 1, "rows": [r.to_json() for r in self.rows]}

    def dumps(self) -> str:
        return json.dumps(self.to_json(), ensure_ascii=False, indent=1)

    @classmethod
    def loads(cls, text: str) -> "Ledger":
        ledger = cls()
        for raw in json.loads(text).get("rows", []):
            row = ledger.add(raw, raw.get("added_by", ""))
            row.cite_ok = raw.get("cite_ok")
        return ledger

    # --- rendering -------------------------------------------------------

    def render(self, kinds: tuple[str, ...] = KINDS, entity: str | None = None,
               name: str | None = None, table_rows_max: int | None = None,
               entities_max: int | None = None, file: str = "ledger.json",
               clauses_max: int | None = None) -> str:
        """A compact text view: what the solving session reads instead of the files.

        With `table_rows_max` and `entities_max`, long tables and long lists of
        entities are not printed: the view names them and points to `file`, where
        scripts read them anyway.
        """
        lines: list[str] = []
        if "note" in kinds and not entity and not name and self.of("note"):
            lines.append("## Notes")
            lines += [f"- {r.id} {r.data['text']}" + (f" <- {_src(r)}" if r.cite else "")
                      for r in self.of("note")]
        if "document" in kinds and not entity and not name and self.of("document"):
            lines.append("## Documents and their standing")
            lines += [f"- {r.id} {r.data['file']}: {r.data['status'].upper()}"
                      + (f" ({r.data['why']})" if r.data["why"] else "")
                      for r in self.of("document")]
        if "value" in kinds:
            plain = [r for r in self.of("value") if not r.data["entity"]]
            plain = [r for r in plain if _wanted(r, entity, name)]
            if plain:
                lines.append("## Values")
                lines += [_value_line(r) for r in plain]
            by_entity: dict[str, list[Row]] = {}
            for row in self.of("value"):
                if row.data["entity"] and _wanted(row, entity, name):
                    by_entity.setdefault(row.data["entity"], []).append(row)
            if by_entity:
                lines.append("## Entities")
                counts: dict[str, int] = {}
                for key in by_entity:
                    counts[key.split(":", 1)[0]] = counts.get(key.split(":", 1)[0], 0) + 1
                shown: dict[str, int] = {}
                for key, rows in by_entity.items():
                    etype = key.split(":", 1)[0]
                    shown[etype] = shown.get(etype, 0) + 1
                    if entities_max is not None and counts[etype] > entities_max:
                        if shown[etype] == 4:
                            attrs = sorted({r.data["name"] for k, rs in by_entity.items()
                                            if k.startswith(etype + ":") for r in rs})
                            lines.append(
                                f"- ... {counts[etype] - 3} more {etype} entities with"
                                f" {', '.join(attrs)}: all in {file} ->"
                                f" entities['{etype}']")
                        if shown[etype] >= 4:
                            continue
                    cells = "; ".join(
                        f"{r.data['name']}={_show(r.data)}[{r.id}{_flag(r)}]" for r in rows)
                    lines.append(f"- {key}: {cells}")
                sources = sorted({r.cite.short() for rows in by_entity.values()
                                  for r in rows if r.cite})
                lines.append(f"  (sources: {', '.join(sources)})")
        if "table" in kinds and not entity:
            tables = [r for r in self.of("table") if _wanted(r, None, name)]
            if tables:
                lines.append("## Tables")
            for r in tables:
                items = list(r.data["rows"].items())
                if table_rows_max is not None and len(items) > table_rows_max:
                    cells = (", ".join(f"{k}: {v}" for k, v in items[:3])
                             + f", ... {len(items)} rows in {file} ->"
                               f" tables['{r.data['name']}']")
                else:
                    cells = ", ".join(f"{k}: {v}" for k, v in items)
                lines.append(
                    f"- {r.id} {r.data['name']} [{r.data['key_unit'] or 'key'} ->"
                    f" {r.data['unit'] or '1'}] {{{cells}}} <- {_src(r)}")
        if "formula" in kinds and not entity:
            formulas = [r for r in self.of("formula") if _wanted(r, None, name)]
            if formulas:
                lines.append("## Formulas")
            for r in formulas:
                scope = f" (per {r.data['scope']})" if r.data["scope"] else ""
                lines.append(
                    f"- {r.id} {r.data['name']}{scope} = {r.data['expr']}"
                    f" [{r.data['unit'] or '1'}]"
                    + (f" <- {_src(r)}" if r.cite else ""))
        if "constraint" in kinds and not entity and not name:
            constraints = self.of("constraint")
            if constraints:
                lines.append("## Constraints")
            for r in constraints:
                level = "HARD" if r.data["hard"] else "soft"
                where = r.data.get("at") or r.data.get("clause")
                if where:
                    level += f" [{r.data.get('document') or ''} {where}]".replace("[ ", "[")
                scope = f" (each {r.data['scope']})" if r.data["scope"] else ""
                check = r.data["expr"] or "NOT CHECKABLE BY CODE: verify by hand"
                # the source's own words ride along, so the solving session can
                # apply and cite a requirement without opening the file again
                words = f': "{r.cite.quote}"' if r.cite else ""
                lines.append(
                    f"- {r.id} {level}{scope}: {r.data['text']} | check: {check}"
                    f" <- {_src(r)}{words}")
        if "clause" in kinds and not entity and self.of("clause"):
            listed = [r for r in self.of("clause")
                      if not name or name in r.data["file"] or name in r.data["clause"]]
            shown = listed if clauses_max is None else listed[:clauses_max]
            if listed:
                lines.append("## Clauses of the documents in force (listed by code)")
            last = None
            for r in shown:
                if r.data["file"] != last:
                    last = r.data["file"]
                    lines.append(f"{last}:")
                skipped = " (skipped: not this scope)" if r.data["skip"] else ""
                lines.append(f"- {r.id} {r.data['clause']}{skipped}: {r.data['text'][:230]}")
            if len(listed) > len(shown):
                lines.append(f"- ... {len(listed) - len(shown)} more: ledger_view"
                             " kind=clause name=<file>")
        if "deliverable" in kinds and not entity and not name:
            outs = self.of("deliverable")
            if outs:
                lines.append("## Deliverables")
            for r in outs:
                line = f"- {r.id} {target(r.data)}: {r.data['description']}"
                binding = r.data.get("binding")
                if binding:
                    cols = ", ".join(
                        f"{c}={s['name']}[{s['unit'] or '1'}]({s['role']})"
                        for c, s in binding["columns"].items())
                    key = (f" one row per {binding['entity']} keyed by"
                           f" '{binding['key']}';" if binding["entity"] else "")
                    line += f" | binding:{key} {cols}"
                lines.append(line)
        return "\n".join(lines) if lines else "(the ledger is empty)"


def brief(ledger: "Ledger") -> str:
    """What is already recorded, without sources or table bodies.

    A reading session that continues from an earlier one needs to know what is
    in the ledger, not to read it all again; details are one `ledger_view` away.
    """
    lines: list[str] = []
    plain = [r for r in ledger.of("value") if not r.data["entity"]]
    if plain:
        lines.append("Values: " + "; ".join(
            f"{r.data['name']}={_show(r.data)}" for r in plain))
    by_type: dict[str, dict[str, set[str]]] = {}
    for row in ledger.of("value"):
        if row.data["entity"]:
            etype, key = row.data["entity"].split(":", 1)
            by_type.setdefault(etype, {}).setdefault(key, set()).add(row.data["name"])
    for etype, keys in by_type.items():
        names = sorted(set().union(*keys.values()))
        shown = ", ".join(list(keys)[:40]) + (" ..." if len(keys) > 40 else "")
        lines.append(f"Entities {etype} ({len(keys)}): {shown} | recorded: {', '.join(names)}")
    tables = ledger.of("table")
    if tables:
        lines.append("Tables: " + "; ".join(
            f"{r.data['name']}[{r.data['key_unit'] or 'key'}->{r.data['unit'] or '1'},"
            f" {len(r.data['rows'])} rows]" for r in tables))
    for r in ledger.of("formula"):
        scope = f"({r.data['scope']})" if r.data["scope"] else ""
        lines.append(f"Formula {r.data['name']}{scope} = {r.data['expr']}")
    for r in ledger.of("constraint"):
        level = "HARD" if r.data["hard"] else "soft"
        check = f" | check: {r.data['expr']}" if r.data["expr"] else ""
        lines.append(f"{r.id} {level}: {r.data['text'][:110]}{check}"
                     + (f" <- {r.cite.short()}" if r.cite else ""))
    for r in ledger.of("deliverable"):
        binding = r.data.get("binding")
        bound = (" | bound: " + ", ".join(binding["columns"])) if binding else ""
        lines.append(f"{r.id} deliver {target(r.data)}{bound}")
    for r in ledger.of("note"):
        lines.append(f"Note {r.id}: {r.data['text']}")
    for r in ledger.of("document"):
        lines.append(f"Document {r.data['file']}: {r.data['status']}")
    return "\n".join(lines) if lines else "(the ledger is empty)"


def target(data: dict[str, Any]) -> str:
    """A deliverable as the model writes it: the path, plus #sheet for one sheet."""
    return data["path"] + (f"#{data['sheet']}" if data.get("sheet") else "")


def _wanted(row: Row, entity: str | None, name: str | None) -> bool:
    if entity and not (row.data.get("entity") or "").startswith(entity):
        return False
    if name and name not in row.data.get("name", ""):
        return False
    return True


def _show(data: dict[str, Any]) -> str:
    value = data["value"]
    if isinstance(value, str):
        return f"'{value}'"
    return f"{value:g} {data['unit']}".strip()


def _flag(row: Row) -> str:
    if row.cite_ok is False:
        return " !cite"
    if row.data.get("origin") == "drawing" and not row.data.get("second_look"):
        return " drawing"
    return ""


def _src(row: Row) -> str:
    return row.cite.short() if row.cite else "no source"


def _value_line(row: Row) -> str:
    d = row.data
    return f"- {row.id} {d['name']} = {_show(d)} <- {_src(row)}{_flag(row)}"
