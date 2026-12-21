"""ith-mcp-image: the agent's make_image tool, against a fake image machine (sdapi and openai forms)."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
TOOL = BIN / "ith-mcp-image"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


class Fake(BaseHTTPRequestHandler):
    seen: list = []
    picture = PNG
    status = 200

    def log_message(self, *args):
        pass

    def do_GET(self):   # Ollama's /api/ps on the same machine
        data = json.dumps({"models": [{"name": "qwen3.5:9b"}]}).encode()
        Fake.seen.append((self.path, None, None))
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append((self.path, body, self.headers.get("Authorization")))
        if self.path == "/api/generate":
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        if Fake.status != 200:
            self.send_response(Fake.status)
            self.end_headers()
            return
        b64 = base64.b64encode(Fake.picture).decode()
        out = {"images": [b64]} if self.path == "/sdapi/v1/txt2img" else {"data": [{"b64_json": b64}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MakeImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Fake.seen, Fake.picture, Fake.status = [], PNG, 200
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.projects = root / "projects"
        (self.projects / "site").mkdir(parents=True)
        (root / "home").mkdir()
        self.key = root / "image_key"
        self.env = {"PATH": os.environ["PATH"], "HOME": str(root / "home"), "ITHACA_PROJECTS": str(self.projects),
                    "ITHACA_IMAGE_URL": self.url, "ITHACA_IMAGE_KEY_FILE": str(self.key)}

    def tearDown(self):
        self.tmp.cleanup()

    def mcp(self, *messages, env=None):
        lines = "".join(json.dumps(m) + "\n" for m in messages)
        out = subprocess.run([sys.executable, str(TOOL)], input=lines, capture_output=True, text=True,
                             env={**self.env, **(env or {})}, timeout=30)
        return [json.loads(line) for line in out.stdout.splitlines()]

    def make(self, env=None, **arguments):
        (answer,) = self.mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "make_image", "arguments": arguments}}, env=env)
        result = answer["result"]
        return result.get("isError", False), result["content"][0]["text"]

    def test_lists_one_tool(self):
        init, tools = self.mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                               {"jsonrpc": "2.0", "method": "notifications/initialized"},
                               {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in tools["result"]["tools"]], ["make_image"])

    def test_draws_with_the_sdapi_form_and_saves_in_the_project(self):
        self.key.write_text("k3y\n")
        error, text = self.make(prompt="a lighthouse at dusk", save_as="site/assets/hero.png", width=1000, height=600, seed=7)
        self.assertFalse(error, text)
        saved = self.projects / "site" / "assets" / "hero.png"
        self.assertEqual(saved.read_bytes(), PNG)
        self.assertIn(str(saved), text)
        path, body, auth = Fake.seen[0]
        self.assertEqual(path, "/sdapi/v1/txt2img")
        self.assertEqual((body["prompt"], body["width"], body["height"], body["seed"], body["steps"], body["cfg_scale"]),
                         ("a lighthouse at dusk", 992, 592, 7, 8, 1.0))
        self.assertEqual(auth, "Bearer k3y")
        self.assertNotIn("k3y", text)

    def test_openai_form(self):
        error, text = self.make(env={"ITHACA_IMAGE_API": "openai"}, prompt="a cat", save_as=str(self.projects / "site/cat.png"))
        self.assertFalse(error, text)
        path, body, auth = Fake.seen[0]
        self.assertEqual((path, body["size"], body["response_format"], auth), ("/v1/images/generations", "1024x1024", "b64_json", None))

    def test_lets_ollama_go_of_the_gpu_on_the_same_machine(self):
        error, text = self.make(env={"ITHACA_OLLAMA_URL": self.url},
                                prompt="x", save_as="site/a.png")
        self.assertFalse(error, text)
        self.assertEqual([(p, b) for p, b, _ in Fake.seen[:2]],
                         [("/api/ps", None), ("/api/generate", {"model": "qwen3.5:9b", "keep_alive": 0})])
        self.assertEqual(Fake.seen[2][0], "/sdapi/v1/txt2img")

    def test_leaves_ollama_alone_on_another_machine(self):
        error, text = self.make(env={"ITHACA_OLLAMA_URL": "http://192.0.2.1:11434"}, prompt="x", save_as="site/a.png")
        self.assertFalse(error, text)
        self.assertEqual([p for p, _, _ in Fake.seen], ["/sdapi/v1/txt2img"])

    def test_a_jpeg_is_saved_as_jpg(self):
        Fake.picture = JPEG
        error, text = self.make(prompt="x", save_as="site/pic.png")
        self.assertFalse(error, text)
        self.assertTrue((self.projects / "site/pic.jpg").exists())
        self.assertFalse((self.projects / "site/pic.png").exists())

    def test_never_outside_the_projects_or_into_steering_folders(self):
        outside = Path(self.tmp.name) / "outside.png"
        for save_as in (str(outside), "../outside.png", "site/../../outside.png", "loose.png", "site/.git/x.png",
                        "site/.opencode/x.png", ""):
            error, text = self.make(prompt="x", save_as=save_as)
            self.assertTrue(error, save_as)
        self.assertFalse(outside.exists())
        self.assertEqual(Fake.seen, [])   # refused before the machine was asked

    def test_never_over_an_existing_file(self):
        (self.projects / "site/logo.png").write_bytes(b"mine")
        error, text = self.make(prompt="x", save_as="site/logo.png")
        self.assertTrue(error)
        self.assertEqual((self.projects / "site/logo.png").read_bytes(), b"mine")

    def test_no_machine_set_up(self):
        error, text = self.make(env={"ITHACA_IMAGE_URL": ""}, prompt="x", save_as="site/a.png")
        self.assertTrue(error)
        self.assertIn("No image machine", text)

    def test_machine_down_or_refusing(self):
        error, text = self.make(env={"ITHACA_IMAGE_URL": "http://127.0.0.1:9"}, prompt="x", save_as="site/a.png")
        self.assertTrue(error)
        self.assertIn("didn't answer", text)
        Fake.status = 500
        error, text = self.make(prompt="x", save_as="site/b.png")
        self.assertTrue(error)
        self.assertIn("HTTP 500", text)
        self.assertFalse((self.projects / "site/b.png").exists())

    def test_not_a_picture(self):
        Fake.picture = b"<html>nope</html>"
        error, text = self.make(prompt="x", save_as="site/a.png")
        self.assertTrue(error)
        self.assertFalse((self.projects / "site/a.png").exists())


class Settings(unittest.TestCase):
    def test_agent_config_offers_the_tool_only_with_a_machine(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": os.environ["PATH"], "HOME": tmp, "XDG_CONFIG_HOME": tmp, "ITHACA_AGENT_SERVICE": "off",
                   "ITHACA_ENV_FILE": os.path.join(tmp, "none")}
            run = lambda extra: json.loads(subprocess.run([sys.executable, str(BIN / "ith-agent-config"), "--print"],
                                                          capture_output=True, text=True, env={**env, **extra},
                                                          timeout=60).stdout)
            self.assertNotIn("home-image", run({})["mcp"])
            cfg = run({"ITHACA_IMAGE_URL": "http://100.64.0.9:7861"})
            self.assertEqual(cfg["mcp"]["home-image"]["command"], ["/opt/ithaca/bin/ith-mcp-image"])
            self.assertIn({"action": "home-image_*", "resource": "*", "effect": "allow"}, cfg["permissions"])


if __name__ == "__main__":
    unittest.main()
