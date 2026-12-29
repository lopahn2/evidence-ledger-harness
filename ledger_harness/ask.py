"""Asking the operator before spending past the token cap.

Off by default: in the competition nobody is there to answer, so the harness
wraps up on its own. In a local run, `EL_BUDGET_ASK=<folder>` turns it on. At
the cap the harness writes `budget-request.json` into that folder and waits.
Whoever watches the run answers by writing `budget-answer.json` there:

    {"add": 15000000}     continue with that many more tokens
    {"cap": 40000000}     continue up to a new total
    {"stop": true}        wrap up now with what there is

While it waits no model call is made. A short wait is spent inside the pending
tool call, so the conversation and the provider's cache stay as they are. A
longer wait ends the model loop and resumes the same conversation afterwards.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from typing import Any

from .budget import Budget
from .journal import Journal
from .taskio import TaskIO

REQUEST, ANSWER = "budget-request.json", "budget-answer.json"
POLL_SEC = 2.0


class Asker:
    def __init__(self, directory: str, budget: Budget, journal: Journal, task: TaskIO):
        self.directory, self.budget, self.journal, self.task = directory, budget, journal, task
        self.asked = 0
        self._open = False

    def _path(self, name: str) -> str:
        return os.path.join(self.directory, name)

    async def _post(self, role: str) -> None:
        if self._open:
            return
        os.makedirs(self.directory, exist_ok=True)
        with contextlib.suppress(OSError):
            os.remove(self._path(ANSWER))
        state = self.budget.state()
        request = {"asked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": role,
                   "spent_tokens": state["spent"], "cap_tokens": state["cap"],
                   "model_calls": state["calls"], "time_left_sec": state["time_left_sec"],
                   "answer_with": {"add": 15_000_000},
                   "how": f"write {ANSWER} here: {{\"add\": N}}, {{\"cap\": N}} or"
                          " {\"stop\": true}"}
        with open(self._path(REQUEST), "w", encoding="utf-8") as handle:
            json.dump(request, handle, indent=1)
        self._open = True
        self.asked += 1
        await self.journal.budget("pause", state)

    def _read_answer(self) -> dict[str, Any] | None:
        try:
            with open(self._path(ANSWER), encoding="utf-8") as handle:
                answer = json.load(handle)
        except (OSError, ValueError):
            return None
        return answer if isinstance(answer, dict) else None

    async def wait(self, role: str, timeout: float | None) -> str:
        """Returns 'continue', 'stop', or 'waiting' when `timeout` ran out first."""
        await self._post(role)
        started = time.monotonic()
        while True:
            answer = self._read_answer()
            if answer is not None:
                return await self._apply(answer)
            left = self.task.time_left()
            if left is not None and left < self.budget.wrap_up_sec + 60:
                return await self._apply({"stop": True, "why": "the task's time is nearly up"})
            if timeout is not None and time.monotonic() - started >= timeout:
                return "waiting"
            await asyncio.sleep(POLL_SEC)

    async def _apply(self, answer: dict[str, Any]) -> str:
        for name in (REQUEST, ANSWER):
            with contextlib.suppress(OSError):
                os.remove(self._path(name))
        self._open = False
        spent = self.budget.spent.total
        cap = self.budget.token_cap
        if isinstance(answer.get("add"), (int, float)) and answer["add"] > 0:
            cap = max(cap, spent) + int(answer["add"])
        elif isinstance(answer.get("cap"), (int, float)):
            cap = int(answer["cap"])
        go = not answer.get("stop") and cap > spent + self.budget.estimate()
        if go:
            self.budget.token_cap = cap
        await self.journal.budget("resume" if go else "wrap_up",
                                  {**self.budget.state(), "answer": answer})
        return "continue" if go else "stop"

