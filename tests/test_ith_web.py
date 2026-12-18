"""ith-web: Ithaca in a browser (for the phone). Installs, starts, stops and prints its sign-in link."""
import os
import socket
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "bin" / "ith-web"

# Stands in for the real server: answers HTTP on the --port it is given.
FAKE_SERVER = """#!/usr/bin/env bash
port=""; while [ $# -gt 0 ]; do [ "$1" = --port ] && port="$2"; shift; done
exec python3 -m http.server --bind 127.0.0.1 "$port"
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class IthWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        (self.home / "projects").mkdir(parents=True)
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "ITHACA_WEB_DIR": str(self.home / "web"),
            "ITHACA_WEB_TOKEN_FILE": str(self.tmp / "web_token"),
            "ITHACA_WEB_INNER_PORT": str(free_port()),
            "ITHACA_WEB_URL": "https://ithaca.example.ts.net:8443",
        }

    def tearDown(self):
        self.run_web("stop")

    def run_web(self, *args):
        return subprocess.run([str(WEB), *args], env=self.env, capture_output=True, text=True, timeout=60)

    def archive(self, with_server=True) -> Path:
        root = self.tmp / "pkg" / "ithaca-web-linux-x64"
        (root / "bin").mkdir(parents=True)
        (root / "product.json").write_text('{"version": "1.150.0", "commit": "c1c08d4bc39a"}')
        if with_server:
            server = root / "bin" / "ithaca-server"
            server.write_text(FAKE_SERVER)
            server.chmod(0o755)
        out = self.tmp / "ithaca-web-linux-x64.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(root, arcname=root.name)
        return out

    def test_it_is_bash_and_parses(self):
        subprocess.run(["bash", "-n", str(WEB)], check=True)
        self.assertIn("ith-web install", self.run_web("help").stdout)

    def test_not_installed(self):
        self.assertIn("installed: no", self.run_web("status").stdout)
        out = self.run_web("start")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("not installed", out.stderr)

    def test_install_start_link_stop(self):
        out = self.run_web("install", str(self.archive()))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Installed Ithaca web 1.150.0", out.stdout)
        self.assertIn("running: yes", self.run_web("status").stdout)
        token = (self.tmp / "web_token").read_text().strip()
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(oct((self.tmp / "web_token").stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.run_web("link").stdout.strip(), f"https://ithaca.example.ts.net:8443/?tkn={token}")
        self.assertEqual(self.run_web("stop").returncode, 0)
        self.assertIn("running: no", self.run_web("status").stdout)

    def test_a_wrong_archive_is_refused_and_nothing_changes(self):
        out = self.run_web("install", str(self.archive(with_server=False)))
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("doesn't contain", out.stderr)
        self.assertFalse((self.home / "web").exists())


if __name__ == "__main__":
    unittest.main()
