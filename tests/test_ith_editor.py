"""ith-editor: what the desktop editor asks the workspace for, and the headless "editor" agent of ith-run."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
EDITOR = BIN / "ith-editor"


class Editor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.projects = root / "projects"
        (self.projects / "alpha" / "src").mkdir(parents=True)
        (self.projects / "beta").mkdir()
        (self.projects / ".hidden").mkdir()
        (self.projects / "notes.txt").write_text("not a project")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.projects / "alpha")], check=True)
        (self.projects / "alpha" / "new.txt").write_text("x")
        (self.home / ".local/state/ithaca").mkdir(parents=True)
        (self.home / ".config/ithaca").mkdir(parents=True)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "USER": "dev",
                    "ITHACA_PROJECTS": str(self.projects), "ITHACA_ENV_FILE": str(root / "no-env"),
                    "ITHACA_ROUTER_PORT": "1"}   # nothing listens there: status must not hang or fail

    def tearDown(self):
        self.tmp.cleanup()

    def run_editor(self, *args, env=None):
        out = subprocess.run([str(EDITOR), *args], capture_output=True, text=True, env={**self.env, **(env or {})}, timeout=30)
        return out.returncode, out.stdout

    def test_projects_lists_folders_with_git_details(self):
        code, out = self.run_editor("projects")
        self.assertEqual(code, 0)
        found = {p["name"]: p for p in json.loads(out)["projects"]}
        self.assertEqual(sorted(found), ["alpha", "beta"])
        self.assertEqual(found["alpha"]["branch"], "main")
        self.assertEqual(found["alpha"]["changes"], 1)
        self.assertNotIn("branch", found["beta"])

    def test_hello_reports_the_machine_without_secrets(self):
        code, out = self.run_editor("hello", env={"ITHACA_MODEL_URL": "http://user:secret@100.64.0.9:8781/", "ITHACA_MAIN_MODEL": "qwen4"})
        self.assertEqual(code, 0)
        hello = json.loads(out)
        self.assertEqual(hello["ithaca_editor"], 1)
        self.assertEqual(hello["machine"], "100.64.0.9")
        self.assertEqual(hello["server"], "llama.cpp")
        self.assertEqual(hello["model"], "qwen4")
        self.assertEqual(hello["router"], "on")
        self.assertNotIn("secret", out)

    def test_status_without_home_models(self):
        code, out = self.run_editor("status")
        status = json.loads(out)
        self.assertEqual((code, status["router"], status["machine"], status["local_only"]), (0, "off", "", False))

    def test_status_reads_local_only_and_the_last_route(self):
        (self.home / ".config/ithaca/local-only").write_text("")
        log = self.home / ".local/state/ithaca/route.jsonl"
        log.write_text('{"t": "1", "route": "main", "reason": "local first", "tokens": 9}\n'
                       '{"t": "2", "route": "claude", "reason": "you asked for Claude", "tokens": 5, "errors": ["x"]}\n'
                       '{"t": "3", "route": "note", "reason": "images left out"}\nnot json\n')
        status = json.loads(self.run_editor("status", env={"ITHACA_OLLAMA_URL": "http://laptop:11434"})[1])
        self.assertTrue(status["local_only"])
        self.assertEqual(status["server"], "ollama")
        self.assertEqual(status["last_route"], {"t": "2", "route": "claude", "reason": "you asked for Claude", "tokens": 5})

    def test_env_file_fills_in_settings(self):
        env_file = Path(self.tmp.name) / "env"
        env_file.write_text("export ITHACA_MAIN_MODEL=from-file\nexport ITHACA_OLLAMA_URL=http://laptop:11434\nexport OTHER=no\n")
        status = json.loads(self.run_editor("status", env={"ITHACA_ENV_FILE": str(env_file)})[1])
        self.assertEqual((status["model"], status["machine"]), ("from-file", "laptop"))

    def test_chat_only_starts_inside_the_projects_folder(self):
        outside = Path(self.tmp.name) / "elsewhere"
        outside.mkdir()
        (self.projects / "link").symlink_to(outside)
        for folder in ("/etc", str(outside), str(self.projects), "link", "missing", "../elsewhere", str(self.projects / "notes.txt")):
            code, out = self.run_editor("chat", folder)
            self.assertEqual(code, 2, folder)
            self.assertEqual(json.loads(out)["event"], "error", folder)

    def test_chat_refuses_other_options(self):
        for extra in (["--model", "x"], ["--resume"], ["--resume", "abc; rm -rf /"], ["--continue", "more"], ["--dangerously-skip-permissions"]):
            code, out = self.run_editor("chat", "alpha", *extra)
            self.assertEqual(code, 2, extra)
            self.assertIn("--continue or --resume", json.loads(out)["message"])

    def test_chat_runs_the_editor_agent_in_the_folder(self):
        fake_home = Path(self.tmp.name) / "ithaca-home"
        (fake_home / "bin").mkdir(parents=True)
        run = fake_home / "bin" / "ith-run"
        run.write_text('#!/bin/sh\nprintf "%s|%s\\n" "$PWD" "$*"\n')
        run.chmod(0o755)
        env = {"ITHACA_HOME": str(fake_home)}
        self.assertEqual(self.run_editor("chat", "alpha/src", env=env), (0, f"{(self.projects / 'alpha' / 'src').resolve()}|editor\n"))
        sid = "8d371f1a-ab0a-48eb-b4f6-4ab25783a62f"
        self.assertEqual(self.run_editor("chat", str(self.projects / "beta"), "--resume", sid, env=env)[1],
                         f"{(self.projects / 'beta').resolve()}|editor --resume {sid}\n")
        self.assertTrue(self.run_editor("chat", "beta", "--continue", env=env)[1].endswith("|editor --continue\n"))

    def test_chat_without_a_project_runs_in_the_scratch_folder(self):
        fake_home = Path(self.tmp.name) / "ithaca-home"
        (fake_home / "bin").mkdir(parents=True)
        run = fake_home / "bin" / "ith-run"
        run.write_text('#!/bin/sh\nprintf "%s|%s\\n" "$PWD" "$*"\n')
        run.chmod(0o755)
        home = Path(self.tmp.name) / "editor-home"
        home.mkdir()
        env = {"ITHACA_HOME": str(fake_home), "HOME": str(home)}
        scratch = (home / ".local" / "state" / "ithaca" / "editor" / "scratch").resolve()
        self.assertEqual(self.run_editor("chat", "--scratch", env=env), (0, f"{scratch}|editor\n"))
        self.assertEqual(self.run_editor("chat", "--scratch", "--continue", env=env), (0, f"{scratch}|editor --continue\n"))
        self.assertEqual(self.run_editor("chat", "--scratch", "--model", "x", env=env)[0], 2)

    def test_unknown_command_prints_usage(self):
        out = subprocess.run([str(EDITOR), "nonsense"], capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 2)
        self.assertIn("ith-editor chat", out.stderr)


class EditorAgent(unittest.TestCase):
    """ith-run's "editor" case, read as text (the script itself needs the installed workspace)."""
    text = (BIN / "ith-run").read_text()
    case = text.split("  editor)\n", 1)[1].split("  local)\n", 1)[0]

    def test_script_parses(self):
        subprocess.run(["bash", "-n", str(BIN / "ith-run")], check=True)

    def test_it_speaks_the_json_stream_and_lets_the_editor_answer_permissions(self):
        for flag in ("-p", "--input-format stream-json", "--output-format stream-json", "--permission-prompt-tool stdio"):
            self.assertIn(flag, self.case)
        self.assertNotIn("dangerously", self.case)
        self.assertNotIn("bypassPermissions", self.case)

    def test_local_only_is_respected(self):
        order = [self.case.index("if local_first"), self.case.index("elif local_only"), self.case.index("plain_claude")]
        self.assertEqual(order, sorted(order))
        self.assertIn("exit 4", self.case.split("elif local_only", 1)[1].split("else", 1)[0])


if __name__ == "__main__":
    unittest.main()
