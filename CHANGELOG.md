# Changelog

## Unreleased

- New `loreline context`: finds paths, `npm run` scripts and `make` targets in AGENTS.md, CLAUDE.md, `.cursorrules`, `.cursor/rules` and Copilot instructions that no longer exist, and names the commit and PR that removed or renamed each one (with the new name). Pure git, about a second on a 6,700-commit repo; exits 1 on findings for CI
- MCP: `loreline_context` accepts a single file name, and reports a missing file or one outside the repo instead of calling it clean; `loreline_ask` without a question says so
- `loreline context` also checks `just` recipes against the justfile, and names the commit that removed a recipe (justfiles that `import` or `mod` other files are skipped)
- `loreline context <file>` reads a relative name from the repo given with `-C`, and a missing file or one outside the repo is an error (exit 2) instead of a silent pass
- The MCP server has a third tool, `loreline_context`, so agents can check their own instruction files for stale paths and commands
- `llm.base_url` is forgiving: a bare `host:port` for an OpenAI-compatible server gets `/v1` added, and Ollama's `…:11434/v1` URL works with `provider = ollama`
- GitHub Action: `uses: bollenlee89-blip/loreline@main` runs `loreline context` on pull requests and puts each stale reference in AGENTS.md, CLAUDE.md or Cursor rules on the line where it is, with the commit that broke it
- `loreline config set` no longer overwrites a config file it can't parse (losing the other settings in it); it says what's wrong instead, and a broken config file is reported rather than silently ignored
- `loreline -C <repo> why <link>` finds the file in a GitHub link whose branch has a slash (`feature/x`) even when run from outside the repo
- `llm.base_url` can also be the full endpoint URL from a provider's docs (`…/v1/chat/completions`, or `…/v1/messages` for Anthropic) instead of failing with a doubled path
- A provider that answers with a web page or an `{"error": …}` body (wrong `llm.base_url`, a missing Ollama model, a login proxy) now gets a clear error instead of a crash
- Web UI: the tracked-file list is turned into a lookup set once instead of on every click, which keeps big repos snappy; files committed while it runs still show up
- Web UI: a bad `line` or `limit` value is a 400 and a tracked file deleted from the working tree is a 404, instead of a 500 error
- `loreline import` names a missing or unreadable file and exits non-zero instead of crashing with a traceback; a file that fails part-way adds nothing, and the other files still import
- The MCP `loreline_why` tool accepts what agents tend to send: `"line": "42"` as a string, or the line folded into the path (`app.py:42`, `app.py#L42`, a GitHub link); a missing `path` gets a clear error instead of `error: 'path'`
- Numeric options are checked: `ask -k 0` or `-k -1` (which SQLite read as "no limit"), `watch --interval 0` (a busy loop), `why -L 0`, `map --limit -1` and an out-of-range `serve --port` are usage errors instead of doing something surprising
- `why file.py:999` says how many lines the file has, and `why missing.py:3` says the file isn't in the repo, instead of passing on git's `fatal:` message
- `why file.py:0` and `why file.py:no_such_function` are errors instead of silently explaining the whole file
- `loreline context --github` prints GitHub Actions annotations, so stale references show up inline on pull requests
- The 9 translated READMEs list `loreline context` in their command tables and describe it in their feature lists; every README's command table lists `context --github` and `--exit-zero`
- `why` accepts `file.py#L42` and links pasted from GitHub, GitLab or Gitea (`…/blob/main/file.py#L42-L50`)
- `ask` ranks "Merge branch 'main' into …" sync commits after real evidence
- File stats (commit count, top authors) are no longer capped at 200 commits, so long-lived files show their true history
- Thinking models (qwen3, deepseek-r1 and others) no longer leak their `<think>` block into the explanation
- A misspelled `llm.provider` is reported by `doctor`, `init` and `why` instead of silently falling back to auto-detect
- OpenAI-compatible servers on another machine (LM Studio or llama.cpp on your LAN) are picked up without an API key; `ANTHROPIC_BASE_URL` is honoured
- Empty model replies are no longer cached
- `loreline mcp` and `loreline serve` pick up new commits without a restart; MCP tools are marked read-only
- Fixed: friendly errors for empty repos and uncommitted lines; file history and "created" follow renames
- PR discussions skip comments from CI and coverage bots (Codecov, Coveralls, `[bot]` accounts), so the human review comments show first
- README: a real example from psf/requests instead of a made-up one

## 0.1.0

First public release.

- `why` for lines, functions and files using `git blame -w -M -C` and `git log -L`
- Offline PR discovery from merge/squash commits, with optional GitHub enrichment (PR body, reviews, linked issues)
- `ask` with SQLite FTS5 retrieval and cited answers
- `map` knowledge map with per-file caching
- Chat import: Slack, Discord, JSONL, text/markdown
- Auto-update git hooks and `watch`
- Local web UI (`serve`) and MCP server (`mcp`)
- LLM backends: Ollama, OpenAI-compatible, Anthropic, or none
