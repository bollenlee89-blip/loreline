import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from loreline import cli, gitutil
from loreline import llm as llm_mod
from loreline.chat import import_chat
from loreline.explain import Explainer
from loreline.github import GitHub, is_bot, linked_issues
from loreline.mcp import handle
from loreline.repo import Repo, extract_pr
from loreline.server import make_handler
from loreline.watch import MARKER, install_hooks, uninstall_hooks

ENV = {**os.environ, "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.com",
       "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "ada@example.com",
       "LORELINE_LLM_PROVIDER": "none", "GITHUB_TOKEN": "", "GH_TOKEN": ""}


def sh(cwd, *args, env=None):
    return subprocess.run(["git", *args], cwd=cwd, env=env or ENV, check=True, capture_output=True, text=True).stdout


def write(root, path, text):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as fh:
        fh.write(text)


class RepoTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.update({"LORELINE_LLM_PROVIDER": "none", "XDG_CONFIG_HOME": tempfile.mkdtemp()})
        cls.root = tempfile.mkdtemp()
        r = cls.root
        sh(r, "init", "-q", "-b", "main")
        write(r, "app/upload.py", "def upload(f):\n    return send(f)\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "Add uploader")
        sh(r, "checkout", "-q", "-b", "retry")
        write(r, "app/upload.py", "def upload(f):\n    for _ in range(3):  # S3 drops ~1% of PUTs\n        if send(f):\n            return True\n")
        sh(r, "commit", "-q", "-am", "Retry uploads three times\n\nS3 occasionally returns 503 under load; see incident notes.")
        sh(r, "checkout", "-q", "main")
        sh(r, "merge", "-q", "--no-ff", "retry", "-m", "Merge pull request #42 from ada/retry\n\nRetry flaky uploads")
        write(r, "README.md", "# demo\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "Add readme (#43)")
        cls.repo = Repo(r, offline=True, quiet=True)
        cls.repo.index()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)


class TestParsing(unittest.TestCase):
    def test_extract_pr(self):
        self.assertEqual(extract_pr("Merge pull request #12 from a/b"), 12)
        self.assertEqual(extract_pr("Fix bug (#981)"), 981)
        self.assertEqual(extract_pr("Plain commit"), None)
        self.assertEqual(extract_pr("x", "See merge request group/proj!77"), 77)

    def test_parse_target(self):
        self.assertEqual(cli.parse_target("a/b.py:12"), ("a/b.py", 12, None))
        self.assertEqual(cli.parse_target("a/b.py:10-20"), ("a/b.py", 10, None))
        self.assertEqual(cli.parse_target("a/b.py:main"), ("a/b.py", None, "main"))
        self.assertEqual(cli.parse_target("a/b.py"), ("a/b.py", None, None))
        self.assertEqual(cli.parse_target("a/b.py#L42"), ("a/b.py", 42, None))
        self.assertEqual(cli.parse_target("https://github.com/psf/requests/blob/main/src/requests/sessions.py#L160"),
                         ("src/requests/sessions.py", 160, None))
        self.assertEqual(cli.parse_target("https://github.com/o/r/blob/3c7baaa/a%20b/c.py#L10-L20"), ("a b/c.py", 10, None))
        self.assertEqual(cli.parse_target("https://gitlab.com/g/sub/r/-/blob/main/x.py#L7-9"), ("x.py", 7, None))
        self.assertEqual(cli.parse_target("https://github.com/o/r/blob/main/x.py"), ("x.py", None, None))
        here = os.getcwd()
        os.chdir(self.root if hasattr(self, "root") else tempfile.mkdtemp())
        try:
            os.makedirs("app", exist_ok=True)
            open("app/y.py", "a").close()
            self.assertEqual(cli.parse_target("https://github.com/o/r/blob/feature/retry/app/y.py#L3"), ("app/y.py", 3, None))
        finally:
            os.chdir(here)
        # With -C the repo is not the working directory: the branch is still told apart from the path.
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, "app"))
        open(os.path.join(repo, "app", "z.py"), "w").close()
        self.assertEqual(cli.parse_target("https://github.com/o/r/blob/feature/retry/app/z.py#L3", repo),
                         ("app/z.py", 3, None))
        self.assertEqual(cli.parse_target("app/z.py", repo), ("app/z.py", None, None))

    def test_linked_issues(self):
        self.assertEqual(linked_issues("Fixes #3, closes #7 and refs #3"), [3, 7])

    def test_github_slug(self):
        self.assertEqual(gitutil.github_slug("git@github.com:o/r.git"), ("o", "r"))
        self.assertEqual(gitutil.github_slug("https://github.com/o/r"), ("o", "r"))
        self.assertIsNone(gitutil.github_slug("https://gitlab.com/o/r"))


