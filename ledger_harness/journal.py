"""The cost journal and run record.

Every model call is written down with its four token kinds, every tool call
with how much text it put back into the conversation, and every check with its
verdict. The record is what the viewer and the write-up figures are built from.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

from .budget import Usage, Weights

MAX_FIELD = 600  # characters of a tool argument or result kept in the record


def clip(text: Any, limit: int = MAX_FIELD) -> str:
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f" …(+{len(text) - limit})"


class Journal:
    def __init__(self, meta: dict[str, Any], weights: Weights | None = None,
                 clock: Callable[[], float] | None = None,
                 log: Callable[[str], Any] | None = None):
        self.meta = dict(meta)
        self.weights = weights or Weights()
        self._clock = clock or time.monotonic
        self._start = self._clock()
        self._log = log
        self.events: list[dict[str, Any]] = []
        self.by_role: dict[str, Usage] = {}
        self.calls_by_role: dict[str, int] = {}
        self.peak_context: dict[str, int] = {}

    def _add(self, kind: str, **fields: Any) -> dict[str, Any]:
        event = {"t": round(self._clock() - self._start, 2), "type": kind, **fields}
        self.events.append(event)
        return event

    async def _tell(self, event: dict[str, Any]) -> None:
        """Mirrors key events into the evaluator's log, so a run can be rebuilt."""
        if self._log is not None:
            try:
                await self._log("EL " + json.dumps(event, ensure_ascii=False)[:6000])
            except Exception:  # pylint: disable=broad-exception-caught
                pass

    async def session_start(self, role: str, effort: str, attempt: int,
                            prompt_chars: int, fresh: bool) -> None:
        await self._tell(self._add("session_start", role=role, effort=effort,
                                   attempt=attempt, prompt_chars=prompt_chars,
                                   fresh=fresh))

    async def session_end(self, role: str, reason: str) -> None:
        await self._tell(self._add("session_end", role=role, reason=reason))

    async def model_call(self, role: str, usage: Usage, note: str = "") -> None:
        total = self.by_role.setdefault(role, Usage())
        total.add(usage)
        self.calls_by_role[role] = self.calls_by_role.get(role, 0) + 1
        self.peak_context[role] = max(self.peak_context.get(role, 0), usage.context)
        await self._tell(self._add(
            "model_call", role=role, n=self.calls_by_role[role], **usage.to_json(),
            context=usage.context, note=clip(note, 700)))

    def tool(self, role: str, name: str, args: Any, result: str, ok: bool) -> None:
        self._add("tool", role=role, name=name, args=clip(args), result=clip(result),
                  ok=ok, chars=len(result))

    async def ledger(self, stats: dict[str, int], added: list[str],
                     rejected: list[str]) -> None:
        await self._tell(self._add("ledger", stats=stats, added=added,
                                   rejected=[clip(r, 300) for r in rejected]))

    async def check(self, trigger: str, report: dict[str, Any]) -> None:
        await self._tell(self._add("check", trigger=trigger, report=report))

    async def gate(self, decision: str, message: str, stuck: list[str]) -> None:
        await self._tell(self._add("gate", decision=decision, message=message,
                                   stuck=stuck))

    async def budget(self, verdict: str, state: dict[str, Any]) -> None:
        await self._tell(self._add("budget", verdict=verdict, state=state))

    def note(self, text: str, **fields: Any) -> None:
        self._add("note", text=text, **fields)

    # --- totals ----------------------------------------------------------

    def totals(self) -> dict[str, Any]:
        overall = Usage()
        roles = {}
        for role, usage in self.by_role.items():
            overall.add(usage)
            roles[role] = {**usage.to_json(), "calls": self.calls_by_role.get(role, 0),
                           "total": usage.total, "peak_context": self.peak_context[role],
                           "cost_units": round(self.weights.cost(usage))}
        return {**overall.to_json(), "total": overall.total,
                "calls": sum(self.calls_by_role.values()),
                "cost_units": round(self.weights.cost(overall)), "roles": roles,
                "weights": vars(self.weights)}

    def record(self, **extra: Any) -> dict[str, Any]:
        return {"format": 1, "meta": self.meta, "totals": self.totals(),
                "events": self.events, **extra}

    def write(self, path: str, **extra: Any) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(self.record(**extra), handle, ensure_ascii=False, indent=1)
            handle.write("\n")
