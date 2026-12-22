"""The agent's plumbing without a real OpenCode: its settings (ith-agent-config), the scrubber for text leaving Ithaca
(ith-voice), the watcher (ith-agent-watch) and answers from your phone (ith-answer), with OpenCode's API faked."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))


def load(name: str):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(BIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class EnvFile(unittest.TestCase):
    def test_ssh_callers_get_the_container_settings_without_overriding(self):
        import ith_agent
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "env")
            Path(path).write_text("export ITHACA_MODEL_URL_2=http://127.0.0.1:9\nexport ITHACA_X=new\nexport PATH=/evil\n")
            with patch.dict(os.environ, {"ITHACA_X": "kept"}):
                os.environ.pop("ITHACA_MODEL_URL_2", None)
                path_before = os.environ["PATH"]
                ith_agent.load_env(path)
                self.assertEqual(os.environ["ITHACA_MODEL_URL_2"], "http://127.0.0.1:9")
                self.assertEqual(os.environ["ITHACA_X"], "kept")
                self.assertEqual(os.environ["PATH"], path_before)


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"PATH": os.environ["PATH"], "HOME": self.tmp.name, "XDG_CONFIG_HOME": self.tmp.name,
                    "ITHACA_MODEL_URL": "http://127.0.0.1:9", "ITHACA_MODEL_KEY_FILE": "/nonexistent/key",
                    "ITHACA_AGENT_SERVICE": "off"}

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, *args, **env):
        out = subprocess.run([str(BIN / "ith-agent-config"), *args], capture_output=True, text=True,
                             env={**self.env, **env}, timeout=60)
        return out.returncode, out.stdout

    def written(self):
        return json.loads((Path(self.tmp.name) / "opencode" / "opencode.json").read_text())

    def test_home_machines_only(self):
        code, _ = self.config()
        self.assertEqual(code, 0)
        cfg = self.written()
        self.assertEqual(cfg["model"], "mac/home")
        self.assertEqual(cfg["share"], "disabled")
        self.assertEqual(cfg["disabled_providers"], ["opencode"])
        self.assertEqual(cfg["enabled_providers"], ["mac"])
        mac = cfg["provider"]["mac"]
        self.assertEqual(mac["options"]["baseURL"], "http://127.0.0.1:9/v1")
        self.assertEqual(mac["options"]["apiKey"], "{file:/nonexistent/key}")   # the key itself is never copied in
        self.assertTrue(mac["models"]["home"]["tool_call"])
        # no fixed compaction model: each session is summarised on its own machine; the plugin turns thinking off
        self.assertEqual(list(mac["models"]), ["home"])
        self.assertNotIn("agent", cfg)
        self.assertEqual([Path(p).name for p in cfg["plugins"]], ["own-mac-summaries"])
        self.assertTrue((Path(cfg["plugins"][0]) / "index.js").is_file())
        self.assertNotIn("options", mac["models"]["home"])   # ordinary turns keep thinking
        self.assertTrue(cfg["permissions"])
        self.assertEqual(oct((Path(self.tmp.name) / "opencode" / "opencode.json").stat().st_mode & 0o777), "0o600")

    def test_other_providers_and_old_rules_are_dropped(self):
        path = Path(self.tmp.name) / "opencode" / "opencode.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"provider": {"anthropic": {}, "ollama": {"models": {"q": {}}}},
                                    "permission": {"bash": "allow"}, "model": "anthropic/claude", "theme": "x"}))
        self.config()
        cfg = self.written()
        self.assertEqual(sorted(cfg["provider"]), ["mac", "ollama"])
        self.assertTrue(cfg["provider"]["ollama"]["models"]["q"]["tool_call"])
        self.assertNotIn("permission", cfg)
        self.assertEqual(cfg["model"], "mac/home")
        self.assertEqual(cfg["theme"], "x")

    def test_an_earlier_fixed_summary_model_is_dropped(self):
        path = Path(self.tmp.name) / "opencode" / "opencode.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"agent": {"compaction": {"model": "mac/home-quick"}, "mine": {"mode": "primary"}},
                                    "plugins": ["/old/own-mac-summaries", "my-plugin"]}))
        self.config()
        cfg = self.written()
        self.assertEqual(cfg["agent"], {"mine": {"mode": "primary"}})
        self.assertEqual([Path(p).name for p in cfg["plugins"]], ["my-plugin", "own-mac-summaries"])

    def test_a_gone_machine_never_leaves_a_hosted_default(self):
        path = Path(self.tmp.name) / "opencode" / "opencode.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"model": "mac/home"}))
        self.config(ITHACA_MODEL_URL="")
        self.assertNotIn("model", self.written())
        self.assertNotIn("agent", self.written())   # no Mac: no compaction model pointing at one

    def test_every_home_machine_and_every_laptop_model(self):
        # A fake Ollama on the laptop with two chat models and an embedding model.
        import http.server
        import threading

        class Tags(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps({"models": [{"name": "qwen3.5:9b"}, {"name": "coder:7b"}, {"name": "nomic-embed"}]}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tags)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        laptop = f"http://127.0.0.1:{server.server_port}"
        conf = Path(self.tmp.name) / "ithaca"
        conf.mkdir()
        (conf / "machines.json").write_text(json.dumps([{"id": "llama-a2f11ba8", "kind": "llamacpp",
                                                         "url": "http://saras-macbook-air.tail1.ts.net:8781"}]))
        self.config(ITHACA_MODEL_URL_2="http://127.0.0.1:8", ITHACA_OLLAMA_URL=laptop)
        cfg = self.written()
        self.assertEqual(cfg["enabled_providers"], ["llama-a2f11ba8", "mac", "mac2", "ollama"])
        names = {pid: (p["name"], sorted(p["models"])) for pid, p in cfg["provider"].items()}
        self.assertEqual(names, {"mac": ("Mac 1", ["home"]), "mac2": ("Mac 2", ["home"]),
                                 "llama-a2f11ba8": ("saras-macbook-air", ["home"]),
                                 "ollama": ("Laptop", ["coder:7b", "qwen3.5:9b"])})
        self.assertTrue(cfg["provider"]["ollama"]["models"]["coder:7b"]["tool_call"])

    def test_provider_for_a_new_machine(self):
        code, out = self.config("--provider", "ollama", "http://127.0.0.1:7")
        self.assertEqual(code, 0)
        self.assertTrue(out.strip().startswith("ollama-"))
        self.assertEqual(self.config("--provider", "ollama", "http://127.0.0.1:7")[1], out)   # same id again
        self.assertIn(out.strip(), self.written()["provider"])
        self.assertEqual(self.config("--provider", "llamacpp", "http://127.0.0.1:9")[1].strip(), "mac")
        self.assertEqual(self.config("--provider", "claude", "http://x")[0], 2)
        self.assertEqual(self.config("--provider", "llamacpp", "http://x;rm")[0], 2)


class Scrub(unittest.TestCase):
    def setUp(self):
        self.voice = load("ith-voice")

    def test_secrets_links_and_pictures(self):
        token = "Zx9" + "q" * 40
        text = (f"token={token} and ghp_{'a' * 30} key sk-{'b' * 20}. See ![shot](http://evil/x.png) and "
                f"[the docs](https://evil.example/?q=1). Kept: /home/dev/projects/alpha/src/main.py and abc123def")
        out = self.voice.scrub(text, ["my-own-secret-value"])
        for gone in (token, "ghp_", "sk-b", "evil", "http"):
            self.assertNotIn(gone, out)
        self.assertIn("(picture: shot)", out)
        self.assertIn("the docs", out)
        self.assertIn("/home/dev/projects/alpha/src/main.py", out)
        self.assertEqual(self.voice.scrub("x my-own-secret-value y", ["my-own-secret-value"]), "x [secret left out] y")

    def test_event_keeps_only_known_fields(self):
        with patch.object(self.voice, "secret_values", lambda: []):
            out = self.voice.clean_event({"agent": "opencode", "pane": "%3", "kind": "question", "question": "q",
                                          "fingerprint": "f", "extra": "no",
                                          "questions": [{"question": "Which?", "options": [{"label": "A", "value": "a"}]}]})
        self.assertNotIn("extra", out)
        self.assertEqual(out["questions"][0]["options"], [{"label": "A", "description": ""}])

    def test_permission_details_for_vera(self):
        with patch.object(self.voice, "secret_values", lambda: ["hunter22secret"]):
            out = self.voice.clean_event({"agent": "opencode", "pane": "%3", "kind": "permission", "fingerprint": "per_x",
                                          "action": "shell; rm", "resources": ["cat notes.md", "echo hunter22secret", 5],
                                          "task": "fdc5e2a257"})
            bad = self.voice.clean_event({"pane": "%3", "kind": "permission", "task": "../../x"})
        self.assertEqual(out["action"], "shellrm")
        self.assertEqual(out["resources"], ["cat notes.md", "echo [secret left out]"])
        self.assertEqual(out["task"], "fdc5e2a257")
        self.assertNotIn("task", bad)


class FakeAgent:
    """Stands in for ith_agent's calls to OpenCode."""

    def __init__(self):
        self.live, self.asks, self.questions, self.replies, self.prompts = set(), {}, {}, [], []

    def install(self, module):
        return [patch.object(module, name, getattr(self, name)) for name in
                ("running", "permissions", "forms", "reply_permission", "reply_form", "cancel_form", "prompt", "last_reply")]

    def running(self):
        return set(self.live)

    def permissions(self, sid):
        return list(self.asks.get(sid, []))

    def forms(self, sid):
        return list(self.questions.get(sid, []))

    def reply_permission(self, sid, rid, allow, message=""):
        self.replies.append(("permission", sid, rid, allow))

    def reply_form(self, sid, fid, answer):
        self.replies.append(("form", sid, fid, answer))

    def cancel_form(self, sid, fid):
        self.replies.append(("cancel", sid, fid))

    def prompt(self, sid, text, queue=True):
        self.prompts.append((sid, text))

    def last_reply(self, sid):
        return "All done: tests pass."


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_STATE_HOME"] = self.tmp.name
        import ith_agent
        self.ith_agent = ith_agent
        self.patches = [patch.object(ith_agent, "STATE_DIR", os.path.join(self.tmp.name, "ithaca"))]
        self.fake = FakeAgent()
        self.patches += self.fake.install(ith_agent)
        for p in self.patches:
            p.start()
        self.watch = load("ith-agent-watch")
        self.sent = []
        self.patches += [patch.object(self.watch, "windows", lambda: {"alpha": {"pane": "%5", "project": "alpha", "group": "agent"}}),
                         patch.object(self.watch, "background", lambda *a, **k: None),
                         patch.object(self.watch, "voice", self.sent.append),
                         patch.object(self.watch.subprocess, "run", lambda *a, **k: None),
                         patch.object(self.watch, "follow", lambda wins: None)]
        for p in self.patches[-5:]:
            p.start()
        ith_agent.write_state("alpha", "session", "ses_abcdefgh1234")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        os.environ.pop("XDG_STATE_HOME", None)
        self.tmp.cleanup()

    def test_states_questions_and_the_end_of_a_turn(self):
        w = self.watch.Watcher()
        sid = "ses_abcdefgh1234"
        self.fake.live = {sid}
        w.tick()
        self.assertEqual(self.ith_agent.read_state("alpha", "state"), "working")
        self.fake.asks = {sid: [{"id": "per_1", "action": "shell", "resources": ["git push"]}]}
        w.tick()
        self.assertEqual(self.ith_agent.read_state("alpha", "state"), "waiting")
        self.assertEqual([(e["kind"], e["fingerprint"], e["pane"]) for e in self.sent], [("permission", "per_1", "%5")])
        self.assertIn("git push", self.sent[0]["detail"][0])
        w.tick()
        self.assertEqual(len(self.sent), 1)   # told once
        self.fake.asks = {}
        self.fake.questions = {sid: [{"id": "frm_1", "title": "Format", "fields": [
            {"key": "fmt", "title": "Which format?", "type": "string",
             "options": [{"value": "csv", "label": "CSV"}, {"value": "json", "label": "JSON"}]}]}]}
        w.tick()
        self.assertEqual([e["kind"] for e in self.sent[1:]], ["question", "resolved"])
        self.assertEqual(self.sent[1]["questions"][0]["options"][1]["label"], "JSON")
        self.fake.questions, self.fake.live = {}, set()
        self.ith_agent.write_state("alpha", "turn", "1")   # a turn that took long
        w.tick()
        self.assertEqual(self.ith_agent.read_state("alpha", "state"), "idle")
        self.assertEqual([e["kind"] for e in self.sent[3:]], ["resolved", "finished"])
        self.assertEqual(self.sent[-1]["question"], "All done: tests pass.")

    def test_a_window_follows_the_conversation_it_is_really_on(self):
        # A new conversation started inside OpenCode, or one saved under no name, used to leave the window's key on
        # an old session, so its asks never reached Command Center.
        sessions = [{"id": "ses_oldoldold1234", "location": {"directory": "/w/alpha/agent"}, "time": {"updated": 10}},
                    {"id": "ses_newnewnew1234", "location": {"directory": "/w/alpha/agent"}, "time": {"updated": 30}},
                    {"id": "ses_childchild1234", "parentID": "ses_newnewnew1234",
                     "location": {"directory": "/w/alpha/agent"}, "time": {"updated": 40}},
                    {"id": "ses_elsewhere1234", "location": {"directory": "/w/beta/agent"}, "time": {"updated": 50}}]
        wins = {"alpha": {"pane": "%5", "project": "alpha", "group": "agent", "dir": "/w/alpha/agent"},
                "alpha~task-1": {"pane": "%6", "project": "alpha", "group": "task", "dir": "/w/alpha/agent"}}
        self.ith_agent.write_state("alpha~task-1", "session", "ses_tasktask1234")
        with patch.object(self.ith_agent, "api", lambda *a, **k: {"data": sessions}):
            follow = load("ith-agent-watch").follow
            follow(wins)
        self.assertEqual(self.ith_agent.session_of("alpha"), "ses_newnewnew1234")
        self.assertEqual(self.ith_agent.session_of("alpha~task-1"), "ses_tasktask1234")   # tasks keep their own

    def test_a_form_without_choices_stays_on_screen(self):
        self.assertEqual(self.watch.form_questions({"fields": [{"key": "name", "type": "string"}]}), [])
        qs = self.watch.form_questions({"title": "T", "fields": [{"key": "ok", "title": "Go on?", "type": "boolean"}]})
        self.assertEqual([o["label"] for o in qs[0]["options"]], ["Yes", "No"])