class TestIndexAndWhy(RepoTestCase):
    def test_index_counts(self):
        st = self.repo.store.stats()
        self.assertGreaterEqual(st["commits"], 4)
        row = self.repo.store.db.execute("SELECT pr FROM commits WHERE subject='Add readme (#43)'").fetchone()
        self.assertEqual(row["pr"], 43)

    def test_incremental_index(self):
        write(self.root, "NOTES.md", "n\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-q", "-m", "notes")
        res = self.repo.index()
        self.assertEqual(res["new_commits"], 1)
        self.assertEqual(self.repo.index()["new_commits"], 0)

    def test_why_line_finds_commit_and_pr_via_merge(self):
        ev = Explainer(self.repo).why("app/upload.py", 2)
        self.assertIn("range(3)", ev["target"]["text"])
        origin = ev["origin"]
        self.assertEqual(origin["subject"], "Retry uploads three times")
        self.assertEqual(origin["pr"]["number"], 42)  # discovered offline from the merge commit
        self.assertIn("503", Explainer(self.repo).evidence_text(ev))

    def test_why_symbol_and_file(self):
        ex = Explainer(self.repo)
        ev = ex.why("app/upload.py", symbol="upload")
        self.assertEqual(ev["target"]["line"], 1)
        self.assertTrue(ev["commits"])
        ev = ex.why("app/upload.py")
        self.assertEqual(ev["file"]["created"]["subject"], "Add uploader")

    def test_emails_redacted_from_llm_evidence(self):
        ev = Explainer(self.repo).why("app/upload.py", 2)
        ev["commits"][0]["body"] += " contact ada@example.com"
        self.assertNotIn("ada@example.com", Explainer(self.repo).evidence_text(ev))

    def test_ask_search(self):
        res = Explainer(self.repo).ask("why do we retry uploads?")
        self.assertTrue(any("Retry" in s["title"] for s in res["sources"]))
        self.assertIsNone(res["answer"])

    def test_map(self):
        m = Explainer(self.repo).build_map(use_llm=False)
        paths = {e["path"] for e in m["files"]}
        self.assertIn("app/upload.py", paths)

    def test_cli_why_json(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["-C", self.root, "--offline", "why", "app/upload.py:2", "--json", "--no-llm"])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["evidence"]["origin"]["pr"]["number"], 42)


