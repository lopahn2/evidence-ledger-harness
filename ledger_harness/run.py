"""One task from the first message to the final one.

    read  ->  ledger  ->  write checks  ->  solve  ->  check  ->  finish

The reading session's conversation is thrown away; only the ledger crosses over.
The solving session ends when the gate lets it, when the gate asks for a fresh
conversation, or when the budget says stop.
"""

from __future__ import annotations

import asyncio
import itertools
import traceback
from typing import Any

from . import drivers, prompts
from .ask import Asker
from .budget import Budget
from .config import Config
from .gate import Gate
from .journal import Journal
from .ledger import Ledger, brief
from .pages import PageIndex
from .taskio import TaskIO, relative
from .tools import ToolHost


class Run:
    def __init__(self, config: Config, task: TaskIO, instruction: str,
                 mcp_factory: Any = None, clock: Any = None, session: Any = None):
        self.config, self.task, self.instruction = config, task, instruction
        self.session = session
        self.ledger = Ledger()
        self.index = PageIndex(task)
        self.index.add_virtual("@task", [instruction])
        self.gate = Gate(config.same_check_limit, config.max_restarts)
        self.budget = Budget(config.token_cap, task.time_left,
                             ask=bool(config.budget_ask))
        self.journal = Journal(
            {"driver": config.driver, "model": config.model,
             "read_effort": config.read_effort, "solve_effort": config.solve_effort,
             "two_sessions": config.two_sessions, "use_checker": config.use_checker,
             "plain": config.plain, "direct": config.direct,
             "workdir": task.workdir, "instruction": instruction,
             "usage": ("estimated from character counts (example responses)"
                       if config.driver == "mock" else "reported by the model API")},
            config.weights, clock, task.log)
        self.tools = ToolHost(task, self.ledger, self.index, self.gate, self.budget,
                              self.journal, config, mcp_factory)
        self.asker = (Asker(config.budget_ask, self.budget, self.journal, task)
                      if config.budget_ask else None)
        self.tools.asker = self.asker
        self.context = drivers.Context(config, task, self.tools, self.budget,
                                       self.journal)
        self.status = "running"

    async def go(self) -> str:
        driver = drivers.make(self.context)
        try:
            if (not self.config.plain and not self.config.direct and self.config.route
                    and await self._triage(driver) == "prose"):
                # the tools read the same object: the gate behaves as in direct mode
                self.config.direct = True
            if self.config.plain or self.config.direct:
                await self._plain(driver)
            else:
                if self.config.two_sessions:
                    await self._read(driver)
                    if self.config.stop_after == "read":
                        # development only: measure what the reading session found
                        # (the ledger is in the record) without paying for the rest
                        self.status = "stopped after reading (development run)"
                    elif self.config.use_tester and self.config.use_checker:
                        await self._test(driver)
                if self.config.stop_after != "read":
                    await self._solve(driver)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Whatever happened, the deliverables already written are graded, so
            # the run still ends with a message that says where things stand.
            self.status = f"error: {type(exc).__name__}: {exc}"
            self.journal.note("harness error", detail=traceback.format_exc()[-2000:])
            await self.task.log(f"harness error: {type(exc).__name__}: {exc}"[:2000])
        finally:
            await driver.close()
        final = self._final_message()
        if self.session is not None:
            self.session.final_message = final
        await self._write_record(final)
        return final

    # --- the two sessions ------------------------------------------------

    def _mcp_names(self) -> list[str]:
        return [str(s.get("name")) for s in self.task.mcp_servers]

    async def _converse(self, driver: drivers.Driver, role: str, system: str,
                        prompt: str, effort: str, handle: Any = None):
        """Runs a conversation, and when it pauses on the budget, waits and resumes it."""
        result = await driver.run(role, system, prompt, effort, handle)
        waits = 0
        while result.reason == "limited" and waits < 72:
            # the provider says "later" (a usage or rate limit): wait and carry on
            left = self.task.time_left()
            if left is not None and left < 1500:
                break
            waits += 1
            await self.journal.budget("waiting_for_limit", self.budget.state())
            await asyncio.sleep(300)
            result = await driver.run(role, system,
                                      prompts.RESUME if result.handle else prompt,
                                      effort, result.handle or handle)
        while result.reason == "paused":
            decision = "stop" if self.asker is None else await self.asker.wait(role, None)
            self.tools.paused = False
            if decision == "continue":
                follow = prompts.RESUME
            else:
                self.tools.wrapping = True
                self.budget.grace()
                follow = prompts.WRAP_UP.get(role, prompts.WRAP_UP["reader"])
            if result.handle is None:
                break
            result = await driver.run(role, system, follow, effort, result.handle)
        return result

    async def _read(self, driver: drivers.Driver) -> None:
        """Reads into the ledger, in as many short conversations as it takes.

        When a reading conversation grows past the context limit it hands over:
        the next one starts from the ledger, the pages already opened, and a note.
        """
        self.tools.role = "reader"
        note, result, unopened, sweeps = "", None, "", 0
        uncovered, clauses_swept = "", False
        self._progress("Reading the project files into the evidence ledger.")
        for part in range(1, max(self.config.max_read_parts, 1) + 1):
            if self.tools.stop:
                break
            if part == 1:
                prompt = prompts.reader_prompt(self.instruction, self.task.workdir,
                                               self._mcp_names())
            else:
                prompt = prompts.reader_continue_prompt(
                    self.instruction, self.task.workdir, self._mcp_names(),
                    brief(self.ledger), note, self.index.coverage(), unopened, uncovered)
            self.tools.rollover = False
            self.budget.new_conversation()
            await self.journal.session_start("reader", self.config.read_effort, part,
                                             len(prompt), True)
            result = await self._converse(driver, "reader", prompts.READER_SYSTEM,
                                          prompt, self.config.read_effort)
            rolled = self.tools.rollover
            await self.journal.session_end("reader",
                                           "handover" if rolled else result.reason)
            note = result.text
            if rolled:
                continue
            # The session says it is done. Code knows which pages nobody opened.
            gaps = self.index.unopened() if sweeps < 2 else {}
            # ... and which files nobody looked into at all: drawings, pictures and
            # mail are not documents with pages, and are passed over most easily.
            whole = [f for f in (await self.tools.untouched() if sweeps < 2 else [])
                     if f not in gaps]
            if gaps or whole:
                sweeps += 1
                uncovered = ""
                unopened = "\n".join(
                    [f"- {key}: p.{', '.join(str(n) for n in pages[:60])}"
                     for key, pages in sorted(gaps.items())[:60]]
                    + [f"- {path}: never opened" for path in whole[:40]])
                continue
            # And which clauses of the documents it applied no row was read from.
            if clauses_swept or self.tools.wrapping:
                break
            clauses_swept, unopened = True, ""
            await self.tools.inventory()
            uncovered = self.tools.uncovered()
            if not uncovered:
                break
        self.tools.rollover = False
        # The session chose what to record. Code lists the clauses it did not.
        listed = await self.tools.inventory()
        if listed:
            self.journal.note(f"inventory: {listed} clauses in force listed by code")
        await self.tools.sync_ledger()
        await self.journal.ledger(self.ledger.stats(), [], [])
        # the reading session's notices do not carry over
        self.tools.wrapping = False

    async def _test(self, driver: drivers.Driver) -> None:
        """Has checks written for the hard requirements before any design exists."""
        def open_rows():
            return [r for r in self.ledger.of("constraint")
                    if r.data["hard"] and not r.data["expr"] and not r.data.get("script")]
        # limits stated in clauses of the applied documents that no row was read from
        limits = self.tools.uncovered(limit=90, limits_only=True)
        if (not open_rows() and not limits) or self.tools.stop:
            return
        self.tools.role = "tester"
        system = prompts.TESTER_SYSTEM.replace("{scratch}", self.config.scratch)
        note, parts = "", 3
        self._progress("Writing the checks the design will have to pass.")
        for part in range(1, parts + 1):
            rows = open_rows()
            listed = "\n".join(
                f"- {r.id}: {r.data['text']}" + (f' <- {r.cite.short()}: "{r.cite.quote}"'
                                                if r.cite else "") for r in rows)
            prompt = prompts.tester_prompt(
                self.instruction, self.task.workdir,
                self.ledger.render(table_rows_max=8, entities_max=30,
                                   file=f"{self.config.scratch}/ledger.json",
                                   clauses_max=0),
                self._mcp_names(), listed, limits if part == 1 else "", note)
            self.tools.rollover, self.tools.produced = False, False
            self.tools.can_roll = part < parts
            self.budget.new_conversation()
            await self.journal.session_start("tester", self.config.solve_effort, part,
                                             len(prompt), True)
            result = await self._converse(driver, "tester", system, prompt,
                                          self.config.solve_effort)
            rolled = self.tools.rollover
            await self.journal.session_end("tester",
                                           "handover" if rolled else result.reason)
            if not rolled or self.tools.stop:
                break
            note = result.text
        self.tools.rollover, self.tools.can_roll = False, True
        self.tools.wrapping = False
        # what failed while there was nothing to check is not a stuck solver
        self.tools.last_report = None

    async def _expects(self) -> str:
        """What the registered checks read and require, for the solving session.

        The checking session writes it down in one file. Without it the solving
        session has to read every check script to learn the shape its
        deliverables must have, and can spend a whole conversation doing that.
        """
        path = f"{self.config.scratch}/checks/EXPECTS.md"
        try:
            text = (await self.task.read_file(path)).decode("utf-8", "replace").strip()
        except Exception:  # pylint: disable=broad-exception-caught
            text = ""
        if text:
            return text[:14000]
        commands = sorted({r.data["script"]["command"] for r in self.ledger.of("constraint")
                           if r.data.get("script")})
        if not commands:
            return ""
        lines = ["(the checking session left no summary; these are its checks)"]
        for command in commands[:40]:
            ids = [r.id for r in self.ledger.of("constraint")
                   if (r.data.get("script") or {}).get("command") == command]
            lines.append(f"- {command[:200]}  (for {', '.join(ids[:12])})")
        return "\n".join(lines)

    async def _triage(self, driver: drivers.Driver) -> str:
        """Asks once whether the product is prose or an artifact. Unsure means artifact."""
        try:
            files = await self.index.files()
        except Exception:  # pylint: disable=broad-exception-caught
            files = []
        listing = "\n".join(f.path for f in files[:120]) or "(none listed)"
        prompt = prompts.triage_prompt(self.instruction, listing)
        self.tools.role = "triage"
        self.budget.new_conversation()
        await self.journal.session_start("triage", "low", 1, len(prompt), True)
        result = await self._converse(driver, "triage", prompts.TRIAGE_SYSTEM, prompt, "low")
        await self.journal.session_end("triage", result.reason)
        word = (result.text or "").strip().lower()
        kind = "prose" if word.startswith("prose") else "artifact"
        self.journal.note(f"route: {kind}" + ("" if word[:8] in ("prose", "artifact")
                                               else f" (answer was '{word[:40]}')"))
        return kind

    async def _plain(self, driver: drivers.Driver) -> None:
        """The baseline: one agent conversation from the task to the deliverables."""
        role = "direct" if self.config.direct else "plain"
        system = prompts.DIRECT_SYSTEM if self.config.direct else prompts.PLAIN_SYSTEM
        self.tools.role = role
        self.tools.rollover, self.tools.can_roll = False, False
        prompt = prompts.plain_prompt(self.instruction, self.task.workdir,
                                      self._mcp_names())
        self.budget.new_conversation()
        await self.journal.session_start(role, self.config.solve_effort, 1,
                                         len(prompt), True)
        self._progress("Working on the task.")
        result = await self._converse(driver, role, system, prompt,
                                      self.config.solve_effort)
        nudges = 0
        while (result.reason in ("end_turn", "error") and not self.tools.finished
               and not self.tools.stop and nudges < self.config.max_nudges
               and result.handle is not None and self.budget.admit() == "ok"):
            nudges += 1
            broke = result.reason == "error"
            self.journal.note("nudge: the session " + (
                "broke off" if broke else "ended without finish"))
            result = await self._converse(
                driver, role, system, prompts.RESUME if broke else prompts.NUDGE,
                self.config.solve_effort, result.handle)
        await self.journal.session_end(role, result.reason)
        self.status = "passed" if self.tools.finished else "stopped without finish"

    async def _solve(self, driver: drivers.Driver) -> None:
        self.tools.role = "solver"
        system = (prompts.SOLVER_SYSTEM if self.config.two_sessions
                  else prompts.SINGLE_SYSTEM).replace("{scratch}", self.config.scratch)
        failures, handover, parts = "", "", 1
        expects = await self._expects()
        for attempt in itertools.count(1):
            if self.tools.stop:
                break
            self.tools.restart = False
            self.tools.rollover, self.tools.produced = False, False
            # the last conversation this stage may open is never closed for length:
            # it must get to the deliverables
            self.tools.can_roll = parts < self.config.max_solve_parts
            ledger_text = self.ledger.render(
                table_rows_max=8, entities_max=30,
                file=f"{self.config.scratch}/ledger.json", clauses_max=260)
            prompt = prompts.solver_prompt(self.instruction, self.task.workdir,
                                           ledger_text, self._mcp_names(), failures,
                                           handover, expects)
            self.budget.new_conversation()
            await self.journal.session_start("solver", self.config.solve_effort,
                                             attempt, len(prompt), True)
            self._progress("Solving from the ledger.")
            result = await self._converse(driver, "solver", system, prompt,
                                          self.config.solve_effort)
            nudges = 0
            while (result.reason in ("end_turn", "error") and not self.tools.finished
                   and not self.tools.stop and not self.tools.rollover
                   and nudges < self.config.max_nudges
                   and result.handle is not None and self.budget.admit() == "ok"):
                nudges += 1
                broke = result.reason == "error"
                self.journal.note("nudge: the session " + (
                    "broke off" if broke else "ended without finish"))
                result = await self._converse(
                    driver, "solver", system, prompts.RESUME if broke else prompts.NUDGE,
                    self.config.solve_effort, result.handle)
            rolled = self.tools.rollover and not self.tools.finished
            await self.journal.session_end("solver", "handover" if rolled else result.reason)
            if rolled and parts < self.config.max_solve_parts and not self.tools.stop:
                # the conversation grew long: carry on in a fresh one, from the
                # ledger, the files, the last check and the note it left
                parts += 1
                report = self.tools.last_report
                state = (f"\n### Last check\n{report.render()[:2500]}" if report else "")
                handover = f"### Handover note\n{result.text or '(none)'}{state}"
                failures = ""
                continue
            if result.reason == "restart" and not self.tools.stop:
                self.gate.restarted()
                failures = "\n".join(
                    f"- {f.message}" for f in (self.tools.last_report.blocking
                                               if self.tools.last_report else []))
                continue
            break
        if self.tools.finished:
            self.status = "finished with open failures" if self.tools.forced else "passed"
        elif self.status == "running":
            self.status = "stopped without passing the gate"

    def _progress(self, text: str) -> None:
        """Keeps a usable final message in place in case the task is cut off."""
        if self.session is not None and not self.session.final_message:
            self.session.final_message = text

    # --- the end ---------------------------------------------------------

    def _final_message(self) -> str:
        report = self.tools.last_report
        stats = self.ledger.stats()
        parts = [self.tools.final_summary or
                 "The run ended before a summary was written. The deliverables written"
                 " so far are in place."]
        outs = list(dict.fromkeys(r.data["path"] for r in self.ledger.of("deliverable")))
        if outs:
            parts.append("Deliverables: " + ", ".join(outs))
        if report is not None and (report.hard[1] or report.citations[1]
                                   or not report.passed):
            line = (f"Verification by code: {report.hard[0]} of {report.hard[1]} hard"
                    f" requirement checks pass; {report.citations[0]} of"
                    f" {report.citations[1]} cited source quotes were matched against"
                    " the project files.")
            if not report.passed:
                opened = "; ".join(f.message for f in report.blocking[:8])
                line += f" Open items: {opened}"
            parts.append(line)
        elif stats["rows"]:
            parts.append(f"Evidence ledger: {stats['rows']} rows.")
        return "\n\n".join(parts)

    async def _write_record(self, final: str) -> None:
        totals = self.journal.totals()
        await self.task.log(
            "EL totals " + str({k: totals[k] for k in ("calls", "total", "cost_units")}))
        if not self.config.record_path:
            return
        outs = []
        for path in dict.fromkeys(r.data["path"] for r in self.ledger.of("deliverable")):
            try:
                data = await self.task.read_file(path)
                outs.append({"path": relative(self.task.workdir, path),
                             "bytes": len(data),
                             "text": data.decode("utf-8", "replace")[:20000]
                             if b"\x00" not in data[:2048] else ""})
            except Exception:  # pylint: disable=broad-exception-caught
                outs.append({"path": path, "bytes": 0, "text": ""})
        self.journal.write(
            self.config.record_path, status=self.status, final_message=final,
            ledger=self.ledger.to_json(), stats=self.ledger.stats(),
            report=self.tools.last_report.to_json() if self.tools.last_report else None,
            deliverables=outs, budget=self.budget.state(),
            gate={"checks": self.gate.checks, "restarts": self.gate.restarts})
