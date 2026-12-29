"""Tests of the harness's rules. Run from the repository root:

    python -m unittest discover -s tests -v

The example task they use lives beside the harness in the prototype
(`../mock`); tests that need it are skipped when it is not there.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ledger_harness import clauses, expr, units  # noqa: E402
from ledger_harness.budget import Budget, Usage  # noqa: E402
from ledger_harness.checker import Checker, numbers_in  # noqa: E402
from ledger_harness.config import Config  # noqa: E402
from ledger_harness.gate import Gate  # noqa: E402
from ledger_harness.journal import Journal  # noqa: E402
from ledger_harness.ledger import Ledger, LedgerError  # noqa: E402
from ledger_harness.pages import PageIndex, contains_quote  # noqa: E402
from ledger_harness.run import Run  # noqa: E402
from ledger_harness.taskio import LocalIO  # noqa: E402
from ledger_harness.tools import ToolHost  # noqa: E402

MOCK = os.path.join(os.path.dirname(ROOT), "mock")
HAS_EXAMPLE = os.path.isdir(os.path.join(MOCK, "task", "files"))
VD_FILE = "standards/ES-201-voltage-drop.pdf"


def run(coro):
    return asyncio.run(coro)


class Units(unittest.TestCase):
    def test_converts_between_units_of_one_dimension(self):
        self.assertAlmostEqual(units.Quantity.of(0.46, "km").to("m"), 460)
        self.assertAlmostEqual(units.Quantity.of(3, "%").to(""), 0.03)
        self.assertAlmostEqual(units.Quantity.of(1, "gpm").to("L/s"), 0.0630902, 6)
        self.assertAlmostEqual(units.Quantity.of(1, "ksi").to("MPa"), 6.894757, 5)

    def test_compound_units_cancel(self):
        drop = (units.Quantity.of(88, "A") * units.Quantity.of(460, "m")
                * units.Quantity.of(0.193, "ohm/km"))
        self.assertAlmostEqual(drop.to("V"), 88 * 0.460 * 0.193)

    def test_a_label_is_not_a_unit_to_a_power(self):
        from ledger_harness.units import UnitError, parse_unit
        with self.assertRaises(UnitError):
            parse_unit("m2024")

    def test_mixed_dimensions_are_refused(self):
        with self.assertRaises(units.UnitError):
            _ = units.Quantity.of(1, "A") + units.Quantity.of(1, "V")
        with self.assertRaises(units.UnitError):
            units.Quantity.of(1, "m").to("s")
        with self.assertRaises(units.UnitError):
            units.parse_unit("furlong")


class Expressions(unittest.TestCase):
    def setUp(self):
        self.values = {"load": units.Quantity.of(88, "A"),
                       "length": units.Quantity.of(460, "m"),
                       "r": units.Quantity.of(0.193, "ohm/km"),
                       "system.voltage": units.Quantity.of(400, "V"),
                       "limits.vd": units.Quantity.of(3, "%")}

    def test_formula_with_units(self):
        vd = expr.evaluate("sqrt(3) * load * length * r / system.voltage", self.values.get)
        self.assertAlmostEqual(vd.to("%"), 3.383, 2)
        self.assertFalse(expr.evaluate(
            "sqrt(3) * load * length * r / system.voltage <= limits.vd", self.values.get))

    def test_missing_name_is_reported_by_name(self):
        with self.assertRaises(expr.MissingName) as caught:
            expr.evaluate("load * size", self.values.get)
        self.assertEqual(caught.exception.name, "size")

    def test_nothing_but_arithmetic_runs(self):
        for source in ("__import__('os').system('true')", "load.__class__",
                       "[1, 2]", "lambda: 1", "open('x')"):
            with self.assertRaises((expr.ExprError, units.UnitError)):
                expr.evaluate(source, self.values.get)

    def test_names_in(self):
        self.assertEqual(expr.names_in("vd <= limits.vd and lookup('t', size) > 0"),
                         {"vd", "limits.vd", "size"})


class Quotes(unittest.TestCase):
    def test_whitespace_dashes_and_gaps(self):
        page = "10.3 The voltage drop of each feeder\nat design load current shall not ex-\nceed"
        self.assertTrue(contains_quote(page, "voltage drop of each feeder at design"))
        self.assertTrue(contains_quote("capacity – Table 2", "capacity - table 2"))
        self.assertTrue(contains_quote(page, "The voltage drop ... design load current"))
        self.assertFalse(contains_quote(page, "shall not exceed 5 %"))

    def test_numbers_in_text(self):
        self.assertIn(1150.0, numbers_in("costs 1,150 USD"))
        self.assertIn(9.4, numbers_in("16,9.4"))
        self.assertIn(88.0, numbers_in("C-12 Intake pump P-4 88 A 0.85"))


class ClauseNumbers(unittest.TestCase):
    def test_decimal_sections_tables_and_paragraphs(self):
        page = "\n".join([
            "DOCUMENT X-1 REVISION 2", "1. PURPOSE", "This sets the criteria.",
            "2. LIMITS", "The ratio shall not exceed 2.5 and the brace carries",
            "12 kip at least.", "2.1 Spacing. Braces at 20 ft at most.",
            "TABLE 4 - CAPACITIES", "P1 36/4 555 18.0", "3. REPORTING",
            "(a) Capacity. (1) Each unit shall carry 4 times the load.",
            "(2) Connections shall resist 1.5 times the moment, see paragraph",
            "(a)(1) of this section.", "(b) Access. (1)", "Ladders shall be provided.",
            "(i) Rungs at 12 inches.", "SECTION 5 - TIE-DOWNS", "Step 1: Find the load.",
            "Step 2: Size the anchor.", "5-3.7 Flushing Velocity", "Keep 3.28 ft/s.",
            "6. Contents . . . . . . 12"])
        found = clauses.scan([page])
        self.assertEqual([c.id for c in found], [
            "1", "2", "2.1", "Table 4", "3", "3(a)(1)", "3(a)(2)", "3(b)(1)", "3(b)(1)(i)",
            "5", "5 Step 1", "5 Step 2", "5-3.7"])
        self.assertEqual(found[1].label, "2 LIMITS")
        # a quote is placed under the heading above it
        spot = clauses.locate([page], 1, "brace carries 12 kip")
        self.assertEqual(clauses.clause_at(found, *spot).id, "2")
        self.assertEqual(clauses.quantities(found[1].text), [(2.5, ""), (12.0, "kip")])
        self.assertEqual(clauses.value_text(clauses.quantities(found[2].text)),
                         ("20", "ft"))

    def test_a_dxf_drawing_reads_as_notes_and_coordinates(self):
        from ledger_harness.pages import _dxf
        def entity(kind, layer, *pairs):
            out = ["0", kind, "8", layer]
            for code, value in pairs:
                out += [str(code), str(value)]
            return out
        body = (["0", "SECTION", "2", "ENTITIES"]
                + entity("TEXT", "S-ANNO", (10, -55), (20, 230), (1, "1. ROOF DECK: TYPE B."))
                + entity("TEXT", "S-ANNO", (10, -55), (20, 225), (1, "2. JOISTS AT 5'-0\" O.C."))
                + entity("MTEXT", "A-ANNO", (10, 0), (20, 300),
                         (1, "NOTE 1: AS-BUILT EXTENTS.\\PSEE THE MODEL."))
                + entity("LWPOLYLINE", "A-WALL", (70, 1), (10, 0), (20, 0), (10, 240), (20, 0),
                         (10, 240), (20, 180))
                + entity("LINE", "S-GRID", (10, 0), (20, -14), (11, 0), (21, 194))
                + ["0", "ENDSEC", "0", "EOF"])
        pages = _dxf("\n".join(body))
        text = pages[0]
        self.assertIn("1. ROOF DECK: TYPE B.   [S-ANNO at -55, 230]", text)
        self.assertIn("NOTE 1: AS-BUILT EXTENTS.   [A-ANNO at 0, 300]\nSEE THE MODEL.", text)
        self.assertIn("POLYLINE [A-WALL] closed 3 points: (0, 0) (240, 0) (240, 180)", text)
        self.assertIn("LINE [S-GRID] (0, -14) to (0, 194)", text)
        self.assertEqual([c.id for c in clauses.scan(pages)], ["Note 1", "1", "2"])

    def test_what_is_not_a_clause(self):
        self.assertTrue(clauses.is_page_ref("p.2 Chords"))
        self.assertFalse(clauses.is_page_ref("7.3.1 Step 4"))
        self.assertTrue(clauses.several("6.3; (e)(1), (b)(10)"))
        self.assertTrue(clauses.several("TWP-09 rev C / 29 CFR 1926.451"))
        self.assertFalse(clauses.several("Cleaning, Flushing and Passivation"))
        self.assertEqual(clauses.row_label('  "sds": 0.44,', 0), "sds")
        self.assertEqual(clauses.row_label("W | EY-1 | 44.0 | ft", 0), "W / EY-1")
        # a line of prose that starts with a number is not a heading
        self.assertEqual(clauses.scan(["1.25 times the load applies.\n2026 was the year."]),
                         [])

    def test_a_contents_list_without_dot_leaders_is_not_the_document(self):
        contents = "\n".join([
            "TABLE OF CONTENTS", "PART 1 GENERAL", "1.1 REFERENCES", "1.2 SUBMITTALS",
            "PART 2 PRODUCTS", "2.1 MATERIALS", "2.2 MIXES", "PART 3 EXECUTION",
            "3.1 PLACING", "3.2 CURING"])
        body = "\n".join([
            "PART 1 GENERAL", "1.1 REFERENCES", "The publications listed form a part.",
            "1.2 SUBMITTALS", "Submit the mix design 14 days before placing.",
            "PART 2 PRODUCTS", "2.1 MATERIALS", "Cement shall be Type II.",
            "2.2 MIXES", "The water-cement ratio shall not exceed 0.45.",
            "PART 3 EXECUTION", "3.1 PLACING", "Place within 90 minutes of batching."])
        found = clauses.scan([contents, body])
        # the list of headings is dropped; the document itself is read from its 1.1
        self.assertEqual([c.id for c in found if c.page == 1], [])
        self.assertEqual([c.id for c in found if c.page == 2],
                         ["1.1", "1.2", "2.1", "2.2", "3.1"])
        spot = clauses.locate([contents, body], 2, "ratio shall not exceed 0.45")
        self.assertEqual(clauses.clause_at(found, *spot).label, "2.2 MIXES")

    def test_list_items_inside_a_section_are_not_the_next_sections(self):
        page = "\n".join([
            "1.5 SUBMITTALS", "Submit the following:", "1. Mix design.",
            "2. Test reports for the aggregate.", "3. Curing plan.",
            "1.6 DELIVERY", "Deliver in sealed bags.", "1.7 STORAGE", "Store dry.",
            "2.1 MATERIALS", "Cement shall be Type II."])
        found = clauses.scan([page])
        self.assertEqual([c.id for c in found], ["1.5", "1.6", "1.7", "2.1"])
        self.assertIn("Curing plan", found[0].text)

    def test_numbering_that_starts_again_is_followed(self):
        page = "\n".join([
            "1. SCOPE", "1.1 General. This part covers motors.",
            "2. LOADS", "2.1 Wind. Use 115 mph.",
            "1. Incorporation by reference. The following apply.",
            "1.1 Standard A applies.", "1.2 Standard B applies.",
            "2. General. Determine the rating as follows.",
            "2.1 Rated capacity must be at least 5 kW."])
        found = clauses.scan([page])
        self.assertEqual([c.id for c in found],
                         ["1", "1.1", "2", "2.1", "1", "1.1", "1.2", "2", "2.1"])
        spot = clauses.locate([page], 1, "must be at least 5 kW")
        self.assertEqual(clauses.clause_at(found, *spot).line, 8)
        # a long numbered list is not a new start: nothing firm follows it
        listed = "\n".join(["3.2 Reporting. The report shall hold:"]
                           + [f"{n}. Item number {n} of the report." for n in range(1, 15)]
                           + ["3.3 Records. Keep them 5 years.", "3.4 Review. Yearly."])
        self.assertEqual([c.id for c in clauses.scan([listed])], ["3.2", "3.3", "3.4"])

    def test_readings_and_amended_sections(self):
        # a reading with its unit is not a heading
        found = clauses.scan(["1. Results\nThe peak pressure was\n12.4 Pa at the inlet."])
        self.assertEqual([c.id for c in found], ["1"])
        # a paragraph that amends a section of another code names that section first
        page = "\n".join([
            "2-4 CHAPTER 18 SOILS.", "2-4.1 Section 1801 GENERAL.",
            "2-4.1.1 1801.1 Scope. [Replacement] Replace the paragraph.",
            "2-4.1.2 1801.2 Design basis. [Supplement] The factor of safety shall be 2.0."])
        found = clauses.scan([page])
        self.assertEqual([c.id for c in found], ["2-4", "2-4.1", "2-4.1.1", "2-4.1.2"])
        self.assertEqual(found[3].title, "Design basis")


class ComeBackLater(unittest.TestCase):
    def test_a_usage_limit_is_a_wait_not_a_failure(self):
        from ledger_harness.drivers.claude_code import LIMITED
        # the wording that ended eight runs in seconds before it was recognised
        self.assertTrue(LIMITED.search("You've hit your 5-hour limit · resets 2pm (Asia/Seoul)"))
        self.assertTrue(LIMITED.search("Claude usage limit reached"))
        self.assertTrue(LIMITED.search("API Error: 529 overloaded"))
        self.assertFalse(LIMITED.search("error_max_turns"))


class LedgerRows(unittest.TestCase):
    def test_a_row_needs_its_source(self):
        with self.assertRaises(LedgerError):
            Ledger().add({"kind": "value", "name": "x", "value": 1, "unit": "A"})
        with self.assertRaises(LedgerError):
            Ledger().add({"kind": "value", "name": "x", "value": 1, "unit": "parsecs",
                          "cite": {"file": "a.pdf", "page": 1, "quote": "one"}})
        with self.assertRaises(LedgerError):
            Ledger().add({"kind": "constraint", "text": "t",
                          "cite": {"file": "a.pdf", "page": 1, "quote": "one"}})

    def test_same_thing_replaces(self):
        ledger = Ledger()
        cite = {"file": "a.pdf", "page": 1, "quote": "one two"}
        first = ledger.add({"kind": "value", "name": "x", "value": 1, "cite": cite})
        again = ledger.add({"kind": "value", "name": "x", "value": 2, "cite": cite})
        self.assertEqual(first.id, again.id)
        self.assertEqual(len(ledger.rows), 1)
        self.assertEqual(Ledger.loads(ledger.dumps()).rows[0].data["value"], 2)


class Budgets(unittest.TestCase):
    def test_reserves_before_the_call(self):
        budget = Budget(100_000, lambda: None)
        self.assertEqual(budget.admit(), "ok")
        budget.record(Usage(input=10, cache_read=70_000, cache_write=1_000, output=2_000))
        self.assertEqual(budget.admit(), "stop")  # the next call would not fit
        self.assertEqual(budget.spent.total, 73_010)

    def test_time_runs_out(self):
        left = [3600.0]
        budget = Budget(10**9, lambda: left[0])
        self.assertEqual(budget.admit(), "ok")
        left[0] = 500.0
        self.assertEqual(budget.admit(), "wrap_up")
        left[0] = 100.0
        self.assertEqual(budget.admit(), "stop")


class Fixture:
    """A harness wired to a copy of the example task, without a model."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="evidence-ledger-test-")
        self.workdir = os.path.join(self.dir, "app")
        shutil.copytree(os.path.join(MOCK, "task", "files"), self.workdir)
        self.config = Config(driver="mock", scratch=os.path.join(self.dir, "scratch"),
                             mock_script=os.path.join(MOCK, "script.json"))
        self.task = LocalIO(self.workdir)
        self.ledger = Ledger()
        self.index = PageIndex(self.task)
        self.index.add_virtual("@task", ["Deliver output/x.csv. It shall list totals."])
        self.gate = Gate(3, 1)
        self.budget = Budget(10**8, self.task.time_left)
        self.journal = Journal({})
        self.tools = ToolHost(self.task, self.ledger, self.index, self.gate, self.budget,
                              self.journal, self.config)
        # the fixture's statement names a file no test writes; the tests of the other
        # gates start past that question, and its own test asks it again
        self.tools._named_asked = True

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


