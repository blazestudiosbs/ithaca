"""One-tab mode (ITHACA_TABS=coding), on a real tmux server of its own. Needs the image's /opt/ithaca (run it in a
throwaway container: docker run --rm -v "$PWD/tests:/t" <image> python3 -m unittest discover -s /t -p 'test_coding_tab.py')."""
import os
import shutil
import subprocess
import tempfile
import unittest

BIN = "/opt/ithaca/bin"


@unittest.skipUnless(os.path.exists(f"{BIN}/ith-home") and shutil.which("tmux") and shutil.which("git"),
                     "needs the Ithaca image (its /opt/ithaca) and tmux")
class CodingTab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        projects = os.path.join(t, "projects")
        for name in ("demo", "other"):
            d = os.path.join(projects, name)
            os.makedirs(d)
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        fake = os.path.join(t, "fake-run")
        with open(fake, "w") as fh:
            fh.write("#!/bin/sh\nexec sleep 600\n")
        os.chmod(fake, 0o755)
        self.env = {**os.environ, "TMUX_TMPDIR": t, "XDG_STATE_HOME": os.path.join(t, "state"), "XDG_CONFIG_HOME": os.path.join(t, "conf"),
                    "ITHACA_PROJECTS": projects, "ITHACA_SESSION": "t", "ITHACA_TABS": "coding", "ITHACA_SHELL": "off",
                    "ITHACA_RUN_CMD": fake, "ITHACA_MODEL_URL": "", "ITHACA_OLLAMA_URL": "", "ITHACA_AGENT_SERVICE": "off"}
        self.env.pop("TMUX", None)
        os.makedirs(os.path.join(t, "state", "ithaca"))
        with open(os.path.join(t, "state", "ithaca", "layout"), "w") as fh:
            fh.write("claude demo\nlocal other\n")

    def tearDown(self):
        subprocess.run(["tmux", "kill-server"], env=self.env, capture_output=True)
        self.tmp.cleanup()

    def run_(self, *args, **extra):
        return subprocess.run(list(args), env={**self.env, **extra}, capture_output=True, text=True, timeout=30)

    def windows(self):
        out = self.run_("tmux", "list-windows", "-t", "=t", "-F", "#{@ith_group}|#{@ith_proj}").stdout
        return sorted(line for line in out.splitlines() if line)

    def test_only_coding_starts_and_its_projects_come_back(self):
        self.run_(f"{BIN}/ith-start")
        self.assertEqual(self.windows(), ["agent|demo", "home|"])   # Local AI's project isn't reopened
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "conf", "ithaca", "local-only")))
        self.assertEqual(self.run_("tmux", "list-keys", "-T", "prefix", "c").stdout.strip(), "")   # no shell window key

    def test_other_tabs_cant_be_opened(self):
        self.run_(f"{BIN}/ith-start")
        for tab in ("sidecar", "agents", "shell", "ask", "blackhat", "local"):
            self.run_(f"{BIN}/ith-go", "tab", tab)
        self.run_(f"{BIN}/ith-go", "open", "local", "other")
        self.run_(f"{BIN}/ith-go", "open", "sidecar", "other")
        self.assertEqual(self.windows(), ["agent|demo", "home|"])
        self.run_(f"{BIN}/ith-go", "open", "agent", "other")             # Coding takes any project
        self.assertEqual(self.windows(), ["agent|demo", "agent|other", "home|"])

    def test_the_emergency_shell_only_when_switched_on(self):
        self.run_(f"{BIN}/ith-start", ITHACA_SHELL="on")
        self.run_(f"{BIN}/ith-go", "tab", "shell", ITHACA_SHELL="on")
        self.assertIn("shell|", self.windows())

    def test_the_bar_shows_one_tab(self):
        self.run_(f"{BIN}/ith-start")
        cur = self.run_("tmux", "display", "-p", "-t", "=t:", "#{window_id}").stdout.strip()
        bar = self.run_(f"{BIN}/ith-bar", "tabs", "160", cur, "/").stdout
        self.assertIn("Coding", bar)
        for other in ("Local AI", "Sidecar", "Blackhat", "Shell"):
            self.assertNotIn(other, bar)
        keys = self.run_(f"{BIN}/ith-keys", "opencode", "agent", "160").stdout
        self.assertNotIn("tabs", keys)

    def test_without_the_setting_every_tab_is_there(self):
        self.run_(f"{BIN}/ith-start", ITHACA_TABS="")
        groups = {w.split("|")[0] for w in self.windows()}
        self.assertTrue({"shell", "sidecar", "local"} <= groups, groups)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "conf", "ithaca", "local-only")))


if __name__ == "__main__":
    unittest.main()
