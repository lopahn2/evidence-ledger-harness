"""Evidence Ledger harness: the WebSocket server the evaluator talks to.

One task per connection (docs/protocol.md of the PLE competition kit). The
protocol plumbing is the kit's `taskbridge.py`; everything else is in
`ledger_harness/`.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import taskbridge  # noqa: E402  pylint: disable=wrong-import-position
from ledger_harness.config import Config  # noqa: E402  pylint: disable=wrong-import-position
from ledger_harness.run import Run  # noqa: E402  pylint: disable=wrong-import-position
from ledger_harness.taskio import SessionIO  # noqa: E402  pylint: disable=wrong-import-position


class _Tick:
    """A clock that advances by a fixed step, so example records are repeatable."""

    def __init__(self, step: float = 0.5):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


async def solve(session: taskbridge.Session) -> str:
    config = Config.from_env()
    task = SessionIO(session)
    run = Run(
        config, task, session.instruction,
        mcp_factory=lambda url: taskbridge.MCPClient(session, url, client="evidence-ledger"),
        clock=_Tick() if config.driver == "mock" else None,
        session=session)
    return await run.go()


if __name__ == "__main__":
    taskbridge.run(solve)
