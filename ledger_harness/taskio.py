"""Access to the task container, behind one small interface.

`SessionIO` talks to the evaluator through `taskbridge.Session` (the real path).
`LocalIO` runs the same calls against a local folder, for tests.
"""

from __future__ import annotations

import asyncio
import os
import posixpath
import shlex
import time
from typing import Any, Protocol


class TaskIOError(Exception):
    """A request to the task container failed."""


class TaskIO(Protocol):
    workdir: str
    mcp_servers: list[dict[str, Any]]

    async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]: ...
    async def read_file(self, path: str) -> bytes: ...
    async def write_file(self, path: str, data: bytes | str, append: bool = False) -> int: ...
    async def log(self, text: str) -> None: ...
    async def usage(self, model: str, input_tokens: int, output_tokens: int,
                    cache_read_tokens: int) -> None: ...
    def time_left(self) -> float | None: ...


def resolve(workdir: str, path: str) -> str:
    """Returns `path` as an absolute, normalised path inside the task container."""
    path = (path or "").strip()
    if not path.startswith("/"):
        path = posixpath.join(workdir, path)
    return posixpath.normpath(path)


def relative(workdir: str, path: str) -> str:
    """Returns `path` relative to `workdir` when it is inside it."""
    absolute = resolve(workdir, path)
    root = posixpath.normpath(workdir).rstrip("/") + "/"
    return absolute[len(root):] if absolute.startswith(root) else absolute


class SessionIO:
    """The task container reached through the evaluator (docs/protocol.md)."""

    def __init__(self, session: Any):
        self.session = session
        self.workdir: str = session.workdir
        self.mcp_servers: list[dict[str, Any]] = session.mcp_servers

    async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
        import taskbridge  # pylint: disable=import-outside-toplevel
        try:
            return await self.session.exec(command, timeout_sec)
        except taskbridge.TaskError as exc:
            raise TaskIOError(str(exc)) from None

    async def read_file(self, path: str) -> bytes:
        import taskbridge  # pylint: disable=import-outside-toplevel
        try:
            return await self.session.read_file(resolve(self.workdir, path))
        except taskbridge.TaskError as exc:
            if "read it in parts" not in str(exc):
                raise TaskIOError(str(exc)) from None
        return await self._read_in_parts(resolve(self.workdir, path))

    async def _read_in_parts(self, path: str) -> bytes:
        """Reads a file over the 10 MB single-read limit by splitting it first."""
        import taskbridge  # pylint: disable=import-outside-toplevel
        parts = f"/tmp/evidence-ledger/parts-{abs(hash(path))}"
        made = await self.session.exec(
            f"rm -rf {parts} && mkdir -p {parts} && split -b 8m -a 4"
            f" {shlex.quote(path)} {parts}/p. && ls {parts}", 300)
        if made.get("exit_code") != 0:
            raise TaskIOError(f"cannot split {path}: {made.get('output', '')[:300]}")
        data = bytearray()
        try:
            for name in sorted(made["output"].split()):
                data += await self.session.read_file(f"{parts}/{name}")
        except taskbridge.TaskError as exc:
            raise TaskIOError(str(exc)) from None
        finally:
            await self.session.exec(f"rm -rf {parts}", 60)
        return bytes(data)

    async def write_file(self, path: str, data: bytes | str, append: bool = False) -> int:
        import taskbridge  # pylint: disable=import-outside-toplevel
        try:
            return await self.session.write_file(resolve(self.workdir, path), data, append)
        except taskbridge.TaskError as exc:
            raise TaskIOError(str(exc)) from None

    async def log(self, text: str) -> None:
        await self.session.log(text)

    async def usage(self, model: str, input_tokens: int, output_tokens: int,
                    cache_read_tokens: int) -> None:
        await self.session.usage(model, input_tokens, output_tokens, cache_read_tokens)

    def time_left(self) -> float | None:
        return self.session.time_left()


class LocalIO:
    """The same interface over a local folder. Used by the tests."""

    def __init__(self, workdir: str, timeout_sec: float | None = None):
        self.workdir = os.path.abspath(workdir)
        self.mcp_servers: list[dict[str, Any]] = []
        self.logs: list[str] = []
        self.usages: list[tuple] = []
        self._deadline = None if timeout_sec is None else time.monotonic() + timeout_sec

    async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            "bash", "-c", command, cwd=self.workdir,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            return {"exit_code": 124, "output": "", "truncated": False, "timed_out": True}
        return {"exit_code": proc.returncode, "output": out.decode("utf-8", "replace"),
                "truncated": False, "timed_out": False}

    async def read_file(self, path: str) -> bytes:
        try:
            with open(resolve(self.workdir, path), "rb") as handle:
                return handle.read()
        except OSError as exc:
            raise TaskIOError(str(exc)) from None

    async def write_file(self, path: str, data: bytes | str, append: bool = False) -> int:
        target = resolve(self.workdir, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        payload = data.encode() if isinstance(data, str) else bytes(data)
        with open(target, "ab" if append else "wb") as handle:
            handle.write(payload)
        return os.path.getsize(target)

    async def log(self, text: str) -> None:
        self.logs.append(text)

    async def usage(self, model: str, input_tokens: int, output_tokens: int,
                    cache_read_tokens: int) -> None:
        self.usages.append((model, input_tokens, output_tokens, cache_read_tokens))

    def time_left(self) -> float | None:
        return None if self._deadline is None else self._deadline - time.monotonic()
