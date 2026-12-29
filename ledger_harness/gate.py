"""The finishing gate: the run ends only when every hard check passes.

A check that fails three times in one conversation is a sign that the
conversation is stuck, so the gate asks for a fresh one that carries only the
ledger and the reasons for failure.
"""

from __future__ import annotations

import dataclasses

from .checker import Report


@dataclasses.dataclass
class Decision:
    kind: str                  # pass | retry | restart | stop
    stuck: list[str] = dataclasses.field(default_factory=list)  # repeating keys
    message: str = ""


class Gate:
    def __init__(self, same_check_limit: int = 3, max_restarts: int = 1):
        self.same_check_limit = same_check_limit
        self.max_restarts = max_restarts
        self.restarts = 0
        self.checks = 0
        self._counts: dict[str, int] = {}
        self.last: Report | None = None

    def judge(self, report: Report, claimed_done: bool = True) -> Decision:
        """Counts this report's blocking failures and says what happens next.

        Only a failed `finish` counts as a repeat. `check` is how the work gets
        done: called while deliverables are still being written, it fails over and
        over on lines the agent has not reached yet, and that is progress, not a
        stuck conversation.
        """
        self.checks += 1
        self.last = report
        if report.passed:
            self._counts.clear()
            return Decision("pass")
        if not claimed_done:
            return Decision("retry")
        failing = {f.key for f in report.blocking}
        for key in list(self._counts):
            if key not in failing:
                del self._counts[key]  # fixed: the count starts over
        for key in failing:
            self._counts[key] = self._counts.get(key, 0) + 1
        stuck = sorted(k for k, n in self._counts.items() if n >= self.same_check_limit)
        if not stuck:
            return Decision("retry")
        if self.restarts < self.max_restarts:
            return Decision(
                "restart", stuck,
                f"the same check failed {self.same_check_limit} times; starting a"
                " fresh conversation with the ledger and the failure reasons")
        return Decision(
            "stop", stuck,
            "the same check keeps failing after a fresh start; saving the work as it"
            " is and reporting the open failures")

    def restarted(self) -> None:
        self.restarts += 1
        self._counts.clear()

    def repeats(self, key: str) -> int:
        return self._counts.get(key, 0)
