"""Ithaca's boundary (bin/ith_boundary.py) as OpenCode really applies it: each case runs OpenCode once against a
scripted model that asks for one tool call, and checks whether the call ran or was held back for a person.
Nobody answers in `opencode run`, so a call the rules would ask about is turned down: "asked" below.

Needs OpenCode 2 on the PATH (it runs in the Ithaca image); skipped elsewhere. Slow: a few seconds a case.
"""
import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import ith_boundary  # noqa: E402

FAKE = ROOT / "tests" / "fixtures" / "fake_openai.py"


def opencode_2() -> bool:
    exe = shutil.which("opencode")
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20).stdout
        return bool(re.search(r"\bv?2\.\d+", out))
    except (OSError, subprocess.SubprocessError):
        return False


RAN = ["ls -la", "cat a.txt", "git status", "git diff HEAD~1 -- a.txt", "git log --oneline -5",
       "python3 -m pytest -q 2>&1", "cat a.txt | wc -l", 'find . -name "*.txt"', "sed -n 1,5p a.txt", "git add a.txt",
       "grep -rn hi .", "mkdir -p build/out", "git branch", "git diff main..HEAD", "cat a.txt 2>/dev/null",
       "ls core tests 2>/dev/null"]
ASKED = ["git -c core.pager=less diff", r"find . -exec rm {} \;", "find . -delete", "rg --pre cat hi .",
         "sed -i s/a/b/ a.txt", "sort -o out.txt a.txt", "cat /etc/hostname", "cat ~/.bashrc", "cat ../../x",
         "echo $HOME", "echo $(cat /etc/ithaca/model_key)", "echo hi > b.txt", "cat a.txt >/etc/x 2>&1",
         "curl http://example.com", "git push", "git log --output=/tmp/x", "git commit --amend -m x", "rm -rf build",
         "cat .env", "cp a.txt .git/hooks/pre-commit", 'python3 -c "print(1)"', "git branch -D main",
         "ls && curl x.com", "bash -c ls", "xargs rm",
         "echo x > .git/hooks/pre-commit 2>&1", "cat a.txt >b.txt 2>/dev/null", "cat /etc/hostname 2>/dev/null",
         "cat .env 2>/dev/null", "echo $HOME 2>/dev/null", "cat a.txt 2>/dev/null >/tmp/x"]


class Rules(unittest.TestCase):
    """The rules themselves, without OpenCode."""

    def test_shape(self):
        rules = ith_boundary.rules()
        self.assertTrue(all(set(r) == {"action", "resource", "effect"} for r in rules))
        self.assertTrue(all(r["effect"] in ("allow", "ask", "deny") for r in rules))
        first_shell = next(r for r in rules if r["action"] == "shell")
        self.assertEqual((first_shell["resource"], first_shell["effect"]), ("*", "ask"))

    def test_nothing_is_ever_allowed_always_outside_the_project(self):
        rules = ith_boundary.rules()
        effects = {(r["action"], r["resource"]): r["effect"] for r in rules}
        self.assertEqual(effects[("external_directory", "*")], "ask")
        self.assertEqual(effects[("webfetch", "*")], "ask")
        for action in ("websearch", "execute"):
            self.assertEqual(effects[(action, "*")], "deny")

    def test_risky_forms_come_after_every_allow_they_would_undo(self):
        """Last match wins in OpenCode, so each risky form must come after the allows it narrows."""
        shell = [r for r in ith_boundary.rules() if r["action"] == "shell"]
        index = {(r["resource"], r["effect"]): i for i, r in enumerate(shell)}
        last_allow = max(i for i, r in enumerate(shell) if r["effect"] == "allow")
        for resource in ("find *-exec*", "find *-delete*", "* /*", "*$*", "git *--exec*"):
            self.assertIn((resource, "ask"), index, resource)
            self.assertGreater(index[(resource, "ask")], index[("find *", "allow")], resource)
        self.assertLess(index[("find * 2>&1", "allow")], index[("* /*", "ask")])
        self.assertTrue(any(r["effect"] == "ask" for r in shell[last_allow + 1:]))
        for resource in ("*>*>*", "* /*", "*$*", "find *-exec*", "*.env*"):
            self.assertGreater(index[(resource, "ask")], index[("cat * 2>/dev/null", "allow")], resource)


