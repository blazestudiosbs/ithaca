"""The host-side `ithaca` launcher: present, runnable, and never wipes data."""
import os
import re
import subprocess
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[1] / "ithaca"


class Launcher(unittest.TestCase):
    def test_it_is_an_executable_bash_script(self):
        self.assertTrue(os.access(LAUNCHER, os.X_OK))
        self.assertTrue(LAUNCHER.read_text().startswith("#!/usr/bin/env bash"))
        subprocess.run(["bash", "-n", str(LAUNCHER)], check=True)

    def test_it_never_removes_volumes_or_data(self):
        code = "\n".join(l for l in LAUNCHER.read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertNotRegex(code, r"down\s+-v|--volumes|\brm\s+-rf\b|docker\s+(rm|volume)\b")

    def test_rebuild_and_stop_ask_first(self):
        text = LAUNCHER.read_text()
        self.assertRegex(text, r'rebuild\)\s+_confirm')
        self.assertRegex(text, r'stop\)\s+_confirm')
        self.assertIn("COLORTERM=truecolor", text)

    def test_help_and_unknown_commands(self):
        out = subprocess.run([str(LAUNCHER), "help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertIn("ithaca rebuild", out.stdout)
        self.assertIn("ithaca phone", out.stdout)
        bad = subprocess.run([str(LAUNCHER), "nonsense"], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
