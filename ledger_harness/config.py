"""Settings, all read from the environment (`env:` in submission.yaml).

`EL_DRIVER` is the one switch between the canned example responses (`mock`)
and a real model (`claude-code`).
"""

from __future__ import annotations

import dataclasses
import os

from .budget import Weights


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclasses.dataclass
class Config:
    driver: str = "claude-code"       # claude-code | mock
    model: str = "claude-opus-5-5"
    # What the reading session records is all the later sessions and the register
    # have. Reading-only runs on three dev tasks, scored with the tasks' own
    # register matchers: at "low" the ledger could support 86 % of the register's
    # requirements, at "high" 93 %, for about 5M more tokens a task.
    read_effort: str = "high"
    solve_effort: str = "high"        # the solving session does the engineering
    stop_after: str = ""              # development only: "read" ends the run after reading
    token_cap: int = 100_000_000      # the competition's cap per task
    same_check_limit: int = 3
    max_restarts: int = 1
    max_nudges: int = 2               # follow-ups when a session ends without finish
    idle_sec: int = 1500              # a model loop silent this long is restarted
    read_context_limit: int = 60_000  # reading starts a fresh conversation past this
    max_read_parts: int = 12
    solve_context_limit: int = 160_000  # solving hands over to a fresh conversation past this
    max_solve_parts: int = 6
    budget_ask: str = ""              # a folder: at the token cap, ask there and wait
    pause_grace_sec: int = 240        # how long a tool call itself waits for the answer
    scratch: str = "/tmp/evidence-ledger"
    record_path: str = ""
    mock_script: str = ""
    claude_bin: str = "claude"
    page_chars: int = 12_000          # one read_page answer
    output_chars: int = 4_000         # one bash answer; the rest goes to a file
    two_sessions: bool = True         # False: one session reads and solves (ablation)
    use_checker: bool = True          # False: finish is always accepted (ablation)
    use_tester: bool = True           # False: no session writes checks before solving
    plain: bool = False               # True: one plain agent session, no ledger (baseline)
    direct: bool = False              # True: one agent session, with the harness's services
    route: bool = True                # False: every task goes through the ledger pipeline
    weights: Weights = dataclasses.field(default_factory=Weights)

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        weights = Weights()
        raw = env.get("EL_PRICE_WEIGHTS", "")
        if raw:
            try:
                i, w, r, o = (float(x) for x in raw.split(","))
                weights = Weights(i, w, r, o)
            except ValueError:
                pass
        return cls(
            driver=env.get("EL_DRIVER", "claude-code"),
            model=env.get("EL_MODEL") or env.get("MODEL_NAME") or "claude-opus-5-5",
            read_effort=env.get("EL_READ_EFFORT", "high"),
            solve_effort=env.get("EL_SOLVE_EFFORT", "high"),
            stop_after=env.get("EL_STOP_AFTER", ""),
            token_cap=_int("EL_TOKEN_CAP", 100_000_000),
            same_check_limit=_int("EL_SAME_CHECK_LIMIT", 3),
            max_restarts=_int("EL_MAX_RESTARTS", 1),
            max_nudges=_int("EL_MAX_NUDGES", 2),
            idle_sec=_int("EL_IDLE_SEC", 1500),
            read_context_limit=_int("EL_READ_CONTEXT_LIMIT", 60_000),
            max_read_parts=_int("EL_MAX_READ_PARTS", 12),
            solve_context_limit=_int("EL_SOLVE_CONTEXT_LIMIT", 160_000),
            max_solve_parts=_int("EL_MAX_SOLVE_PARTS", 6),
            budget_ask=env.get("EL_BUDGET_ASK", ""),
            pause_grace_sec=_int("EL_PAUSE_GRACE_SEC", 240),
            scratch=env.get("EL_SCRATCH", "/tmp/evidence-ledger"),
            record_path=env.get("EL_RECORD_PATH", ""),
            mock_script=env.get("EL_MOCK_SCRIPT", ""),
            claude_bin=env.get("EL_CLAUDE_BIN", "claude"),
            page_chars=_int("EL_PAGE_CHARS", 12_000),
            output_chars=_int("EL_OUTPUT_CHARS", 4_000),
            two_sessions=env.get("EL_TWO_SESSIONS", "1") != "0",
            use_checker=env.get("EL_USE_CHECKER", "1") != "0",
            use_tester=env.get("EL_USE_TESTER", "1") != "0",
            plain=env.get("EL_PLAIN", "0") == "1",
            direct=env.get("EL_DIRECT", "0") == "1",
            route=env.get("EL_ROUTE", "1") != "0",
            weights=weights,
        )