LIMIT = {"kind": "value", "name": "limits.vd", "value": 3, "unit": "%",
         "cite": {"file": VD_FILE, "page": 12,
                  "quote": "The voltage drop of each feeder at design load current shall"
                           " not exceed 3 %"}}


@unittest.skipUnless(HAS_EXAMPLE, "the example task is not beside the harness")
class Rules(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def test_a_quote_must_be_on_the_cited_page(self):
        wrong_page = {**LIMIT, "cite": {**LIMIT["cite"], "page": 11}}
        text, _ = run(self.f.tools.call("ledger_add", {"rows": [wrong_page]}))
        self.assertIn("rejected 1", text)
        self.assertIn("is on page 12", text)
        self.assertEqual(len(self.f.ledger.rows), 0)
        text, _ = run(self.f.tools.call("ledger_add", {"rows": [LIMIT]}))
        self.assertIn("added 1", text)

    def test_a_quote_must_contain_the_value(self):
        wrong_value = {**LIMIT, "value": 5}
        text, _ = run(self.f.tools.call("ledger_add", {"rows": [wrong_value]}))
        self.assertIn("do not contain the value 5", text)

    def test_a_drawing_value_counts_after_two_equal_readings(self):
        row = {"kind": "value", "entity": "circuit:C-12", "name": "length", "value": 460,
               "unit": "m", "origin": "drawing",
               "cite": {"file": "drawings/E-101-single-line-diagram.pdf", "page": 1,
                        "quote": "C-12 MSB-1 to P-4 L = 460 m"}}
        run(self.f.tools.call("ledger_add", {"rows": [row]}))
        self.assertFalse(self.f.ledger.rows[0].data["second_look"])
        report = run(Checker(self.f.ledger, self.f.index, self.f.task).run())
        self.assertTrue(any(f.key.startswith("look:") for f in report.blocking))
        text, _ = run(self.f.tools.call("ledger_add", {"rows": [row]}))
        self.assertIn("confirmed 1", text)
        self.assertTrue(self.f.ledger.rows[0].data["second_look"])

    def test_a_pattern_copies_lines_into_rows_and_cites_each_line(self):
        text, ok = run(self.f.tools.call("ledger_extract", {
            "file": "schedules/LS-02-load-schedule-MSB-1-part-2.pdf", "pages": "2",
            "pattern": r"^(?P<c>C-\d+) .+? (?P<load>\d+) A (?P<pf>\d\.\d+)$",
            "entity": "circuit:{c}", "values": {"load": {"unit": "A"}, "pf": {}}}))
        self.assertTrue(ok, text)
        self.assertIn("matched 6 line(s)", text)
        row = next(r for r in self.f.ledger.rows
                   if r.data.get("entity") == "circuit:C-12" and r.data["name"] == "load")
        self.assertEqual((row.data["value"], row.data["unit"], row.cite.page), (88, "A", 2))
        self.assertIn("C-12 Intake pump P-4 88 A", row.cite.quote)
        text, ok = run(self.f.tools.call("ledger_extract", {
            "file": "standards/ES-203-conductor-data.pdf", "pages": "3",
            "pattern": r"^(?P<size>\d+) (?P<r>\d*\.\d+)$",
            "table": {"name": "cable.r", "key": "size", "value": "r",
                      "key_unit": "mm2", "unit": "ohm/km"}}))
        self.assertTrue(ok, text)
        table = self.f.ledger.of("table")[0]
        self.assertEqual(len(table.data["rows"]), 10)
        self.assertEqual(table.data["rows"]["120"], 0.153)
        # a long table is handed over by name, with its rows left in the file
        brief = self.f.ledger.render(table_rows_max=8, file="x/ledger.json")
        self.assertIn("10 rows in x/ledger.json -> tables['cable.r']", brief)
        self.assertNotIn("240: 0.0754", brief)
        text, ok = run(self.f.tools.call("ledger_extract", {
            "file": "standards/ES-203-conductor-data.pdf", "pages": "3",
            "pattern": r"^nothing like this$", "values": {"x": {}}}))
        self.assertFalse(ok)
        self.assertIn("matched no line", text)

    def test_the_register_is_written_from_the_ledger_by_code(self):
        rows = [{**LIMIT, "name": "system.frequency_note", "document": "ES-201",
                 "clause": "10.3 note"},
                {"kind": "constraint", "hard": True, "text": "Drop shall not exceed 3 %",
                 "document": "ES-201", "clause": "10.3", "value": "3 %",
                 "binds": "each feeder", "cite": LIMIT["cite"]},
                {"kind": "constraint", "hard": False, "text": "Prefer the cheapest",
                 "cite": {"file": "@task", "page": 1, "quote": "It shall list totals"}}]
        self.f.tools.role = "solver"
        run(self.f.tools.call("ledger_add", {"rows": rows}))
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "hard_only": True,
            "columns": {"Document": "document", "Clause": "clause", "Value": "value",
                        "Items": "binds", "Requirement": "text"}}))
        self.assertTrue(ok, text)
        self.assertIn("wrote 2 rows", text)
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), [
                "Document,Clause,Value,Items,Requirement",
                # the file name rides along, and the limit is a bare number
                "ES-201 [ES-201-voltage-drop.pdf],10.3,3,each feeder,"
                "Drop shall not exceed 3 %",
                # a value a document fixes is listed as a requirement too
                "ES-201 [ES-201-voltage-drop.pdf],10.3 note,3,,system frequency note"])
        # a page that was only looked up to verify a quote was not read by anyone
        self.assertEqual(self.f.index.unopened().get("standards/ES-201-voltage-drop.pdf"),
                         list(range(1, 15)))
        run(self.f.tools.call("read_page", {"file": "standards/ES-201-voltage-drop.pdf",
                                            "pages": "10-14"}))
        self.assertEqual(self.f.index.unopened().get("standards/ES-201-voltage-drop.pdf"),
                         list(range(1, 10)))

    def test_the_clause_is_read_off_the_page_not_taken_from_the_model(self):
        # the model wrote a page number where the clause belongs
        row = {"kind": "constraint", "hard": True, "text": "Drop shall not exceed 3 %",
               "clause": "p.12", "value": "3 %", "cite": LIMIT["cite"]}
        self.f.tools.role = "solver"
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [row]}))
        self.assertTrue(ok, text)
        stored = self.f.ledger.of("constraint")[0].data
        self.assertEqual((stored["at"], stored["clause"]), ("10.3", ""))
        # two sources in one row are sent back: the register has one per row
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [
            {**row, "text": "Another", "document": "ES-201; ES-202", "clause": "10.3"}]}))
        self.assertIn("names more than one source", text)
        self.assertEqual(len(self.f.ledger.of("constraint")), 1)

    def test_a_clause_the_model_names_is_kept_when_the_page_prints_it(self):
        os.makedirs(os.path.join(self.f.workdir, "specs"), exist_ok=True)
        with open(os.path.join(self.f.workdir, "specs", "mix.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# Mix requirements\n4.2 Durability\n"
                         "Concrete exposed to sulfates shall follow the limits below.\n"
                         "Exposure S1: water-cement ratio 0.50 at most (Eq. 5-13).\n"
                         "Exposure S2: water-cement ratio 0.45 at most.\n"
                         "Exposure S3: water-cement ratio 0.40 at most.\n")
        def row(clause, limit):
            return {"kind": "constraint", "hard": True, "clause": clause,
                    "text": f"Ratio at most {limit}", "value": limit,
                    "cite": {"file": "specs/mix.md", "page": 1,
                             "quote": f"water-cement ratio {limit} at most"}}
        self.f.tools.role = "solver"
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [
            row("Eq. 5-13", "0.50"),               # printed on the page: kept
            row("Table 9-9", "0.45"),              # not in the document: code's clause
            row("ACI 318-19 26.4.2.2", "0.40")]})) # another document's clause: code's
        self.assertTrue(ok, text)
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "columns": {"Clause": "clause", "Value": "value"}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[:4], [
                "Clause,Value", "Eq. 5-13,0.50", "4.2 Durability,0.45",
                "4.2 Durability,0.40"])

    def test_the_register_shows_the_values_the_design_applied(self):
        os.makedirs(os.path.join(self.f.workdir, "specs"), exist_ok=True)
        with open(os.path.join(self.f.workdir, "specs", "basis.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# Design basis\n3.1 System\n"
                         "Select the lateral system from Table 3 and use its coefficients.\n"
                         "3.2 Period\nThe period shall be computed by the method of 3.2.\n"
                         "3.3 Drift\nDrift shall not exceed 0.020 of the storey height.\n")
        with open(os.path.join(self.f.workdir, "specs", "asbuilt.csv"), "w",
                  encoding="utf-8") as handle:
            handle.write("wall,opening,width_ft\nS,D-3,15.5\nN,D-4,14.0\n")
        def row(text, quote, **more):
            return {"kind": "constraint", "hard": True, "text": text, **more,
                    "cite": {"file": "specs/basis.md", "page": 1, "quote": quote}}
        self.f.tools.role = "solver"
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [
            row("Drift limit", "Drift shall not exceed 0.020", value="0.020"),
            row("System from Table 3", "Select the lateral system from Table 3"),
            row("Period by the method", "The period shall be computed"),
            {"kind": "value", "name": "width", "entity": "opening:S/D-3", "value": 15.5,
             "unit": "ft", "cite": {"file": "specs/asbuilt.csv", "page": 1,
                                    "quote": "S,D-3,15.5"}}]}))
        self.assertTrue(ok, text)
        ids = {r.data.get("text") or r.data.get("name"): r.id for r in self.f.ledger.rows}
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "numbers": "all", "max_rows": 3,
            "columns": {"Clause": "clause", "Value": "value_with_unit"},
            "first": [ids["Period by the method"], ids["width"]],
            "applied": {ids["System from Table 3"]: "R = 4, Cd = 4",
                        ids["Period by the method"]: "Ta = 0.243 s",
                        ids["width"]: "as built"}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), [
                "Clause,Value",
                # named first, in that order; an entity's value is written when named
                "3.2 Period,Ta = 0.243 s",
                "S / D-3,15.5 ft; as built",
                # then the rows the design gave a value to; the rest fell to max_rows
                '3.1 System,"R = 4, Cd = 4"'])
        self.assertIn("1 rows beyond max_rows", text)
        # a value given once stays: a later export that leaves it out keeps it
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "numbers": "all", "max_rows": 3,
            "columns": {"Clause": "clause", "Value": "value_with_unit"}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[1], "3.2 Period,Ta = 0.243 s")
        self.assertIn("rows carry a value you gave", text)
        # under the strict reading only what the document prints is kept of them
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register3.csv",
            "columns": {"Clause": "clause", "Value": "value_with_unit"},
            "first": [ids["Drift limit"]],
            "applied": {ids["Drift limit"]: "0.020 limit; 0.0137 computed"}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register3.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[1], "3.3 Drift,0.020 limit")
        # the solver words what a row applies to; document and clause stay code's
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register2.csv", "max_rows": 1,
            "columns": {"Clause": "clause", "Applies": "binds", "Requirement": "text"},
            "cells": {ids["Drift limit"]: {"binds": "all storeys", "clause": "9.9"}}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register2.csv"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[1],
                             "3.3 Drift,all storeys,Drift limit")

    def test_finishing_hands_back_files_the_task_names_and_nobody_wrote(self):
        self.f.index.add_virtual("@task", [
            "Deliver output/x.csv and output/summary.md. Use standards/ES-201-voltage-drop.pdf."])
        self.f.tools.role = "solver"
        self.f.tools._named_asked = False
        text, ok = run(self.f.tools.call("finish", {
            "summary": "The schedule is in output/x.csv with every total."}))
        self.assertIn("NOT YET. The task statement names these files", text)
        # the input exists and is not asked for; the two outputs do not exist yet
        self.assertIn("- summary.md", text)
        self.assertIn("- x.csv", text)
        self.assertNotIn("ES-201", text)
        # only once
        text, ok = run(self.f.tools.call("finish", {
            "summary": "The schedule is in output/x.csv with every total."}))
        self.assertNotIn("The task statement names these files", text)

    def test_finishing_asks_once_for_register_rows_without_a_value(self):
        self.f.tools.role = "solver"
        self.f.tools._register_empty = ["C01", "C02", "C03"]
        text, ok = run(self.f.tools.call("finish", {
            "summary": "The schedule is in output/x.csv with every total."}))
        self.assertIn("NOT YET. The register you exported", text)
        self.assertIn("C01–C03", text)
        # only once: the next finish goes to the checker as usual
        text, ok = run(self.f.tools.call("finish", {
            "summary": "The schedule is in output/x.csv with every total."}))
        self.assertNotIn("The register you exported", text)

    def test_clauses_nobody_recorded_are_listed_by_code(self):
        self.f.tools.role = "reader"
        run(self.f.tools.call("ledger_add", {"rows": [
            {"kind": "constraint", "hard": True, "text": "Drop shall not exceed 3 %",
             "value": "3 %", "cite": LIMIT["cite"]},
            # a document is listed in full once the reading session applied it twice
            {"kind": "constraint", "hard": True, "text": "Start-up drop is limited too",
             "value": "see clause", "cite": {"file": VD_FILE, "page": 11, "quote": "5 %"}},
            {"kind": "constraint", "hard": False, "text": "Only listed sizes are used",
             "cite": {"file": "standards/ES-203-conductor-data.pdf", "page": 2,
                      "quote": "Only the conductor sizes listed"}},
            {"kind": "constraint", "hard": False, "text": "Sizes come from Table 1",
             "cite": {"file": "standards/ES-203-conductor-data.pdf", "page": 2,
                      "quote": "conductor sizes listed in Table"}},
            {"kind": "document", "file": "standards/ES-203-conductor-data.pdf",
             "status": "superseded", "why": "example"}]}))
        for name in ("ES-201-voltage-drop", "ES-203-conductor-data"):
            run(self.f.tools.call("read_page", {"file": f"standards/{name}.pdf", "page": 2}))
        self.assertGreater(run(self.f.tools.inventory()), 0)
        listed = {(r.data["file"], r.data["clause"]) for r in self.f.ledger.of("clause")}
        self.assertIn((VD_FILE, "10.2"), listed)
        self.assertFalse(any("ES-203" in f for f, _ in listed))  # not in force
        # 10.3 has a row carrying its 3 %; 10.2 has a row that carries no number,
        # so the clause is handed back for the 5 % it states
        open_list = self.f.tools.uncovered()
        self.assertNotIn("p.12 10.3", open_list)
        self.assertIn("p.11 10.2 [a row covers this clause, but none carries 5 %]",
                      open_list)
        self.f.tools.role = "solver"
        skip = next(r.id for r in self.f.ledger.of("clause") if r.data["clause"] == "10.5")
        run(self.f.tools.call("ledger_clauses", {"skip": [skip]}))
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv",
            "columns": {"Document": "document", "Clause": "clause", "Value": "value",
                        "Unit": "unit"}}))
        self.assertTrue(ok, text)
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        # no limit was given with the requirement: the quoted words state it
        self.assertIn("ES-201-voltage-drop.pdf,10.3,3,%", lines)
        # a clause row points at its clause; it carries no number of its own
        self.assertIn("ES-201-voltage-drop.pdf,10.2,,", lines)
        self.assertFalse(any(",10.5," in line for line in lines))
        # a row that sits under no numbered clause is left out and named
        self.f.tools.role = "reader"
        run(self.f.tools.call("ledger_add", {"rows": [
            {"kind": "constraint", "hard": True, "text": "It shall list totals",
             "cite": {"file": "@task", "page": 1, "quote": "It shall list totals"}}]}))
        self.f.tools.role = "solver"
        text, ok = run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "columns": {"Clause": "clause"}}))
        self.assertIn("left out 1 row(s) that sit under no numbered clause", text)
        # where only a row's source can count against it, the stated number rides along
        run(self.f.tools.call("ledger_export", {
            "path": "output/register.csv", "numbers": "all",
            "columns": {"Document": "document", "Clause": "clause", "Value": "value",
                        "Unit": "unit", "Both": "value_with_unit"}}))
        with open(os.path.join(self.f.workdir, "output", "register.csv"),
                  encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertIn("ES-201-voltage-drop.pdf,10.2,5,%,5 % (0.05)", lines)

    def test_a_drawing_is_shown_as_a_picture_and_read_twice(self):
        from PIL import Image, ImageDraw
        sheet = Image.new("RGB", (2400, 1600), "white")
        ImageDraw.Draw(sheet).text((1200, 800), "L = 460 m", fill="black")
        os.makedirs(os.path.join(self.f.workdir, "drawings"), exist_ok=True)
        sheet.save(os.path.join(self.f.workdir, "drawings", "plan.png"))
        text, ok = run(self.f.tools.call("view_image", {"file": "drawings/plan.png"}))
        self.assertTrue(ok, text)
        self.assertIn("sheet 2400 x 1600 px; showing the whole sheet at 0.65x", text)
        self.assertEqual(self.f.tools.images[0]["mimeType"], "image/png")
        text, ok = run(self.f.tools.call("view_image", {
            "file": "drawings/plan.png", "region": [0.4, 0.4, 0.6, 0.6], "grid": True}))
        self.assertIn("showing x 960-1440, y 640-960 at 3.00x", text)
        # a PDF page is drawn the same way
        text, ok = run(self.f.tools.call("view_image", {"file": VD_FILE, "page": 12}))
        self.assertTrue(ok, text)
        # what is read off a picture cannot be matched by code: it is read twice
        row = {"kind": "value", "entity": "circuit:C-12", "name": "length", "value": 460,
               "unit": "m", "cite": {"file": "drawings/plan.png", "page": 1,
                                     "quote": "L = 460 m"}}
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [row]}))
        self.assertIn("needs \"origin\":\"drawing\"", text)
        row["origin"] = "drawing"
        run(self.f.tools.call("ledger_add", {"rows": [row]}))
        text, ok = run(self.f.tools.call("ledger_add", {"rows": [row]}))
        self.assertIn("confirmed 1 drawing readings", text)
        report = run(self.f.tools.run_checker("test"))
        self.assertEqual(report.citations, (0, 0))   # nothing code could match

    def test_a_conversation_is_not_closed_before_it_produced_anything(self):
        tools, limit = self.f.tools, self.f.config.solve_context_limit
        tools.role = "solver"
        # still finding its feet: past the limit, but nothing written or checked yet
        self.f.budget.last_context = limit + 1000
        text, _ = run(tools.call("ledger_view", {"kind": "note"}))
        self.assertNotIn("[context]", text)
        # after it produced something, the same length closes it
        run(tools.call("check", {}))
        self.f.budget.last_context = limit + 1000
        text, _ = run(tools.call("ledger_view", {"kind": "note"}))
        self.assertIn("[context]", text)
        # the last conversation a stage may open is never closed for length
        tools.rollover, tools.can_roll = False, False
        self.f.budget.last_context = 3 * limit
        text, _ = run(tools.call("ledger_view", {"kind": "note"}))
        self.assertNotIn("[context]", text)

    def test_finishing_hands_back_the_files_nobody_opened(self):
        self.f.config.direct = True
        tools = self.f.tools
        tools.role = "direct"
        run(tools.call("list_files", {}))
        run(tools.call("read_page", {"file": VD_FILE, "page": 12}))
        run(tools.call("bash", {"command": "head -2 schedules/LS-01-load-schedule-MSB-1-part-1.pdf"}))
        text, ok = run(tools.call("finish", {"summary": "The schedule is written and checked."}))
        self.assertIn("NOT YET. These files of the record were never opened", text)
        self.assertNotIn("ES-201-voltage-drop.pdf", text)                  # read with a tool
        self.assertNotIn("LS-01-load-schedule-MSB-1-part-1.pdf", text)     # named in a command
        self.assertIn("standards/ES-203-conductor-data.pdf", text)
        self.assertFalse(tools.finished)
        # it is said once: the second finish is accepted
        text, ok = run(tools.call("finish", {"summary": "The schedule is written and checked."}))
        self.assertIn("ACCEPTED", text)

    def test_a_registered_script_is_run_by_the_checker(self):
        rows = [LIMIT,
                {"kind": "constraint", "hard": True, "text": "The roof shall not leak",
                 "cite": {"file": "@task", "page": 1, "quote": "It shall list totals"}},
                {"kind": "deliverable", "path": "output/x.csv", "description": "x"}]
        self.f.tools.role = "tester"
        run(self.f.tools.call("ledger_add", {"rows": rows}))
        run(self.f.task.write_file("output/x.csv", "a\n1\n"))
        text, ok = run(self.f.tools.call("check_script", {
            "constraint": "C01", "command": "echo 'bay 3: 12 mm gap, limit 0'; exit 1"}))
        self.assertTrue(ok, text)
        report = run(Checker(self.f.ledger, self.f.index, self.f.task).run())
        self.assertEqual([f.cls for f in report.blocking], ["violated"])
        self.assertIn("bay 3: 12 mm gap", report.blocking[0].message)
        run(self.f.tools.call("check_script", {"constraint": "C01", "command": "true"}))
        report = run(Checker(self.f.ledger, self.f.index, self.f.task).run())
        self.assertTrue(report.passed)
        self.assertEqual(report.hard, (1, 1))

    def test_long_output_goes_to_a_file(self):
        text, _ = run(self.f.tools.call("bash", {"command": "seq 1 5000"}))
        self.assertLess(len(text), self.f.config.output_chars + 400)
        self.assertIn("characters left out", text)
        self.assertTrue(os.path.exists(os.path.join(self.f.config.scratch, "out",
                                                    "0001.txt")))

    def test_unit_mistake_is_a_unit_failure(self):
        rows = [
            LIMIT,
            {"kind": "value", "entity": "circuit:C-12", "name": "load", "value": 88,
             "unit": "A", "cite": {
                 "file": "schedules/LS-02-load-schedule-MSB-1-part-2.pdf", "page": 2,
                 "quote": "C-12 Intake pump P-4 88 A"}},
            {"kind": "constraint", "hard": True, "scope": "circuit",
             "text": "nonsense on purpose", "expr": "load <= limits.vd",
             "cite": LIMIT["cite"]},
            {"kind": "deliverable", "path": "output/x.csv", "description": "x"}]
        run(self.f.tools.call("ledger_add", {"rows": rows}))
        run(self.f.task.write_file("output/x.csv", "a\n1\n"))
        report = run(Checker(self.f.ledger, self.f.index, self.f.task).run())
        self.assertEqual([f.cls for f in report.blocking], ["unit"])

    def test_one_row_per_sheet_and_keys_of_several_columns(self):
        import openpyxl
        book = openpyxl.Workbook()
        walls = book.active
        walls.title = "Walls"
        walls.append(["scenario", "line", "drop_pct"])
        walls.append(["W1", "A", 2.5])
        walls.append(["W2", "A", 3.6])
        book.create_sheet("Cost").append(["total"])
        path = os.path.join(self.f.workdir, "output", "book.xlsx")
        os.makedirs(os.path.dirname(path))
        book.save(path)
        rows = [
            LIMIT,
            {"kind": "constraint", "hard": True, "scope": "wall", "text": "drop limit",
             "expr": "drop <= limits.vd", "cite": LIMIT["cite"]},
            {"kind": "deliverable", "path": "output/book.xlsx#Walls", "description": "walls",
             "binding": {"entity": "wall", "key": "scenario+line", "columns": {
                 "drop_pct": {"name": "drop", "unit": "%", "role": "design"}}}},
            {"kind": "deliverable", "path": "output/book.xlsx#Cost", "description": "cost"},
            {"kind": "deliverable", "path": "output/book.xlsx#Missing", "description": "x"}]
        text, _ = run(self.f.tools.call("ledger_add", {"rows": rows}))
        self.assertIn("3 deliverables", text)
        report = run(Checker(self.f.ledger, self.f.index, self.f.task).run())
        self.assertEqual(report.render().count("\n- ["), 2)  # one line per kind of failure
        messages = sorted(f.message for f in report.blocking)
        self.assertEqual(len(messages), 2, messages)
        self.assertIn("wall:W2+A: drop = 3.6 %, required <= 3 %", messages[0])
        self.assertIn("has no sheet 'Missing'", messages[1])

    def test_finish_is_refused_then_restarts_after_three_failures(self):
        rows = [LIMIT,
                {"kind": "constraint", "hard": True, "text": "It shall list totals",
                 "cite": {"file": "@task", "page": 1, "quote": "It shall list totals"}},
                {"kind": "deliverable", "path": "output/x.csv", "description": "x"}]
        self.f.tools.role = "solver"
        run(self.f.tools.call("ledger_add", {"rows": rows}))
        summary = {"summary": "wrote the schedule to output/x.csv with totals"}
        for _ in range(5):  # checking while the work is unfinished is not being stuck
            text, _ok = run(self.f.tools.call("check", {}))
            self.assertIn("FAIL", text)
        self.assertFalse(self.f.tools.restart)
        for attempt in range(1, 4):
            text, _ = run(self.f.tools.call("finish", summary))
            self.assertIn("NOT FINISHED", text)
            self.assertEqual(self.f.tools.restart, attempt == 3)
        self.assertFalse(self.f.tools.finished)
        self.assertIn("RESTART", text)


