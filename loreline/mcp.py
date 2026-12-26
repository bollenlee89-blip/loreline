"""Minimal Model Context Protocol server (stdio) so coding agents can ask loreline "why?".

Works with Claude Code, Cursor, Windsurf, Zed, Continue and any MCP client:
    claude mcp add loreline -- loreline mcp
"""
from __future__ import annotations

import json
import os
import sys

from . import __version__
from .explain import Explainer, to_json

TOOLS = [
    {
        "name": "loreline_why",
        "description": "Explain WHY a line, function or file exists in this repository, using its git history, "
                       "pull requests, linked issues, review comments and imported team chat. Use this before "
                       "changing or deleting code whose purpose is unclear.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Repo-relative file path"},
                "line": {"type": "integer", "description": "1-based line number (optional)"},
                "symbol": {"type": "string", "description": "Function/class name instead of a line (optional)"},
            },
            "required": ["path"],
        },
        "annotations": {"title": "Why does this code exist?", "readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "loreline_ask",
        "description": "Search the repository's history (commits, PRs, issues, discussions, chat) and answer a "
                       "question such as 'why did we switch from X to Y?' with cited sources.",
        "inputSchema": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]},
        "annotations": {"title": "Ask the repository's history", "readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "loreline_context",
        "description": "Check this repository's agent instruction files (AGENTS.md, CLAUDE.md, Cursor rules, Copilot "
                       "instructions) for paths, npm scripts, make targets and just recipes that no longer exist, and "
                       "name the commit that removed or renamed each one. Use it before trusting a path or command they give.",
        "inputSchema": {"type": "object", "properties": {"files": {
            "type": "array", "items": {"type": "string"},
            "description": "Repo-relative context files to check (optional; default: all found)"}}},
        "annotations": {"title": "Find stale agent instructions", "readOnlyHint": True, "openWorldHint": False},
    },
]


def _result(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_, code, msg):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}


def _why_target(root: str, args: dict) -> tuple[str, int | None, str | None]:
    """Read loreline_why's arguments the way agents actually send them: `line` as "42", or the
    line folded into the path (`app.py:42`, `app.py#L42`, `app.py:parse_args`, a GitHub link)."""
    path = args.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("loreline_why needs a 'path' argument (a repo-relative file path)")
    line, symbol = args.get("line"), args.get("symbol") or None
    if isinstance(line, str):
        if not line.strip().isdigit():
            raise ValueError(f"'line' must be a line number, got {line!r}")
        line = int(line)
    if line is None and symbol is None and not os.path.exists(os.path.join(root, path)):
        from .cli import parse_target
        cwd = os.getcwd()
        os.chdir(root)  # parse_target resolves paths against the working directory
        try:
            path, line, symbol = parse_target(path)
        finally:
            os.chdir(cwd)
    return path, line, symbol


def _context_files(root: str, files) -> list[str]:
    """loreline_context's `files`, checked: a single name is accepted as a list of one, and a file
    that is missing or outside the repo is an error rather than a silent "no stale references"."""
    if isinstance(files, str):
        files = [files]
    if not isinstance(files, list) or not all(isinstance(f, str) and f.strip() for f in files):
        raise ValueError("'files' must be a list of repo-relative file paths")
    real_root, out = os.path.realpath(root), []
    for f in files:
        full = os.path.realpath(os.path.join(root, f))
        rel = os.path.relpath(full, real_root).replace(os.sep, "/")
        if rel.startswith("../") or not os.path.isfile(full):
            raise ValueError(f"{f} is not a file in this repository")
        out.append(rel)
    return out


def handle(repo, explainer: Explainer, msg: dict):
    method, id_ = msg.get("method"), msg.get("id")
    if method == "initialize":
        return _result(id_, {
            "protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "loreline", "version": __version__},
        })
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name, args = params.get("name"), params.get("arguments") or {}
        try:
            repo.refresh()  # pick up commits made since the server started
            if name == "loreline_why":
                ev = explainer.why(*_why_target(repo.root, args))
                narrative = explainer.narrate(ev)
                text = (f"{narrative}\n\n---\nEVIDENCE\n" if narrative else "") + explainer.evidence_text(ev)
            elif name == "loreline_ask":
                question = args.get("question")
                if not isinstance(question, str) or not question.strip():
                    raise ValueError("loreline_ask needs a 'question' argument")
                res = explainer.ask(question)
                text = (res["answer"] + "\n\n---\n" if res["answer"] else "") + to_json(res["sources"])
            elif name == "loreline_context":
                from . import context
                from .gitutil import ls_files
                files = args.get("files")
                files = (_context_files(repo.root, files) if files
                         else context.context_files(repo.root, ls_files(repo.root)))
                text = context.render_text(context.check(repo.root, files), files)
            else:
                return _error(id_, -32602, f"unknown tool {name}")
            return _result(id_, {"content": [{"type": "text", "text": text}]})
        except Exception as exc:  # noqa: BLE001
            return _result(id_, {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True})
    if id_ is None:  # notification
        return None
    return _error(id_, -32601, f"method not found: {method}")


def run(repo) -> None:  # pragma: no cover - stdio loop
    repo.quiet = True
    explainer = Explainer(repo)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = _error(None, -32700, "parse error: expected one JSON-RPC message per line")
        else:
            resp = handle(repo, explainer, msg) if isinstance(msg, dict) else _error(None, -32600, "invalid request")
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
