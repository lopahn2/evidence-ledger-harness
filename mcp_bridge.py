"""Stdio MCP server that hands the harness's tools to a CLI agent.

The Claude Code CLI starts this file as an MCP server. Each `tools/call` is
forwarded over local HTTP to the harness process (`EL_TOOL_URL`), which owns the
ledger, the checker and the budget. Nothing is decided here.

Standard library only: it runs with any Python 3.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ["EL_TOOL_URL"].rstrip("/")
# the harness is local: never send these calls through an HTTP proxy
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
TIMEOUT = 720


def post(path: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"{URL}/{path}", json.dumps(payload).encode(),
        {"Content-Type": "application/json"})
    with OPENER.open(request, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def handle(message: dict) -> dict | None:
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ledger", "version": "1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": post("tools", {})["tools"]}
    if method == "tools/call":
        try:
            answer = post("call", {"name": params.get("name"),
                                   "arguments": params.get("arguments") or {}})
        except (urllib.error.URLError, OSError, ValueError) as exc:
            answer = {"text": f"error: the harness did not answer: {exc}", "ok": False}
        content = [{"type": "text", "text": answer.get("text", "")}]
        for image in answer.get("images") or []:    # a drawing the tool is showing
            content.append({"type": "image", "data": image["data"],
                            "mimeType": image.get("mimeType", "image/png")})
        return {"content": content, "isError": not answer.get("ok", False)}
    return None


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if "id" not in message:
            continue  # a notification: nothing to answer
        result = handle(message)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": "method not found"}
        else:
            reply["result"] = result
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
