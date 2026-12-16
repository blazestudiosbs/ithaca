"""Restarting ith-router safely, and which home model new Claude windows use (2026-12-16: a Claude window pkilled the
router it was talking through and cut off every window)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESTART = ROOT / "bin" / "ith-router-restart"
HOME_MODEL = ROOT / "bin" / "ith-home-model"
LIB = ROOT / "bin" / "ith-lib"


def lib(conf: str, **env) -> list[str]:
    script = f'. "{LIB}"; ith_router_port; ith_home_model_url'
    clean = {k: v for k, v in os.environ.items() if not k.startswith("ITHACA_")}
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True,
                         env={**clean, "XDG_CONFIG_HOME": conf, "XDG_STATE_HOME": conf, **env})
    return out.stdout.split()


class Scripts(unittest.TestCase):
    def test_they_are_executable_bash(self):
        for path in (RESTART, HOME_MODEL):
            self.assertTrue(os.access(path, os.X_OK), path)
            subprocess.run(["bash", "-n", str(path)], check=True)

    def test_the_restart_runs_apart_and_finds_only_the_router(self):
        text = RESTART.read_text()
        self.assertIn('setsid nohup "$0" --worker', text)          # never in the caller's session
        self.assertIn('pgrep -f "^python3 /opt/ithaca/bin/ith-router --port $port( |\\$)"', text)  # anchored
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotRegex(code, r"\bpkill\b|\bkillall\b")
        self.assertIn("9>&-", text)                                  # the new router doesn't keep the lock
        self.assertIn("started again with its old settings", text)  # rollback

    def test_bad_arguments_are_refused_before_anything_runs(self):
        for args in (["--port", "abc"], ["--model-url", "ftp://x"], ["--model-url", "http://x;rm -rf ~"], ["--nope"]):
            out = subprocess.run(["bash", str(RESTART), *args], capture_output=True, text=True,
                                 env={**os.environ, "PATH": os.environ["PATH"]})
            self.assertNotEqual(out.returncode, 0, args)

    def test_windows_are_told_never_to_stop_the_router(self):
        rules = (ROOT / "config" / "claude" / "local-first.md").read_text()
        self.assertIn("Never stop, kill or restart `ith-router` yourself", rules)
        self.assertIn("ith-router-restart", rules)


class HomeModel(unittest.TestCase):
    def setUp(self):
        self.conf = tempfile.mkdtemp()
        os.makedirs(f"{self.conf}/ithaca")
        self.mac1 = {"ITHACA_MODEL_URL": "http://mac1:8781"}

    def test_without_a_choice_ithaca_s_setting_is_used(self):
        self.assertEqual(lib(self.conf, **self.mac1), ["8767", "http://mac1:8781"])

    def test_the_choice_moves_new_windows_to_that_server_and_port(self):
        Path(f"{self.conf}/ithaca/home-model").write_text("http://mac2:8781 8768\n")
        self.assertEqual(lib(self.conf, **self.mac1), ["8768", "http://mac2:8781"])

    def test_task_windows_keep_their_own_machine(self):
        Path(f"{self.conf}/ithaca/home-model").write_text("http://mac2:8781 8768\n")
        self.assertEqual(lib(self.conf, ITHACA_ROUTER_PORT="8767", **self.mac1), ["8767", "http://mac1:8781"])

    def test_a_broken_file_is_ignored(self):
        for junk in ("mac2 8768\n", "http://mac2:8781 eighty\n", ""):
            Path(f"{self.conf}/ithaca/home-model").write_text(junk)
            self.assertEqual(lib(self.conf, **self.mac1), ["8767", "http://mac1:8781"], junk)


if __name__ == "__main__":
    unittest.main()