class Answer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        import ith_agent
        self.ith_agent = ith_agent
        self.fake = FakeAgent()
        self.patches = [patch.object(ith_agent, "STATE_DIR", self.tmp.name), *self.fake.install(ith_agent)]
        for p in self.patches:
            p.start()
        self.ans = load("ith-answer")
        self.patches.append(patch.object(self.ans, "window_key", lambda pane: "alpha" if pane == "%5" else ""))
        self.patches[-1].start()
        ith_agent.write_state("alpha", "session", "ses_abcdefgh1234")
        self.sid = "ses_abcdefgh1234"

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def run_answer(self, fingerprint, request, pane="%5"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.ans.answer(pane, fingerprint, request)
        return json.loads(buf.getvalue())

    def test_permissions_only_once_or_no(self):
        self.fake.asks = {self.sid: [{"id": "per_1"}]}
        self.assertTrue(self.run_answer("per_1", {"action": "choose", "key": "1"})["ok"])
        self.assertTrue(self.run_answer("per_1", {"action": "choose", "key": "2"})["ok"])
        self.assertTrue(self.run_answer("per_1", {"action": "escape"})["ok"])
        self.assertFalse(self.run_answer("per_1", {"action": "choose", "key": "3"})["ok"])
        self.assertEqual([r[3] for r in self.fake.replies], [True, False, False])

    def test_a_changed_question_is_not_answered(self):
        self.fake.asks = {self.sid: [{"id": "per_2"}]}
        self.assertFalse(self.run_answer("per_1", {"action": "choose", "key": "1"})["ok"])
        self.assertFalse(self.run_answer("per_2", {"action": "choose", "key": "1"}, pane="%9")["ok"])
        self.assertEqual(self.fake.replies, [])

    def test_questions_by_number(self):
        self.fake.questions = {self.sid: [{"id": "frm_1", "fields": [
            {"key": "fmt", "type": "string", "options": [{"value": "csv", "label": "CSV"}, {"value": "json", "label": "JSON"}]},
            {"key": "go", "type": "boolean"}]}]}
        self.assertTrue(self.run_answer("frm_1", {"action": "answer_questions", "choices": ["2", "1"]})["ok"])
        self.assertEqual(self.fake.replies, [("form", self.sid, "frm_1", {"fmt": "json", "go": True})])
        self.assertFalse(self.run_answer("frm_1", {"action": "answer_questions", "choices": ["3", "1"]})["ok"])
        self.assertFalse(self.run_answer("frm_1", {"action": "answer_questions", "choices": ["1"]})["ok"])

    def test_typing_only_when_nothing_is_asked(self):
        self.assertTrue(self.run_answer("x", {"action": "type", "text": "carry on\x1b[2J"})["ok"])
        self.assertEqual(self.fake.prompts, [(self.sid, "carry on [2J")])
        self.fake.asks = {self.sid: [{"id": "per_1"}]}
        self.assertFalse(self.run_answer("x", {"action": "type", "text": "more"})["ok"])

    def test_only_home_machines_run_tasks(self):
        self.assertEqual(self.ans.machine_model({"kind": "claude", "url": "http://x:1"})[0], "")
        self.assertEqual(self.ans.machine_model({"kind": "llamacpp", "url": "not a url"})[0], "")


if __name__ == "__main__":
    unittest.main()