class TestChat(RepoTestCase):
    def test_import_text_links(self):
        sha = self.repo.store.db.execute("SELECT sha FROM commits WHERE subject LIKE 'Retry%'").fetchone()[0]
        path = os.path.join(tempfile.mkdtemp(), "chat.txt")
        with open(path, "w") as fh:
            fh.write(f"2024-01-01 10:00 bob: S3 is flaky, retry in {sha[:8]}\n"
                     "2024-01-01 10:01 ada: agreed, PR #42 has it, touches app/upload.py\n")
        res = import_chat(self.repo, path)
        self.assertEqual(res, {"messages": 2, "linked": 2})
        ev = Explainer(self.repo).why("app/upload.py", 2)
        self.assertTrue(ev["origin"]["chat"])
        self.assertTrue(ev["origin"]["pr"]["chat"])
        self.assertTrue(ev["file"]["chat"])

    def test_all_digit_short_hashes_link(self):
        from loreline.chat import match_sha
        shas = {"1234567890abcdef1234567890abcdef12345678", "12345670ffffffffffffffffffffffffffffffff"}
        self.assertEqual(match_sha("12345678", shas), "1234567890abcdef1234567890abcdef12345678")
        self.assertIsNone(match_sha("1234567", shas))  # ambiguous
        self.assertIsNone(match_sha("2024010", shas))  # just a number

    def test_import_reports_bad_files(self):
        import contextlib
        import io
        d = tempfile.mkdtemp()
        good, bad = os.path.join(d, "good.jsonl"), os.path.join(d, "bad.jsonl")
        with open(good, "w") as fh:
            fh.write('{"text": "merging #42 now"}\n')
        with open(bad, "w") as fh:
            fh.write('{"text": "lost #42"}\n7\n')  # second line isn't a message object
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["-C", self.root, "--offline", "import", os.path.join(d, "nope.txt")]), 2)
            self.assertEqual(cli.main(["-C", self.root, "--offline", "import", bad, good]), 1)
        self.assertIn("nope.txt: no such file", err.getvalue())
        self.assertIn("bad.jsonl: could not import", err.getvalue())
        texts = [r[0] for r in self.repo.store.db.execute("SELECT text FROM messages")]
        self.assertIn("merging #42 now", texts)
        self.assertNotIn("lost #42", texts)

    def test_import_slack(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "eng"))
        with open(os.path.join(d, "eng", "2024-01-01.json"), "w") as fh:
            json.dump([{"user": "U1", "text": "merging #42 now", "ts": "1704100000.0001"}], fh)
        with open(os.path.join(d, "users.json"), "w") as fh:
            json.dump([{"id": "U1", "real_name": "Bob"}], fh)
        self.assertEqual(import_chat(self.repo, d)["linked"], 1)


class TestGitHubEnrichment(RepoTestCase):
    def test_fetch_pr_with_fake_api(self):
        repo = Repo(self.root, quiet=True)
        gh = GitHub("o", "r", "t")
        responses = {
            "/pulls/42": {"number": 42, "title": "Retry flaky uploads", "body": "Fixes #7. S3 503s.",
                          "user": {"login": "ada"}, "html_url": "https://github.com/o/r/pull/42", "state": "closed"},
            "/issues/42/comments?per_page=100": [{"id": 1, "user": {"login": "bob"}, "body": "Why 3?", "created_at": "x"}],
            "/pulls/42/comments?per_page=100": [],
            "/pulls/42/reviews?per_page=100": [{"id": 2, "user": {"login": "cy"}, "body": "3 matches SDK default",
                                                "state": "APPROVED"}],
            "/issues/7": {"number": 7, "title": "Uploads fail randomly", "body": "503 from S3", "user": {"login": "dee"}},
        }
        gh._get = lambda path: responses.get(path)
        repo.__dict__["github"] = gh
        self.assertTrue(repo.fetch_pr(42))
        repo.store.commit()
        ev = Explainer(repo).why("app/upload.py", 2)
        pr = ev["origin"]["pr"]
        self.assertEqual(pr["title"], "Retry flaky uploads")
        self.assertEqual(pr["issues"][0]["title"], "Uploads fail randomly")
        self.assertEqual({m["author"] for m in pr["discussion"]}, {"bob", "cy"})


class TestHooks(RepoTestCase):
    def test_install_uninstall(self):
        install_hooks(self.repo)
        hook = os.path.join(self.repo.git_dir, "hooks", "post-commit")
        self.assertIn(MARKER, open(hook).read())
        install_hooks(self.repo)  # idempotent
        self.assertEqual(open(hook).read().count(MARKER), 1)
        uninstall_hooks(self.repo)
        self.assertFalse(os.path.exists(hook))


