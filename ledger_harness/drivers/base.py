"""What a driver is: the thing that runs one model conversation with tools.

The harness is the same whichever driver runs. `mock` replays canned example
responses; `claude_code` wraps the Claude Code CLI. A driver only has to report
each model call's token usage and execute tool calls through the `ToolHost`.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Protocol

from ..budget import Budget, Usage
from ..config import Config
from ..journal import Journal
from ..taskio import TaskIO
from ..tools import ToolHost


@dataclasses.dataclass
class SessionResult:
    text: str = ""            # the model's last words
    reason: str = "end_turn"  # end_turn | finished | restart | stop | paused | error
    handle: Any = None        # lets the same conversation be continued
    error: str = ""


@dataclasses.dataclass
class Context:
    """What every driver needs from the run."""

    config: Config
    task: TaskIO
    tools: ToolHost
    budget: Budget
    journal: Journal

    async def record_call(self, role: str, usage: Usage, note: str = "") -> None:
        """Books one model call: budget, journal, and the evaluator's usage frame."""
        self.budget.record(usage)
        await self.journal.model_call(role, usage, note)
        await self.task.usage(self.config.model, usage.context, usage.output,
                              usage.cache_read)

    def outcome(self) -> str | None:
        """The reason to end the conversation now, if the tools decided one."""
        if self.tools.finished:
            return "finished"
        if self.tools.restart:
            return "restart"
        if self.tools.stop:
            return "stop"
        if self.tools.paused:
            return "paused"
        return None


class Driver(Protocol):
    name: str

    async def run(self, role: str, system: str, prompt: str, effort: str,
                  resume: Any = None) -> SessionResult: ...

    async def close(self) -> None: ...