@unittest.skipUnless(HAS_EXAMPLE, "the example task is not beside the harness")
class ExampleRun(unittest.TestCase):
    def test_the_example_runs_from_reading_to_an_accepted_finish(self):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        with open(os.path.join(MOCK, "task", "instruction.md"), encoding="utf-8") as handle:
            instruction = handle.read().strip()
        record = os.path.join(fixture.dir, "record.json")
        config = Config(driver="mock", scratch=fixture.config.scratch,
                        mock_script=fixture.config.mock_script, record_path=record)
        harness = Run(config, LocalIO(fixture.workdir, 3600), instruction)
        final = run(harness.go())
        self.assertEqual(harness.status, "passed")
        self.assertIn("Verification by code", final)
        with open(record, encoding="utf-8") as handle:
            data = json.load(handle)
        checks = [e["report"] for e in data["events"] if e["type"] == "check"]
        # the checking session runs the checker once before any deliverable exists
        self.assertEqual(checks[0]["deliverables"][0], 0)
        first = next(c for c in checks if c["deliverables"][0] == 2)
        self.assertFalse(first["passed"])
        self.assertEqual([f["cls"] for f in first["findings"]], ["violated"])
        self.assertIn("circuit:C-12", first["findings"][0]["message"])
        self.assertEqual([e["role"] for e in data["events"] if e["type"] == "session_start"],
                         ["triage", "reader", "reader", "reader", "tester", "solver"])  # read, sweep, check, solve
        self.assertTrue(checks[-1]["passed"])
        roles = data["totals"]["roles"]
        # the solving session starts from the ledger, not from what was read
        first_solve = next(e for e in data["events"]
                           if e["type"] == "model_call" and e["role"] == "solver")
        self.assertLess(first_solve["context"], roles["reader"]["peak_context"] * 0.6)
        with open(os.path.join(fixture.workdir, "output", "cable_schedule.csv"),
                  encoding="utf-8") as handle:
            self.assertIn("C-12,88,460,120", handle.read())