class TestMCPAndServer(RepoTestCase):
    def test_mcp(self):
        ex = Explainer(self.repo)
        init = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "loreline")
        tools = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([t["name"] for t in tools["result"]["tools"]], ["loreline_why", "loreline_ask", "loreline_context"])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools["result"]["tools"]))
        res = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "loreline_why", "arguments": {"path": "app/upload.py", "line": 2}}})
        self.assertIn("Retry uploads three times", res["result"]["content"][0]["text"])
        self.assertIsNone(handle(self.repo, ex, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        res = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                     "params": {"name": "loreline_context", "arguments": {}}})
        self.assertIn("No agent context files found", res["result"]["content"][0]["text"])

    def test_mcp_why_accepts_agent_style_arguments(self):
        ex = Explainer(self.repo)

        def why(args):
            res = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                                         "params": {"name": "loreline_why", "arguments": args}})["result"]
            return res.get("isError", False), res["content"][0]["text"]

        for args in ({"path": "app/upload.py", "line": "2"}, {"path": "app/upload.py:2"},
                     {"path": "app/upload.py#L2"}):
            err, text = why(args)
            self.assertFalse(err, (args, text))
            self.assertIn("Retry uploads three times", text)
        self.assertEqual(why({}), (True, "error: loreline_why needs a 'path' argument (a repo-relative file path)"))
        self.assertEqual(why({"path": "app/upload.py", "line": "two"}), (True, "error: 'line' must be a line number, got 'two'"))

    def test_mcp_checks_context_and_ask_arguments(self):
        ex = Explainer(self.repo)

        def call(name, args):
            res = handle(self.repo, ex, {"jsonrpc": "2.0", "id": 10, "method": "tools/call",
                                         "params": {"name": name, "arguments": args}})["result"]
            return res.get("isError", False), res["content"][0]["text"]

        err, text = call("loreline_context", {"files": "app/upload.py"})  # one name, not a list
        self.assertFalse(err, text)
        self.assertIn("1 context file(s) checked", text)
        self.assertEqual(call("loreline_context", {"files": ["nope.md"]}),
                         (True, "error: nope.md is not a file in this repository"))
        self.assertEqual(call("loreline_context", {"files": ["../outside.md"]}),
                         (True, "error: ../outside.md is not a file in this repository"))
        self.assertEqual(call("loreline_ask", {}), (True, "error: loreline_ask needs a 'question' argument"))

    def test_http_api(self):
        httpd = HTTPServer(("127.0.0.1", 0), make_handler(self.repo))
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            files = json.load(urllib.request.urlopen(base + "/api/files"))
            self.assertIn("app/upload.py", files)
            why = json.load(urllib.request.urlopen(base + "/api/why?path=app/upload.py&line=2"))
            self.assertEqual(why["evidence"]["origin"]["pr"]["number"], 42)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/api/file?path=../../etc/passwd")
            self.assertEqual(cm.exception.code, 404)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/api/why?path=app/upload.py&line=abc")
            self.assertEqual(cm.exception.code, 400)
            os.rename(os.path.join(self.root, "README.md"), os.path.join(self.root, "gone.tmp"))
            try:
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + "/api/file?path=README.md")
                self.assertEqual(cm.exception.code, 404)
            finally:
                os.rename(os.path.join(self.root, "gone.tmp"), os.path.join(self.root, "README.md"))
            html = urllib.request.urlopen(base + "/").read().decode()
            self.assertIn("loreline", html)
        finally:
            httpd.shutdown()


