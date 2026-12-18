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
                    "ITHACA_PROJECTS": str(self.projects), "ITHACA_ENV_FILE": str(root / "no-env")}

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
        code, out = self.run_editor("hello", env={"ITHACA_MODEL_URL": "http://user:secret@127.0.0.1:9/"})
        self.assertEqual(code, 0)
        hello = json.loads(out)
        self.assertEqual((hello["ithaca_editor"], hello["agent"], hello["protocol"]), (3, "opencode", "acp"))
        self.assertEqual(hello["machine"], "127.0.0.1")
        self.assertEqual(hello["server"], "llama.cpp")
        self.assertFalse(hello["model_up"])
        self.assertNotIn("secret", out)

    def test_status_without_home_models(self):
        code, out = self.run_editor("status")
        status = json.loads(out)
        self.assertEqual((code, status["machine"], status["server"], status["model_up"]), (0, "", "", False))

    def test_status_names_the_agents_model(self):
        cfg = self.home / ".config/opencode"
        cfg.mkdir(parents=True)
        (cfg / "opencode.json").write_text('{"model": "mac/home"}')
        self.assertEqual(json.loads(self.run_editor("status")[1])["model"], "mac/home")

    def test_status_lists_every_model_on_every_machine(self):
        cfg = self.home / ".config/opencode"
        cfg.mkdir(parents=True)
        (cfg / "opencode.json").write_text(json.dumps({
            "model": "mac/home", "enabled_providers": ["mac", "mac2", "ollama"],
            "provider": {"mac": {"name": "Mac 1", "models": {"home": {"name": "Qwen on Mac 1"}}},
                         "mac2": {"name": "Mac 2", "models": {"home": {"name": "Qwen on Mac 2"}}},
                         "ollama": {"name": "Laptop", "models": {"qwen3.5:9b": {"name": "qwen3.5:9b"}, "coder:7b": {}}},
                         "old": {"name": "Gone", "models": {"x": {}}}}}))
        self.assertEqual(json.loads(self.run_editor("status")[1])["models"], [
            {"id": "mac/home", "name": "Qwen on Mac 1", "machine": "Mac 1"},
            {"id": "mac2/home", "name": "Qwen on Mac 2", "machine": "Mac 2"},
            {"id": "ollama/qwen3.5:9b", "name": "qwen3.5:9b", "machine": "Laptop"},
            {"id": "ollama/coder:7b", "name": "coder:7b", "machine": "Laptop"}])

    def test_env_file_fills_in_settings(self):
        env_file = Path(self.tmp.name) / "env"
        env_file.write_text("export ITHACA_OLLAMA_URL=http://laptop:11434\nexport OTHER=no\n")
        status = json.loads(self.run_editor("status", env={"ITHACA_ENV_FILE": str(env_file)})[1])
        self.assertEqual((status["server"], status["machine"]), ("ollama", "laptop"))

    def test_chat_only_starts_inside_the_projects_folder(self):
        outside = Path(self.tmp.name) / "elsewhere"
        outside.mkdir()
        (self.projects / "link").symlink_to(outside)
        for folder in ("/etc", str(outside), "link", "missing", "../elsewhere", str(self.projects / "notes.txt")):
            code, out = self.run_editor("chat", folder)
            self.assertEqual(code, 2, folder)
            self.assertEqual(json.loads(out)["event"], "error", folder)
        message = json.loads(self.run_editor("chat", "/etc")[1])["message"]
        self.assertIn("isn't one of the projects in", message)

    def test_chat_refuses_other_options(self):
        for extra in (["--model", "x"], ["--resume", "abc"], ["--continue"], ["--dangerously-skip-permissions"]):
            code, out = self.run_editor("chat", "alpha", *extra)
            self.assertEqual(code, 2, extra)
            self.assertIn("only a folder", json.loads(out)["message"])

    def test_chat_runs_the_editor_agent_in_the_folder(self):
        fake_home = Path(self.tmp.name) / "ithaca-home"
        (fake_home / "bin").mkdir(parents=True)
        run = fake_home / "bin" / "ith-run"
        run.write_text('#!/bin/sh\nprintf "%s|%s\\n" "$PWD" "$*"\n')
        run.chmod(0o755)
        env = {"ITHACA_HOME": str(fake_home)}
        self.assertEqual(self.run_editor("chat", "alpha/src", env=env), (0, f"{(self.projects / 'alpha' / 'src').resolve()}|editor\n"))
        # The projects folder itself: a question about any project, with all of them in reach.
        self.assertEqual(self.run_editor("chat", str(self.projects), env=env), (0, f"{self.projects.resolve()}|editor\n"))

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
        self.assertEqual(json.loads(self.run_editor("status", env=env)[1])["scratch"], str(home / ".local" / "state" / "ithaca" / "editor" / "scratch"))
        self.assertEqual(self.run_editor("chat", "--scratch", "--continue", env=env)[0], 2)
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

    def test_it_speaks_acp_with_the_same_settings(self):
        self.assertIn("exec opencode acp", self.case)
        self.assertLess(self.case.index("ith-agent-config"), self.case.index("exec opencode acp"))
        for loose in ("dangerously", "--auto", "claude"):
            self.assertNotIn(loose, self.case)

if __name__ == "__main__":
    unittest.main()
