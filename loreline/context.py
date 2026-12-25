"""Find stale references in agent context files (AGENTS.md, CLAUDE.md, Cursor rules…).

A path that no longer exists, or an `npm run`/`make`/`just` target that was removed, is reported
together with the commit that deleted or renamed it, so you know what changed and when.
Pure git: no index, no network, no LLM.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import asdict, dataclass

from . import gitutil
from .repo import extract_pr

CONTEXT_NAMES = {"AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                 ".clinerules", "copilot-instructions.md"}
CONTEXT_GLOBS = [".cursor/rules/*", ".github/instructions/*.md", ".clinerules/*", ".windsurf/rules/*"]

FILE_EXT = re.compile(r"\.(?:py|pyi|js|jsx|mjs|cjs|ts|tsx|go|rs|rb|java|kt|swift|c|h|cc|cpp|hpp|cs|php|sh|bash|zsh|"
                      r"ps1|sql|md|mdx|rst|txt|json|jsonc|toml|ya?ml|ini|cfg|conf|env|lock|html|css|scss|vue|svelte|"
                      r"proto|graphql|tf|gradle|xml|csv|ipynb|dockerfile)$", re.I)
SCRIPT_RE = re.compile(r"\b(?:(?:npm|pnpm|yarn|bun)\s+run|pnpm|yarn)\s+([A-Za-z0-9][\w:.-]*)")
MAKE_RE = re.compile(r"\bmake\s+(?:-\S+\s+)*([A-Za-z0-9][\w.-]*)")
JUST_RE = re.compile(r"\bjust\s+(?:-\S+\s+)*([A-Za-z0-9][\w-]*)")
KIND_TEXT = {"path": "no longer exists", "script": "is not a script in package.json",
             "make": "is not a Makefile target", "just": "is not a justfile recipe"}
PM_BUILTINS = {"install", "i", "add", "remove", "rm", "up", "upgrade", "update", "dlx", "exec", "why", "init", "create",
               "run", "link", "unlink", "publish", "pack", "outdated", "audit", "list", "ls", "info", "config", "set",
               "global", "workspace", "workspaces", "import", "store", "cache", "env", "patch", "rebuild", "prune",
               "dedupe", "help", "version", "login", "logout", "node", "bin", "start", "test"}
# "Do not add `legacy/`", "`old.py` was removed": the line already says the thing is gone or unwanted.
NEGATED = re.compile(r"(?i)\b(?:do not|don't|never|no longer|not|avoid|instead of|deprecated|removed|deleted|"
                     r"renamed|replaced|formerly|used to|legacy|obsolete)\b")
INLINE_CODE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
SKIP_CHARS = set("*?<>{}$|()[]=,;'\"")


@dataclass
class Finding:
    file: str
    line: int
    ref: str
    kind: str                 # "path", "script", "make" or "just"
    commit: str | None = None
    date: str | None = None
    author: str | None = None
    subject: str | None = None
    pr: int | None = None
    renamed_to: str | None = None


def context_files(root: str, files: list[str]) -> list[str]:
    out = []
    for f in files:
        base = os.path.basename(f)
        if base in CONTEXT_NAMES and (base != "copilot-instructions.md" or f.startswith(".github/")):
            out.append(f)
        elif any(fnmatch.fnmatch(f, g) for g in CONTEXT_GLOBS):
            out.append(f)
    return sorted(out)


def _looks_like_path(tok: str) -> bool:
    tok = tok.strip()
    if not tok or len(tok) > 200 or any(c in SKIP_CHARS for c in tok) or " " in tok:
        return False
    if "://" in tok or tok.startswith(("-", "@", "~", "/", "\\", "#", "http")) or "//" in tok:
        return False
    if "/" in tok:
        parts = [p for p in tok.rstrip("/").split("/") if p not in (".", "")]
        return bool(parts) and all(re.fullmatch(r"[\w.+-]+", p) for p in parts) and ".." not in parts \
            and (bool(FILE_EXT.search(parts[-1])) or tok.endswith("/") or len(parts) >= 2)
    return bool(FILE_EXT.search(tok)) and re.fullmatch(r"[\w.+-]+", tok) is not None and not tok.startswith(".")


def _clean(tok: str) -> str:
    tok = re.sub(r":\d+(?::\d+)?$", "", tok.strip().rstrip(".,"))
    while tok.startswith("./"):
        tok = tok[2:]
    return tok


def extract_refs(text: str) -> list[tuple[int, str, str]]:
    """(line number, kind, reference) for every path, package script and make target mentioned in code."""
    refs, fenced = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced and NEGATED.search(line):
            continue
        spans = [line] if fenced else INLINE_CODE.findall(line)
        for span in spans:
            for m in SCRIPT_RE.finditer(span):
                if m.group(1) not in PM_BUILTINS or "run" in m.group(0).split()[1:2]:
                    refs.append((n, "script", m.group(1)))
            for m in MAKE_RE.finditer(span):
                refs.append((n, "make", m.group(1)))
            for m in JUST_RE.finditer(span):
                refs.append((n, "just", m.group(1)))
            tokens = span.split() if fenced or " " in span.strip() else [span]
            for tok in tokens:
                tok = _clean(tok.strip("'\""))
                if _looks_like_path(tok):
                    refs.append((n, "path", tok))
    seen, out = set(), []
    for r in refs:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


class _Tree:
    def __init__(self, root: str, files: list[str]):
        self.root = root
        self.files = set(files)
        self.names = {os.path.basename(f) for f in files}
        self.dirs = {os.path.dirname(f) for f in files}
        for d in list(self.dirs):
            while d:
                d = os.path.dirname(d)
                self.dirs.add(d)

    def exists(self, path: str) -> bool:
        p = os.path.normpath(path).replace(os.sep, "/").rstrip("/")
        if "/" not in p and p in self.names:
            return True  # a bare `setup.py` means "the setup.py file", wherever it is
        return p in self.files or p in self.dirs or os.path.exists(os.path.join(self.root, p))


def _commit_info(root: str, args: list[str]) -> dict | None:
    out = gitutil.git(["log", "-1", "--format=%H%x1f%ad%x1f%an%x1f%s%x1f%b%x1e", "--date=short", *args],
                      cwd=root, check=False)
    if not out.strip():
        return None
    sha, date, author, subject, body = (out.split("\x1e")[0].strip("\n").split("\x1f") + [""] * 5)[:5]
    return {"commit": sha, "date": date, "author": author, "subject": subject, "pr": extract_pr(subject, body)}


class _Deletions:
    """Latest commit that deleted each path (and each directory under it), from one `git log` pass."""

    def __init__(self, root: str):
        self.root = root
        self.by_path: dict[str, str] | None = None

    def find(self, path: str) -> str | None:
        if self.by_path is None:
            self.by_path = {}
            out = gitutil.git(["log", "--no-renames", "--diff-filter=D", "--name-only", "--format=%x1e%H"],
                              cwd=self.root, check=False)
            for rec in out.split("\x1e"):
                lines = [ln for ln in rec.splitlines() if ln.strip()]
                for f in lines[1:]:
                    d = f
                    while d and d not in self.by_path:
                        self.by_path[d] = lines[0]
                        d = os.path.dirname(d)
        return self.by_path.get(path.rstrip("/"))


def _path_removal(root: str, path: str, deletions: _Deletions) -> dict | None:
    """The commit that deleted or renamed `path` (a file or a directory), if it ever existed."""
    p = path.rstrip("/")
    sha = deletions.find(p)
    if not sha:
        return None
    info = _commit_info(root, [sha]) or {}
    # Rename detection needs both sides of the diff, so look at the whole commit, not just this path.
    lines = gitutil.git(["diff", "-M", "--name-status", f"{sha}^", sha], cwd=root, check=False).splitlines()
    for ln in lines:
        cols = ln.split("\t")
        if not (cols[0].startswith("R") and len(cols) == 3):
            continue
        src, dst = cols[1], cols[2]
        if src == p:
            info["renamed_to"] = dst
        elif src.startswith(p + "/") and dst.endswith(src[len(p):]):
            info["renamed_to"] = dst[: -len(src[len(p):])]  # the whole directory moved
        else:
            continue
        break
    return info


def _scripts(root: str, ctx_dir: str) -> tuple[str | None, set[str]]:
    for d in [ctx_dir, ""] if ctx_dir else [""]:
        pj = os.path.join(d, "package.json") if d else "package.json"
        try:
            data = json.loads(gitutil.read_file(root, pj))
        except (OSError, ValueError):
            continue
        return pj, set((data.get("scripts") or {}).keys())
    return None, set()


def _make_targets(root: str, ctx_dir: str) -> tuple[str | None, set[str]]:
    for d in [ctx_dir, ""] if ctx_dir else [""]:
        for name in ("Makefile", "makefile", "GNUmakefile"):
            mf = os.path.join(d, name) if d else name
            try:
                text = gitutil.read_file(root, mf)
            except OSError:
                continue
            if re.search(r"^-?include\s|^%|\s%:", text, re.M):
                return None, set()  # includes or pattern rules: can't know every target, so don't guess
            targets = set()
            for m in re.finditer(r"^([A-Za-z0-9][\w.\- ]*?)\s*::?(?!=)", text, re.M):
                targets.update(m.group(1).split())
            return mf, targets
    return None, set()


def _just_recipes(root: str, ctx_dir: str) -> tuple[str | None, set[str]]:
    for d in [ctx_dir, ""] if ctx_dir else [""]:
        for name in ("justfile", "Justfile", ".justfile"):
            jf = os.path.join(d, name) if d else name
            try:
                text = gitutil.read_file(root, jf)
            except OSError:
                continue
            if re.search(r"^\s*(?:import|mod)\b", text, re.M):
                return None, set()  # recipes from other files: can't know them all, so don't guess
            recipes = set(re.findall(r"^@?([A-Za-z0-9][\w-]*)(?:\s[^:=\n]*)?:(?!=)", text, re.M))
            recipes.update(a for a in re.findall(r"^alias\s+([\w-]+)\s*:=", text, re.M))
            return jf, recipes
    return None, set()


def check(root: str, paths: list[str] | None = None) -> list[Finding]:
    files = gitutil.ls_files(root)
    tree = _Tree(root, files)
    deletions, cache = _Deletions(root), {}
    targets = paths or context_files(root, files)
    findings: list[Finding] = []
    for cf in targets:
        try:
            text = gitutil.read_file(root, cf)
        except OSError:
            continue
        ctx_dir = os.path.dirname(cf)
        pkg, scripts = _scripts(root, ctx_dir)
        mk, make_targets = _make_targets(root, ctx_dir)
        jf, recipes = _just_recipes(root, ctx_dir)
        for line, kind, ref in extract_refs(text):
            if kind == "path":
                if tree.exists(ref) or (ctx_dir and tree.exists(os.path.join(ctx_dir, ref))):
                    continue
                for cand in [ref] + ([os.path.join(ctx_dir, ref)] if ctx_dir else []):
                    if cand not in cache:
                        cache[cand] = _path_removal(root, cand, deletions)
                info = cache[ref] or (ctx_dir and cache[os.path.join(ctx_dir, ref)])
            elif kind == "script":
                if not pkg or ref in scripts:
                    continue
                info = _commit_info(root, ["-S", f'"{ref}":', "--", pkg])
            elif kind == "just":
                if not jf or ref in recipes:
                    continue
                info = _commit_info(root, ["-G", rf"^@?{re.escape(ref)}\b[^:=]*:", "--", jf])
            else:
                if not mk or ref in make_targets:
                    continue
                info = _commit_info(root, ["-G", rf"^{re.escape(ref)}\s*:", "--", mk])
            if not info:
                continue  # never existed here (a URL path, a binary, an alias): not ours to judge
            findings.append(Finding(cf, line, ref, kind, **info))
    return findings


def render_text(findings: list[Finding], checked: list[str]) -> str:
    if not checked:
        return "No agent context files found (AGENTS.md, CLAUDE.md, .cursorrules, .cursor/rules, copilot-instructions.md…)."
    if not findings:
        names = ", ".join(checked) if len(checked) <= 4 else ", ".join(checked[:3]) + f" and {len(checked) - 3} more"
        return f"✓ {len(checked)} context file(s) checked, no stale references: {names}"
    out = []
    for f in findings:
        what = KIND_TEXT[f.kind]
        out.append(f"{f.file}:{f.line}  `{f.ref}` {what}")
        if f.commit:
            pr = f" (PR #{f.pr})" if f.pr and f"#{f.pr}" not in (f.subject or "") else ""
            verb = "renamed" if f.renamed_to else "removed"
            out.append(f"    {verb} in {f.commit[:8]} {f.date} {f.author}: {f.subject}{pr}")
        if f.renamed_to:
            out.append(f"    now `{f.renamed_to}`")
    out.append(f"\n{len(findings)} stale reference(s) in {len({f.file for f in findings})} of {len(checked)} context file(s).")
    return "\n".join(out)


def to_github(findings: list[Finding]) -> str:
    """GitHub Actions workflow commands, so each stale reference shows up inline on the pull request."""
    def esc(s: str) -> str:
        return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    out = []
    for f in findings:
        what = KIND_TEXT[f.kind]
        msg = f"`{f.ref}` {what}"
        if f.commit:
            msg += f" ({'renamed' if f.renamed_to else 'removed'} in {f.commit[:8]}: {f.subject})"
        if f.renamed_to:
            msg += f"; now `{f.renamed_to}`"
        prop = esc(f.file).replace(",", "%2C").replace(":", "%3A")
        out.append(f"::warning file={prop},line={f.line},title=Stale reference::{esc(msg)}")
    return "\n".join(out)


def to_json(findings: list[Finding]) -> str:
    return json.dumps([asdict(f) for f in findings], indent=2)