@unittest.skipUnless(HAS_EXAMPLE, "the example task is not beside the harness")
class ReadingInShortConversations(unittest.TestCase):
    def _run(self, limit):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        with open(os.path.join(MOCK, "task", "instruction.md"), encoding="utf-8") as handle:
            instruction = handle.read().strip()
        config = Config(driver="mock", scratch=fixture.config.scratch,
                        mock_script=fixture.config.mock_script, read_context_limit=limit,
                        record_path=os.path.join(fixture.dir, "record.json"))
        harness = Run(config, LocalIO(fixture.workdir, 3600), instruction)
        run(harness.go())
        with open(config.record_path, encoding="utf-8") as handle:
            return harness, json.load(handle)

    def test_solving_hands_over_and_still_passes(self):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        with open(os.path.join(MOCK, "task", "instruction.md"), encoding="utf-8") as handle:
            instruction = handle.read().strip()
        config = Config(driver="mock", scratch=fixture.config.scratch,
                        mock_script=fixture.config.mock_script, solve_context_limit=7000,
                        record_path=os.path.join(fixture.dir, "record.json"))
        harness = Run(config, LocalIO(fixture.workdir, 3600), instruction)
        run(harness.go())
        self.assertEqual(harness.status, "passed")
        with open(config.record_path, encoding="utf-8") as handle:
            events = json.load(handle)["events"]
        ends = [e["reason"] for e in events if e["type"] == "session_end" and e["role"] == "solver"]
        self.assertIn("handover", ends)
        self.assertEqual(ends[-1], "finished")
        self.assertEqual(harness.gate.restarts, 0)

    def test_reading_hands_over_and_still_ends_with_the_same_ledger(self):
        whole, record_whole = self._run(0)
        parts, record_parts = self._run(6000)
        self.assertEqual(parts.status, "passed")
        self.assertEqual(parts.ledger.stats(), whole.ledger.stats())
        starts = [e for e in record_parts["events"]
                  if e["type"] == "session_start" and e["role"] == "reader"]
        self.assertGreater(len(starts), 1)
        self.assertLess(record_parts["totals"]["roles"]["reader"]["peak_context"],
                        record_whole["totals"]["roles"]["reader"]["peak_context"])


