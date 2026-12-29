"""The real driver: one Claude Code CLI process per conversation.

The CLI is used as the model loop only. Its built-in tools are switched off and
its settings, plugins and project files are not loaded, so every call carries
our fixed system prompt, our fixed tool list (served by `mcp_bridge.py`) and
nothing else. That keeps the prompt prefix byte-identical from call to call,
which is what lets the provider's cache be read instead of rewritten.

Locally the CLI signs in however the machine is set up (for example a Claude
subscription). In the competition it reads `ANTHROPIC_BASE_URL` and
`ANTHROPIC_API_KEY`, which the evaluator injects.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
from typing import Any

from ..budget import Usage
from .base import Context, SessionResult

SERVER = "ledger"
# how the CLI and the API word "come back later": the run waits, it does not fail
LIMITED = re.compile(r"usage limit|hit your .{0,24}limit|limit reached|rate.?limit|overloaded"
                     r"|\blimit\b.{0,40}\bresets?\b|too many requests|\b429\b|\b529\b",
                     re.I)
GRACE_SEC = 90          # after finish is accepted, time for the model's last word
STOP_SEC = 8            # after a restart or stop decision
WRAP_SEC = 150          # leave the CLI this long before the task's deadline
MAX_LINE = 64 << 20


class ToolServer:
    """Local HTTP endpoint the MCP bridge calls; one request per connection."""

    def __init__(self, context: Context):
        self.ctx = context
        self.token = secrets.token_hex(16)
        self.url = ""
        self.role = "reader"
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0,
                                                  limit=MAX_LINE)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}/{self.token}"

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2)

    async def _handle(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        status, payload = 400, {"error": "bad request"}
        try:
            request_line = (await reader.readline()).decode("latin-1").split()
            length = 0
            while True:
                header = (await reader.readline()).decode("latin-1").strip()
                if not header:
                    break
                name, _, value = header.partition(":")
                if name.strip().lower() == "content-length":
                    length = int(value.strip())
            body = json.loads(await reader.readexactly(length) or b"{}")
            path = request_line[1] if len(request_line) > 1 else ""
            if path == f"/{self.token}/tools":
                status, payload = 200, {"tools": self.ctx.tools.specs(self.role)}
            elif path == f"/{self.token}/call":
                text, ok = await self.ctx.tools.call(
                    str(body.get("name")), body.get("arguments"))
                status, payload = 200, {"text": text, "ok": ok,
                                        "images": self.ctx.tools.images}
                self.ctx.tools.images = []
            else:
                status, payload = 404, {"error": "not found"}
        except Exception as exc:  # pylint: disable=broad-exception-caught
            status, payload = 500, {"error": f"{type(exc).__name__}: {exc}"}
        data = json.dumps(payload).encode()
        with contextlib.suppress(Exception):
            writer.write(
                f"HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
            await writer.drain()
            writer.close()


def usage_of(raw: dict[str, Any] | None) -> Usage:
    raw = raw or {}
    return Usage(input=int(raw.get("input_tokens") or 0),
                 cache_read=int(raw.get("cache_read_input_tokens") or 0),
                 cache_write=int(raw.get("cache_creation_input_tokens") or 0),
                 output=int(raw.get("output_tokens") or 0))


class ClaudeCodeDriver:
    name = "claude-code"

    def __init__(self, context: Context):
        self.ctx = context
        self.server = ToolServer(context)
        self._started = False
        self._cwd = tempfile.mkdtemp(prefix="evidence-ledger-cc-")
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self._bridge = os.path.join(root, "mcp_bridge.py")
        # the CLI pinned in package.json (installed by `npm ci`), else the machine's own
        pinned = os.path.join(root, "node_modules", ".bin", "claude")
        configured = context.config.claude_bin
        self._claude = (configured if configured and configured != "claude"
                        else pinned if os.path.exists(pinned)
                        else shutil.which("claude") or "claude")

    async def close(self) -> None:
        await self.server.close()

    # --- command line ----------------------------------------------------

    def _env(self) -> dict[str, str]:
        keep = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CONFIG_DIR")
        env = {k: v for k, v in os.environ.items()
               if not (k.startswith(("CLAUDE_CODE_", "CLAUDECODE")) and k not in keep)}
        model = self.ctx.config.model
        env.update({
            # docs/models.md of the kit: the CLI otherwise drops a quiet stream
            "API_FORCE_IDLE_TIMEOUT": "0",
            "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1",
            "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            # the evaluation key answers for the declared model only
            "ANTHROPIC_MODEL": model, "ANTHROPIC_SMALL_FAST_MODEL": model,
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
            "MCP_TIMEOUT": "60000", "MCP_TOOL_TIMEOUT": "720000",
            "ENABLE_TOOL_SEARCH": "false",
            "EL_TOOL_URL": self.server.url,
        })
        local = "127.0.0.1,localhost"
        env["NO_PROXY"] = env["no_proxy"] = (
            f"{local},{env['NO_PROXY']}" if env.get("NO_PROXY") else local)
        return env

    def _argv(self, system: str, effort: str, resume: str | None) -> list[str]:
        mcp = {"mcpServers": {SERVER: {
            "command": sys.executable, "args": [self._bridge],
            "env": {"EL_TOOL_URL": self.server.url}}}}
        argv = [self._claude, "-p", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--model", self.ctx.config.model, "--effort", effort,
                "--system-prompt", system, "--tools", "",
                "--mcp-config", json.dumps(mcp), "--strict-mcp-config",
                "--allowedTools", f"mcp__{SERVER}", "--setting-sources", "",
                "--disable-slash-commands"]
        if resume:
            argv += ["--resume", resume]
        return argv

    # --- one conversation --------------------------------------------------

    async def run(self, role: str, system: str, prompt: str, effort: str,
                  resume: Any = None) -> SessionResult:
        if not self._started:
            await self.server.start()
            self._started = True
        self.server.role = role
        proc = await asyncio.create_subprocess_exec(
            *self._argv(system, effort, resume), cwd=self._cwd, env=self._env(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, start_new_session=True, limit=MAX_LINE)
        proc.stdin.write(prompt.encode())
        await proc.stdin.drain()
        proc.stdin.close()

        state: dict[str, Any] = {"session": resume, "text": "", "result": None,
                                 "pending": None, "booked": Usage(), "errors": [],
                                 "seen": asyncio.get_running_loop().time(),
                                 "stalled": False}
        reader = asyncio.create_task(self._read(proc, role, state))
        errors = asyncio.create_task(self._stderr(proc, state))
        watch = asyncio.create_task(self._watch(proc, state))
        await asyncio.wait({reader}, return_when=asyncio.ALL_COMPLETED)
        watch.cancel()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), 10)
        await self._terminate(proc)
        errors.cancel()
        await self._settle(role, state)

        reason = self.ctx.outcome() or "end_turn"
        result = state["result"] or {}
        error = ""
        if not state["result"] and proc.returncode not in (0, None) and not self.ctx.outcome():
            reason = "error"
            error = ("no output for a long time: the model loop was stopped"
                     if state["stalled"] else
                     "; ".join(state["errors"][-3:]) or f"exit code {proc.returncode}")
        elif result.get("is_error") and not self.ctx.outcome():
            reason, error = "error", str(result.get("result") or result.get("subtype"))
        if error:
            if LIMITED.search(error + " " + " ".join(state["errors"][-5:])):
                reason = "limited"
            await self.ctx.task.log(f"claude-code ({role}) ended with an error: {error}"[:1500])
        return SessionResult(state["text"], reason, state["session"], error)

    async def _read(self, proc: asyncio.subprocess.Process, role: str,
                    state: dict[str, Any]) -> None:
        """Follows the CLI's stream-json output and books each model call."""
        while True:
            try:
                line = await proc.stdout.readline()
            except (ValueError, asyncio.LimitOverrunError):
                continue
            if not line:
                return
            state["seen"] = asyncio.get_running_loop().time()
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if event.get("session_id"):
                state["session"] = event["session_id"]
            if kind == "stream_event":
                # the API's own events: the exact usage of every single call
                state["itemised"] = True
                raw = event.get("event") or {}
                if raw.get("type") == "message_start":
                    await self._book(role, state)
                    message = raw.get("message") or {}
                    if message.get("model"):
                        # which model really answered, as the API names it
                        served = self.ctx.journal.meta.setdefault("served_models", [])
                        if message["model"] not in served:
                            served.append(message["model"])
                    state["pending"] = {"id": message.get("id"), "note": "",
                                        "usage": usage_of(message.get("usage"))}
                elif raw.get("type") == "message_delta" and state["pending"]:
                    usage, pending = raw.get("usage") or {}, state["pending"]["usage"]
                    for key, field in (("output_tokens", "output"),
                                       ("input_tokens", "input"),
                                       ("cache_read_input_tokens", "cache_read"),
                                       ("cache_creation_input_tokens", "cache_write")):
                        if usage.get(key) is not None:
                            setattr(pending, field, int(usage[key]))
                elif raw.get("type") == "message_stop":
                    await self._book(role, state)
            elif kind == "assistant":
                message = event.get("message") or {}
                texts = [b.get("text", "") for b in message.get("content") or []
                         if isinstance(b, dict) and b.get("type") == "text"]
                if any(texts):
                    state["text"] = "\n".join(t for t in texts if t)
                if state.get("itemised"):
                    if state["pending"] and any(texts):
                        state["pending"]["note"] = state["text"]
                    continue
                # an older CLI without partial messages: one snapshot per message
                pending = state["pending"]
                if pending and pending["id"] != message.get("id"):
                    await self._book(role, state)
                state["pending"] = {"id": message.get("id"),
                                    "usage": usage_of(message.get("usage")),
                                    "note": state["text"] if any(texts) else ""}
            elif kind == "result":
                state["result"] = event
                if isinstance(event.get("result"), str) and event["result"]:
                    state["text"] = event["result"]
                return

    async def _book(self, role: str, state: dict[str, Any]) -> None:
        pending, state["pending"] = state["pending"], None
        if pending is None:
            return
        state["booked"].add(pending["usage"])
        await self.ctx.record_call(role, pending["usage"], pending["note"])

    async def _settle(self, role: str, state: dict[str, Any]) -> None:
        """Books the last call, then whatever the CLI's own total says is missing."""
        await self._book(role, state)
        total = usage_of((state["result"] or {}).get("usage"))
        booked: Usage = state["booked"]
        rest = Usage(max(total.input - booked.input, 0),
                     max(total.cache_read - booked.cache_read, 0),
                     max(total.cache_write - booked.cache_write, 0),
                     max(total.output - booked.output, 0))
        if rest.total > 0:
            await self.ctx.record_call(role, rest, "(calls the stream did not itemise)")

    async def _stderr(self, proc: asyncio.subprocess.Process, state: dict[str, Any]) -> None:
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").strip()
            if text:
                state["errors"].append(text[:500])
                del state["errors"][:-20]

    async def _watch(self, proc: asyncio.subprocess.Process, state: dict[str, Any]) -> None:
        """Ends the CLI when the tools have decided, time is up, or it went silent."""
        decided_at = None
        loop = asyncio.get_running_loop()
        while proc.returncode is None:
            await asyncio.sleep(1)
            outcome = self.ctx.outcome()
            left = self.ctx.task.time_left()
            if left is not None and left < min(WRAP_SEC, self.ctx.budget.stop_sec):
                break
            if loop.time() - state["seen"] > self.ctx.config.idle_sec:
                # Streaming keeps this fresh while the model works, and so does
                # every tool call. Silence this long means the loop is stuck.
                state["stalled"] = True
                break
            if outcome is None:
                continue
            decided_at = decided_at or loop.time()
            grace = GRACE_SEC if outcome == "finished" else STOP_SEC
            if loop.time() - decided_at > grace:
                break
        await self._terminate(proc)

    @staticmethod
    async def _terminate(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, sig)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), wait)
                return