class TestEdgeCases(unittest.TestCase):
    def setUp(self):
        os.environ.update({"LORELINE_LLM_PROVIDER": "none", "XDG_CONFIG_HOME": tempfile.mkdtemp()})
        self.root = tempfile.mkdtemp()
        sh(self.root, "init", "-q", "-b", "main")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_web_ui_sees_files_committed_while_running(self):
        write(self.root, "a.py", "x = 1\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-qm", "first")
        repo = Repo(self.root, offline=True, quiet=True)
        repo.index(fetch_prs=False)
        httpd = HTTPServer(("127.0.0.1", 0), make_handler(repo))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            self.assertEqual(json.load(urllib.request.urlopen(base + "/api/file?path=a.py"))["lines"], ["x = 1"])
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/api/file?path=b.py")
            write(self.root, "b.py", "y = 2\n")
            sh(self.root, "add", ".")
            sh(self.root, "commit", "-qm", "second")
            self.assertEqual(json.load(urllib.request.urlopen(base + "/api/file?path=b.py"))["lines"], ["y = 2"])
        finally:
            httpd.shutdown()

    def test_empty_repo_gives_friendly_error(self):
        write(self.root, "a.py", "x = 1\n")
        repo = Repo(self.root, offline=True, quiet=True)
        with self.assertRaisesRegex(gitutil.GitError, "no commits yet"):
            Explainer(repo).why("a.py", 1)

    def test_uncommitted_line(self):
        write(self.root, "a.py", "x = 1\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-q", "-m", "Add a")
        write(self.root, "a.py", "x = 1\ny = 2\n")
        repo = Repo(self.root, offline=True, quiet=True)
        repo.index()
        ev = Explainer(repo).why("a.py", 2)
        self.assertTrue(ev["target"]["uncommitted"])
        self.assertEqual(ev["target"]["text"], "y = 2")
        self.assertEqual(ev["commits"], [])

    def test_renamed_file_history(self):
        write(self.root, "old.py", "x = 1\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-q", "-m", "Create old")
        write(self.root, "old.py", "x = 1\ny = 2\n")
        sh(self.root, "commit", "-q", "-am", "Grow old")
        sh(self.root, "mv", "old.py", "new.py")
        sh(self.root, "commit", "-q", "-m", "Rename to new")
        repo = Repo(self.root, offline=True, quiet=True)
        repo.index()
        f = Explainer(repo).why("new.py")["file"]
        self.assertEqual(f["created"]["subject"], "Create old")
        self.assertEqual(f["commits"], 3)

    def test_ask_ranks_sync_merges_last(self):
        sh(self.root, "commit", "-q", "--allow-empty", "-m", "Add retry for flaky uploads\n\nS3 drops some PUTs.")
        for i in range(3):
            sh(self.root, "commit", "-q", "--allow-empty", "-m", f"Merge branch 'main' into retry-uploads-{i}")
        repo = Repo(self.root, offline=True, quiet=True)
        repo.index()
        hits = repo.store.search("retry uploads", 2)
        self.assertEqual(hits[0]["title"], "Add retry for flaky uploads")

    def test_long_running_servers_see_new_commits(self):
        write(self.root, "a.py", "x = 1\n")
        sh(self.root, "add", ".")
        sh(self.root, "commit", "-q", "-m", "Add a")
        repo = Repo(self.root, offline=True, quiet=True)
        repo.index()
        ex = Explainer(repo)
        httpd = HTTPServer(("127.0.0.1", 0), make_handler(repo))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            self.assertNotIn("b.py", json.load(urllib.request.urlopen(base + "/api/files")))
            write(self.root, "b.py", "y = 2\n")
            sh(self.root, "add", ".")
            sh(self.root, "commit", "-q", "-m", "Add b for the billing fix")
            self.assertIn("b.py", json.load(urllib.request.urlopen(base + "/api/files")))
            res = handle(repo, ex, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "loreline_why", "arguments": {"path": "b.py"}}})
            self.assertIn("billing fix", res["result"]["content"][0]["text"])
            self.assertEqual(repo.store.get_meta("last_indexed_head"), gitutil.head(self.root))
        finally:
            httpd.shutdown()


class TestWhyTargets(RepoTestCase):
    def test_bad_line_or_symbol_is_an_error(self):
        ex = Explainer(self.repo)
        with self.assertRaisesRegex(gitutil.GitError, "start at 1"):
            ex.why("app/upload.py", 0)
        with self.assertRaisesRegex(gitutil.GitError, "no function or class named 'nope'"):
            ex.why("app/upload.py", None, "nope")
        self.assertEqual(ex.why("app/upload.py", None, "upload")["target"]["line"], 1)

    def test_out_of_range_line_and_unknown_file_read_plainly(self):
        ex = Explainer(self.repo)
        n = len(open(os.path.join(self.root, "app/upload.py")).read().splitlines())
        with self.assertRaisesRegex(gitutil.GitError, rf"^app/upload.py has only {n} lines \(asked for line 999\)$"):
            ex.why("app/upload.py", 999)
        with self.assertRaisesRegex(gitutil.GitError, "^app/nope.py is not a file in this repository$"):
            ex.why("app/nope.py", 3)
        self.addCleanup(sh, self.root, "checkout", "--", "app/upload.py")
        with open(os.path.join(self.root, "app/upload.py"), "a") as fh:  # uncommitted lines count too
            fh.write("# one\n# two\n")
        with self.assertRaisesRegex(gitutil.GitError, rf"has only {n + 2} lines"):
            ex.why("app/upload.py", 999)
        self.assertEqual(ex.why("app/upload.py", n + 2)["target"]["text"], "# two")


