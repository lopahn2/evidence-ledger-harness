"""Token and time budget, reserved before each model call.

Cost in an agent loop is context length times number of calls. So before a call
is allowed to happen, its expected size (the context so far plus room for the
answer) is reserved against the task's cap. When the reservation no longer
fits, the harness stops starting new work and saves what it has.
"""

from __future__ import annotations

import dataclasses
from typing import Callable


@dataclasses.dataclass
class Usage:
    """Tokens of one model call, by kind."""

    input: int = 0         # new, uncached input
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0

    @property
    def context(self) -> int:
        return self.input + self.cache_read + self.cache_write

    @property
    def total(self) -> int:
        return self.context + self.output

    def add(self, other: "Usage") -> None:
        self.input += other.input
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write
        self.output += other.output

    def to_json(self) -> dict[str, int]:
        return {"input": self.input, "cache_read": self.cache_read,
                "cache_write": self.cache_write, "output": self.output}


@dataclasses.dataclass
class Weights:
    """Relative prices, in units of one new input token.

    The competition's price sheet gives no price for cache writes; 1.25 is
    Anthropic's public ratio. Cache reads on Claude Opus 5.5 cost 1/20 of input.
    """

    input: float = 1.0
    cache_write: float = 1.25
    cache_read: float = 0.05
    output: float = 5.0

    def cost(self, usage: Usage) -> float:
        return (usage.input * self.input + usage.cache_write * self.cache_write
                + usage.cache_read * self.cache_read + usage.output * self.output)


class Budget:
    """Admits or refuses the next model call."""

    def __init__(self, token_cap: int, time_left: Callable[[], float | None],
                 soft_fraction: float = 0.85, hard_fraction: float = 0.97,
                 wrap_up_sec: float = 600.0, stop_sec: float = 150.0,
                 output_allowance: int = 8000, ask: bool = False):
        self.token_cap = token_cap
        self.time_left = time_left
        self.soft_fraction, self.hard_fraction = soft_fraction, hard_fraction
        # a short task keeps most of its time: the reserves shrink with it
        total = time_left()
        if total is not None:
            wrap_up_sec = min(wrap_up_sec, total * 0.15)
            stop_sec = min(stop_sec, total * 0.05)
        self.wrap_up_sec, self.stop_sec = wrap_up_sec, stop_sec
        self.output_allowance = output_allowance
        self.spent = Usage()
        self.calls = 0
        self.reserved = 0
        self.last_context = 0
        self.refused = 0
        self.ask = ask      # at the cap: pause and ask the operator instead of ending
        self.cause = ""     # why the last verdict was not "ok": tokens or time

    def estimate(self) -> int:
        """Expected size of the next call: the context so far plus an answer."""
        return self.last_context + self.output_allowance

    def admit(self) -> str:
        """Reserves the next call. Returns 'ok', 'wrap_up', 'stop' or 'pause'."""
        estimate = self.estimate()
        after = self.spent.total + estimate
        left = self.time_left()
        self.cause = ""
        if left is not None and left < self.stop_sec:
            self.refused += 1
            self.cause = "time"
            return "stop"
        if self.ask and after > self.token_cap:
            self.cause = "tokens"
            return "pause"
        if after > self.token_cap * self.hard_fraction and not self.ask:
            self.refused += 1
            self.cause = "tokens"
            return "stop"
        self.reserved = estimate
        if left is not None and left < self.wrap_up_sec:
            self.cause = "time"
            return "wrap_up"
        if after > self.token_cap * self.soft_fraction and not self.ask:
            self.cause = "tokens"
            return "wrap_up"
        return "ok"

    def grace(self, calls: int = 4) -> None:
        """Stops asking and leaves room for a few last calls to wrap up in."""
        self.ask = False
        self.token_cap = int((self.spent.total + calls * self.estimate()) / self.hard_fraction)

    def record(self, usage: Usage) -> None:
        """Settles the reservation with what the call really used."""
        self.spent.add(usage)
        self.calls += 1
        self.last_context = usage.context + usage.output
        self.reserved = 0

    def new_conversation(self) -> None:
        self.last_context = 0

    def state(self) -> dict:
        left = self.time_left()
        return {"cap": self.token_cap, "spent": self.spent.total,
                "reserved": self.reserved, "calls": self.calls,
                "time_left_sec": None if left is None else round(left)}
