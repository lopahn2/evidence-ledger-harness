"""The example driver: replays canned model turns through the real tools.

Only the model's words and tool choices are canned. Every tool call runs for
real: pages are read from the files, quotes are checked, scripts are executed,
the checker recomputes. Each canned call can state what it expects back, so the
example fails loudly if the code and the canned transcript drift apart.

Token counts are estimated from character counts (four characters per token)
and follow how a cached conversation is billed: the prefix already sent is a
cache read, what is new since the last call is a cache write.
"""

from __future__ import annotations

import json
from typing import Any

from ..budget import Usage
from .base import Context, SessionResult

CHARS_PER_TOKEN = 4


class MockScriptError(RuntimeError):
    """The canned transcript no longer matches what the tools return."""


class MockDriver:
    name = "mock"

    def __init__(self, context: Context, script: dict[str, Any]):
        self.ctx = context
        self.script = script.get("sessions", script)
        self._attempt: dict[str, int] = {}
        self._handover: dict[str, dict[str, int]] = {}

    async def close(self) -> None:
        return None

    def _fill(self, value: Any) -> Any:
        if isinstance(value, str):
            return (value.replace("{workdir}", self.ctx.task.workdir)
                    .replace("{scratch}", self.ctx.config.scratch))
        if isinstance(value, list):
            return [self._fill(v) for v in value]
        if isinstance(value, dict):
            return {k: self._fill(v) for k, v in value.items()}
        return value

    async def run(self, role: str, system: str, prompt: str, effort: str,
                  resume: Any = None) -> SessionResult:
        tools = self.ctx.tools
        if resume is None:
            conversations = self.script.get(role) or [[]]
            attempt = self._attempt.get(role, 0)
            self._attempt[role] = attempt + 1
            turns = conversations[min(attempt, len(conversations) - 1)]
            spec_chars = len(json.dumps(tools.specs(role)))
            state = {"turns": turns, "at": 0, "sent": 0,
                     "context": len(system) + spec_chars + len(prompt)}
            # a session that follows a handover picks the script up where it stopped
            state.update(self._handover.pop(role, {}))
        else:
            state = resume
            state["context"] += len(prompt)
        text = ""
        while state["at"] < len(state["turns"]):
            turn = state["turns"][state["at"]]
            state["at"] += 1
            text = turn.get("say", "")
            # a turn cut short by a pause continues with the calls it had left
            calls = turn.get("calls", [])[state.pop("done", 0):]
            produced = len(text) + len(json.dumps(calls))
            total_in = state["context"] // CHARS_PER_TOKEN
            cached = state["sent"] // CHARS_PER_TOKEN
            usage = Usage(input=4, cache_read=cached,
                          cache_write=max(total_in - cached - 4, 0),
                          output=max(produced // CHARS_PER_TOKEN, 1))
            await self.ctx.record_call(role, usage, text)
            state["sent"] = state["context"]
            state["context"] += produced
            for number, call in enumerate(calls, 1):
                result, ok = await tools.call(call["tool"], self._fill(call.get("args", {})))
                state["context"] += len(result)
                if self.ctx.outcome() == "paused":
                    if number < len(calls):
                        state["at"] -= 1
                        state["done"] = len(turn.get("calls", [])) - len(calls) + number
                    self._expect(call, result.split("\n[budget]")[0], ok)
                    return SessionResult(text, "paused", state)
                self._expect(call, result, ok)
                if self.ctx.outcome() in ("restart", "stop"):
                    return SessionResult(text, self.ctx.outcome(), state)
                if tools.rollover:
                    left = number < len(calls)
                    self._handover[role] = {
                        "at": state["at"] - (1 if left else 0),
                        "done": (len(turn.get("calls", [])) - len(calls) + number)
                        if left else 0}
                    self._attempt[role] = self._attempt.get(role, 1) - 1
                    return SessionResult("(example handover note)", "end_turn", state)
            if not calls:
                break
        return SessionResult(text, self.ctx.outcome() or "end_turn", state)

    @staticmethod
    def _expect(call: dict[str, Any], result: str, ok: bool) -> None:
        want_ok = call.get("ok", True)
        if ok != want_ok:
            raise MockScriptError(
                f"{call['tool']} was expected to {'succeed' if want_ok else 'fail'}:"
                f" {result[:400]}")
        for needle in call.get("expect", []):
            if needle not in result:
                raise MockScriptError(
                    f"{call['tool']} did not return '{needle}': {result[:600]}")