class TestCLIArguments(unittest.TestCase):
    def test_numeric_options_are_checked(self):
        import contextlib
        import io
        parser = cli.build_parser()
        for argv in (["ask", "x", "-k", "-1"], ["ask", "x", "-k", "0"], ["map", "--limit", "-1"],
                     ["watch", "--interval", "0"], ["watch", "--interval", "nan"], ["serve", "--port", "70000"],
                     ["why", "a.py", "-L", "0"], ["index", "--max", "0"], ["why", "a.py", "--depth", "x"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit, msg=argv) as cm:
                parser.parse_args(argv)
            self.assertEqual(cm.exception.code, 2)
        self.assertEqual(parser.parse_args(["ask", "x", "-k", "3"]).k, 3)
        self.assertEqual(parser.parse_args(["map", "--limit", "0"]).limit, 0)
        self.assertEqual(parser.parse_args(["watch", "--interval", "2.5"]).interval, 2.5)
        self.assertEqual(parser.parse_args(["serve", "--port", "0"]).port, 0)


class BotFilterTest(unittest.TestCase):
    def test_bots_are_detected(self):
        self.assertTrue(is_bot({"login": "codecov-io", "type": "User"}))
        self.assertTrue(is_bot({"login": "dependabot[bot]", "type": "Bot"}))
        self.assertTrue(is_bot({"login": "some-app", "type": "Bot"}))
        self.assertFalse(is_bot({"login": "nateprewitt", "type": "User"}))
        self.assertFalse(is_bot(None))


class TestLLM(unittest.TestCase):
    def test_clean_strips_reasoning(self):
        self.assertEqual(llm_mod.clean("<think>\nhmm, the PR says...\n</think>\n\nIt retries because S3 drops PUTs."),
                         "It retries because S3 drops PUTs.")
        self.assertEqual(llm_mod.clean("Answer [C1].<thinking>x</thinking>"), "Answer [C1].")
        self.assertEqual(llm_mod.clean("<think>cut off mid-thought"), "")
        self.assertEqual(llm_mod.clean("plain answer"), "plain answer")

    def test_base_urls_are_normalised(self):
        self.assertEqual(llm_mod.Ollama("", "http://127.0.0.1:11434/v1", 0, 1).base_url, "http://127.0.0.1:11434")
        self.assertEqual(llm_mod.Ollama("", "localhost:11434/", 0, 1).base_url, "http://localhost:11434")
        compat = lambda url: llm_mod.OpenAICompat("", url, "", 0, 1).base_url  # noqa: E731
        self.assertEqual(compat("http://192.168.1.5:1234"), "http://192.168.1.5:1234/v1")
        self.assertEqual(compat("localhost:8080/"), "http://localhost:8080/v1")
        self.assertEqual(compat("http://localhost:1234/v1"), "http://localhost:1234/v1")
        self.assertEqual(compat("https://openrouter.ai/api/v1"), "https://openrouter.ai/api/v1")
        self.assertEqual(compat("https://api.groq.com/openai/v1/chat/completions"), "https://api.groq.com/openai/v1")
        self.assertEqual(compat("localhost:1234/v1/chat/completions/"), "http://localhost:1234/v1")
        claude = lambda url: llm_mod.Anthropic("", url, "k", 0, 1).base_url  # noqa: E731
        self.assertEqual(claude(""), "https://api.anthropic.com")
        self.assertEqual(claude("https://api.anthropic.com/v1"), "https://api.anthropic.com")
        self.assertEqual(claude("https://api.anthropic.com/v1/messages"), "https://api.anthropic.com")
        self.assertEqual(claude("https://gateway.example.com/anthropic"), "https://gateway.example.com/anthropic")

    def test_bad_responses_become_llm_errors(self):
        replies = iter([b"<html>Sign in</html>", b'{"error": "model \'llama9\' not found"}',
                        b'{"error": {"message": "quota exceeded"}}'])

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(next(replies))

            def log_message(self, *a):
                pass

        httpd = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            m = llm_mod.Ollama("llama9", f"http://127.0.0.1:{httpd.server_port}", 0.2, 5)
            for pattern in ["did not return JSON", "model 'llama9' not found", "quota exceeded"]:
                with self.assertRaisesRegex(llm_mod.LLMError, pattern):
                    m.complete("s", "p")
        finally:
            httpd.shutdown()

    def test_unknown_provider_is_reported(self):
        m = llm_mod.from_config({"llm": {"provider": "olama"}})
        self.assertTrue(m.available())
        with self.assertRaisesRegex(llm_mod.LLMError, "unknown LLM provider 'olama'"):
            m.complete("s", "p")

    def test_openai_compatible_on_another_machine(self):
        lan = llm_mod.from_config({"llm": {"provider": "lmstudio", "base_url": "http://192.168.1.20:1234/v1"}})
        self.assertTrue(lan.available())
        saved = os.environ.pop("OPENAI_API_KEY", None)
        try:
            self.assertFalse(llm_mod.from_config({"llm": {"provider": "openai"}}).available())
        finally:
            if saved is not None:
                os.environ["OPENAI_API_KEY"] = saved

    def test_openai_compatible_reply_is_cleaned(self):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"choices": [{"message": {"content": "<think>reasoning</think>Because of #42."}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            m = llm_mod.from_config({"llm": {"provider": "llamacpp", "base_url": f"http://127.0.0.1:{httpd.server_port}/v1"}})
            self.assertEqual(m.complete("s", "p"), "Because of #42.")
        finally:
            httpd.shutdown()


class TestContext(unittest.TestCase):
    def setUp(self):
        self.root = r = tempfile.mkdtemp()
        sh(r, "init", "-q", "-b", "main")
        write(r, "src/api/client.py", "x = 1\n")
        write(r, "scripts/seed.sh", "echo\n")
        write(r, "package.json", '{"scripts": {"dev": "vite", "lint": "eslint ."}}\n')
        write(r, "Makefile", "build:\n\tcc\nbench:\n\ttrue\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "init")
        sh(r, "mv", "src/api", "src/http")
        sh(r, "commit", "-q", "-m", "Move API client to src/http (#12)")
        sh(r, "rm", "-q", "scripts/seed.sh")
        write(r, "package.json", '{"scripts": {"dev": "vite"}}\n')
        write(r, "Makefile", "build:\n\tcc\n")
        sh(r, "commit", "-q", "-am", "Drop seed script, lint and bench")
        write(r, "AGENTS.md", "# Agents\n"
              "- The client is `src/api/client.py`; see `package.json` and `src/http/`.\n"
              "- Seed with `scripts/seed.sh`, then `npm run lint` and `npm run dev`.\n"
              "- `make bench`, `make build`, `pnpm install`, `https://x.io/a/b.md`, `owner/repo`, `nowhere/at_all.py`.\n"
              "- Do not bring back `scripts/seed.sh`.\n"
              "```bash\npython src/api/client.py --help\n```\n")
        write(r, "web/CLAUDE.md", "Run `./scripts/seed.sh:3` here.\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "docs")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_finds_stale_refs_and_the_commit_that_broke_them(self):
        from loreline import context
        files = gitutil.ls_files(self.root)
        self.assertEqual(context.context_files(self.root, files), ["AGENTS.md", "web/CLAUDE.md"])
        got = {(f.file, f.line, f.kind, f.ref): f for f in context.check(self.root)}
        self.assertEqual(sorted(got), [
            ("AGENTS.md", 2, "path", "src/api/client.py"),
            ("AGENTS.md", 3, "path", "scripts/seed.sh"),
            ("AGENTS.md", 3, "script", "lint"),
            ("AGENTS.md", 4, "make", "bench"),
            ("AGENTS.md", 7, "path", "src/api/client.py"),
            ("web/CLAUDE.md", 1, "path", "scripts/seed.sh"),
        ])
        moved = got[("AGENTS.md", 2, "path", "src/api/client.py")]
        self.assertEqual((moved.renamed_to, moved.pr), ("src/http/client.py", 12))
        self.assertEqual(got[("AGENTS.md", 4, "make", "bench")].subject, "Drop seed script, lint and bench")
        self.assertIsNone(got[("AGENTS.md", 3, "path", "scripts/seed.sh")].renamed_to)

    def test_cli_exit_codes(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["-C", self.root, "context"]), 1)
            self.assertEqual(cli.main(["-C", self.root, "context", "--exit-zero"]), 0)
        self.assertIn("now `src/http/client.py`", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["-C", self.root, "context", "--github"]), 1)
        self.assertIn("::warning file=AGENTS.md,line=2,title=Stale reference::`src/api/client.py` no longer exists",
                      out.getvalue())
        write(self.root, "AGENTS.md", "Use `src/http/client.py`.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["-C", self.root, "context", "--json", os.path.join(self.root, "AGENTS.md")]), 0)
        self.assertEqual(json.loads(out.getvalue()), [])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["-C", self.root, "context", "--json", "AGENTS.md"]), 0)  # relative to -C
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["-C", self.root, "context", "missing.md"]), 2)
            self.assertEqual(cli.main(["-C", self.root, "context", os.path.abspath(__file__)]), 2)
        self.assertIn("is not a file in", err.getvalue())


