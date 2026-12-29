"""Drivers: `mock` (canned example responses) and `claude_code` (a real model)."""

from __future__ import annotations

import json

from .base import Context, Driver, SessionResult

__all__ = ["Context", "Driver", "SessionResult", "make"]


def make(context: Context) -> Driver:
    """Builds the driver named by `EL_DRIVER`. This is the one switch."""
    name = context.config.driver
    if name == "mock":
        from .mock import MockDriver  # pylint: disable=import-outside-toplevel
        if not context.config.mock_script:
            raise RuntimeError("EL_DRIVER=mock needs EL_MOCK_SCRIPT=<script.json>")
        with open(context.config.mock_script, encoding="utf-8") as handle:
            return MockDriver(context, json.load(handle))
    if name == "claude-code":
        from .claude_code import ClaudeCodeDriver  # pylint: disable=import-outside-toplevel
        return ClaudeCodeDriver(context)
    raise RuntimeError(f"unknown EL_DRIVER '{name}' (mock or claude-code)")