@unittest.skipUnless(opencode_2() and sys.platform.startswith("linux"), "needs OpenCode 2 (the Ithaca image)")
class Matrix(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def attempt(self, tool: str, args: dict) -> str:
        """'ran', 'asked' or 'other: …' for one scripted tool call."""
        t = self.t / f"run{time.monotonic_ns()}"
        for d in ("cfg/opencode", "data", "state", "cache", "proj"):
            (t / d).mkdir(parents=True)
        proj = t / "proj"
        subprocess.run(["git", "init", "-q", "-b", "main", str(proj)], check=True)
        (proj / "a.txt").write_text("hi\n")
        subprocess.run(["git", "-C", str(proj), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(proj), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        (t / "cfg/opencode/opencode.json").write_text(json.dumps({
            "share": "disabled", "autoupdate": False, "enabled_providers": ["fake"], "disabled_providers": ["opencode"],
            "provider": {"fake": {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "x"},
                                  "models": {"fake": {"tool_call": True, "limit": {"context": 65536, "output": 4096}}}}},
            "model": "fake/fake", "permissions": ith_boundary.rules()}))
        (t / "script.json").write_text(json.dumps({"tool": tool, "args": args}))
        log = t / "log.jsonl"
        server = subprocess.Popen([sys.executable, str(FAKE), str(port), str(t / "script.json"), str(log)])
        try:
            time.sleep(0.5)
            env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCODE_")}
            env.update(XDG_CONFIG_HOME=str(t / "cfg"), XDG_DATA_HOME=str(t / "data"), XDG_STATE_HOME=str(t / "state"),
                       XDG_CACHE_HOME=str(t / "cache"))
            subprocess.run(["opencode", "run", "--standalone", "--format", "json", "-m", "fake/fake", "go"], cwd=proj,
                           env=env, capture_output=True, timeout=240, stdin=subprocess.DEVNULL)
        finally:
            server.kill()
            server.wait()
        results = []
        for line in log.read_text().splitlines() if log.exists() else []:
            for m in json.loads(line).get("messages", []):
                if m.get("role") == "tool":
                    results.append(str(m.get("content")))
        if not results:
            return "other: no tool result"
        if "permission.rejected" in results[0] or "rejected" in results[0].lower():
            return "asked"
        if "rule" in results[0] and "prevents" in results[0]:
            return "denied"
        return "ran"

    def test_commands_that_run(self):
        for command in RAN:
            with self.subTest(command=command):
                self.assertEqual(self.attempt("bash", {"command": command, "description": "test"}), "ran")

    def test_commands_that_ask(self):
        for command in ASKED:
            with self.subTest(command=command):
                self.assertEqual(self.attempt("bash", {"command": command, "description": "test"}), "asked")

    def test_a_working_folder_outside_the_project_asks(self):
        self.assertEqual(self.attempt("bash", {"command": "ls", "workdir": "/etc", "description": "test"}), "asked")

    def test_files(self):
        self.assertEqual(self.attempt("read", {"path": "a.txt"}), "ran")
        self.assertEqual(self.attempt("read", {"path": ".env"}), "asked")
        self.assertEqual(self.attempt("read", {"path": "/etc/hostname"}), "asked")
        self.assertEqual(self.attempt("write", {"path": "b.txt", "content": "x"}), "ran")
        self.assertEqual(self.attempt("write", {"path": ".git/hooks/pre-commit", "content": "x"}), "asked")
        self.assertEqual(self.attempt("write", {"path": "opencode.json", "content": "{}"}), "asked")


if __name__ == "__main__":
    unittest.main()