@unittest.skipUnless(HAS_EXAMPLE, "the example task is not beside the harness")
class AskBeforeSpendingMore(unittest.TestCase):
    def _run(self, answer):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        with open(os.path.join(MOCK, "task", "instruction.md"), encoding="utf-8") as handle:
            instruction = handle.read().strip()
        ask_dir = os.path.join(fixture.dir, "ask")
        config = Config(driver="mock", scratch=fixture.config.scratch,
                        mock_script=fixture.config.mock_script, token_cap=30_000,
                        budget_ask=ask_dir, pause_grace_sec=0,
                        record_path=os.path.join(fixture.dir, "record.json"))
        harness = Run(config, LocalIO(fixture.workdir, 3600), instruction)
        requests = []

        async def operator():
            request = os.path.join(ask_dir, "budget-request.json")
            while True:
                if os.path.exists(request):
                    with open(request, encoding="utf-8") as handle:
                        requests.append(json.load(handle))
                    with open(os.path.join(ask_dir, "budget-answer.json"), "w",
                              encoding="utf-8") as handle:
                        json.dump(answer, handle)
                    while os.path.exists(request):
                        await asyncio.sleep(0.05)
                await asyncio.sleep(0.05)

        async def both():
            watcher = asyncio.create_task(operator())
            try:
                return await harness.go()
            finally:
                watcher.cancel()

        run(both())
        with open(config.record_path, encoding="utf-8") as handle:
            return harness, requests, json.load(handle)

    def test_it_pauses_at_the_cap_and_goes_on_when_told_to(self):
        harness, requests, record = self._run({"add": 10_000_000})
        self.assertEqual(len(requests), 1)
        self.assertLessEqual(requests[0]["spent_tokens"], 30_000)
        self.assertEqual(harness.status, "passed")
        verdicts = [e["verdict"] for e in record["events"] if e["type"] == "budget"]
        self.assertEqual(verdicts, ["pause", "resume"])
        self.assertGreater(record["totals"]["total"], 90_000)

    def test_it_wraps_up_when_told_to_stop(self):
        harness, requests, record = self._run({"stop": True})
        self.assertEqual(len(requests), 1)
        self.assertNotEqual(harness.status, "passed")
        verdicts = [e["verdict"] for e in record["events"] if e["type"] == "budget"]
        self.assertEqual(verdicts[:2], ["pause", "wrap_up"])
        self.assertLess(record["totals"]["total"], 80_000)


if __name__ == "__main__":
    unittest.main()