class TestContextJust(unittest.TestCase):
    def test_removed_just_recipe_is_reported(self):
        from loreline import context
        r = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, r, True)
        sh(r, "init", "-q", "-b", "main")
        write(r, "justfile", "set shell := [\"bash\", \"-c\"]\n\ntest *args:\n    pytest {{args}}\n\n@lint:\n    ruff check\n\n"
                             "alias t := test\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "init")
        write(r, "justfile", "test *args:\n    pytest {{args}}\n\nalias t := test\n")
        sh(r, "commit", "-q", "-am", "Drop lint recipe")
        write(r, "CLAUDE.md", "Run `just test -x`, `just t`, `just lint` and `just --list`.\nThis is just fine.\n")
        sh(r, "add", ".")
        sh(r, "commit", "-q", "-m", "docs")
        found = context.check(r)
        self.assertEqual([(f.line, f.kind, f.ref) for f in found], [(1, "just", "lint")])
        self.assertEqual(found[0].subject, "Drop lint recipe")
        self.assertIn("`lint` is not a justfile recipe", context.render_text(found, ["CLAUDE.md"]))


class TestConfig(unittest.TestCase):
    def test_set_does_not_overwrite_a_broken_file(self):
        from loreline import config
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "config.json")
        config.set_value(path, "llm.model", "qwen3")
        config.set_value(path, "llm.provider", "ollama")
        self.assertEqual(json.load(open(path)), {"llm": {"model": "qwen3", "provider": "ollama"}})
        broken = '{"llm": {"provider": "openai", "api_key": "sk-1",}}'  # trailing comma
        with open(path, "w") as fh:
            fh.write(broken)
        with self.assertRaises(ValueError) as cm:
            config.set_value(path, "llm.model", "gpt-4o")
        self.assertIn("not valid JSON", str(cm.exception))
        self.assertEqual(open(path).read(), broken)  # untouched
        with open(path, "w") as fh:
            json.dump({"llm": "openai"}, fh)
        with self.assertRaises(ValueError):
            config.set_value(path, "llm.model", "gpt-4o")


class TestDocs(unittest.TestCase):
    def test_readmes_only_mention_real_commands_and_flags(self):
        import glob
        import re
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        parser = cli.build_parser()
        subs = next(a for a in parser._actions if a.dest == "cmd").choices
        flags = {o for p in [parser, *subs.values()] for a in p._actions for o in a.option_strings}
        en = open(os.path.join(here, "README.md"), encoding="utf-8").read()
        for path in [os.path.join(here, "README.md"), *sorted(glob.glob(os.path.join(here, "i18n", "README.*.md")))]:
            text = open(path, encoding="utf-8").read()
            for cmd in re.findall(r"`loreline ([a-z][\w-]*)", text):
                self.assertIn(cmd, subs, f"{os.path.basename(path)} mentions `loreline {cmd}`")
            for flag in re.findall(r"`[^`\n]*?(?<![\w-])(--[a-z][\w-]+)", text):
                self.assertIn(flag, flags, f"{os.path.basename(path)} mentions {flag}")
            # Example output must stay in sync with the English README.
            self.assertEqual(re.findall(r"^file: .*$", text, re.M), re.findall(r"^file: .*$", en, re.M), path)


if __name__ == "__main__":
    unittest.main()
