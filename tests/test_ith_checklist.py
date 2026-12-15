"""ith-checklist: the checklist tool every Claude window gets, and the pane that shows it."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(BIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


cl = load("ith-checklist")


class Clean(unittest.TestCase):
    def test_keeps_steps_and_statuses(self):
        data = cl.clean({"title": " Fix  the bar ", "items": [{"step": "Read it", "status": "done"},
                                                              {"step": "Change it", "status": "doing", "note": "x"}]})
        self.assertEqual(data["title"], "Fix the bar")
        self.assertEqual([i["status"] for i in data["items"]], ["done", "doing"])
        self.assertEqual(data["items"][1]["note"], "x")

    def test_forgives_small_model_shapes(self):
        data = cl.clean({"items": json.dumps(["one", {"content": "two", "status": "in_progress"},
                                              {"text": "three", "status": "completed"}])})
        self.assertEqual([(i["step"], i["status"]) for i in data["items"]],
                         [("one", "todo"), ("two", "doing"), ("three", "done")])

    def test_explains_what_is_wrong(self):
        for bad, words in (({}, "non-empty list"), ({"items": [{"status": "todo"}]}, "needs a step"),
                           ({"items": [{"step": "a", "status": "maybe"}]}, "status must be one of")):
            with self.assertRaises(ValueError) as caught:
                cl.clean(bad)
            self.assertIn(words, str(caught.exception))

    def test_limits_size(self):
        data = cl.clean({"items": [{"step": "x" * 500, "status": "todo"}] * 100})
        self.assertEqual(len(data["items"]), cl.MAX_ITEMS)
        self.assertEqual(len(data["items"][0]["step"]), cl.MAX_TEXT)


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(cl, "LISTS", Path(self.tmp.name))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_saved_list_is_shown_while_its_claude_runs(self):
        cl.save("%7", cl.clean({"items": ["a", "b"]}), os.getpid())
        self.assertEqual([i["step"] for i in cl.load("%7")["items"]], ["a", "b"])

    def test_list_of_a_gone_claude_is_not_shown_and_is_tidied(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        cl.save("%3", cl.clean({"items": ["old"]}), dead.pid)
        self.assertIsNone(cl.load("%3"))
        cl.save("%4", cl.clean({"items": ["new"]}), os.getpid())
        self.assertFalse((Path(self.tmp.name) / "3.json").exists())

    def test_call_saves_and_opens_the_pane(self):
        with patch.object(cl, "maybe_open") as opened:
            text, failed = cl.call({"items": [{"step": "a", "status": "done"}, {"step": "b", "status": "doing"}]},
                                   "%9", os.getpid())
        self.assertFalse(failed)
        self.assertIn("1 of 2 done; now: b", text)
        opened.assert_called_once_with("%9")

    def test_call_outside_ithaca_says_why_nothing_shows(self):
        text, failed = cl.call({"items": ["a"]}, "", os.getpid())
        self.assertFalse(failed)
        self.assertIn("isn't running in an Ithaca window", text)

    def test_bad_call_is_an_error_the_model_can_fix(self):
        text, failed = cl.call({"items": []}, "%9", os.getpid())
        self.assertTrue(failed)
        self.assertIn("wasn't updated", text)


class Render(unittest.TestCase):
    def test_marks_wrapping_and_summary(self):
        data = {"title": "Job", "updated": 0, "items": [
            {"step": "done one", "status": "done"},
            {"step": "a long step that needs to wrap onto another line", "status": "doing"},
            {"step": "stuck", "status": "blocked", "note": "needs sudo"}]}
        lines = cl.render(data, 24, plain=True)
        self.assertEqual(lines[0], "Job")
        self.assertIn("1 of 3 done", lines[1])
        self.assertIn("● done one", lines)
        self.assertTrue(any(line.startswith("◐ a long step") for line in lines))
        self.assertIn("✕ stuck", lines)
        self.assertIn("  needs sudo", lines)
        self.assertTrue(all(len(line) <= 24 for line in lines[:-1]))

    def test_empty_pane_explains_itself(self):
        text = " ".join(cl.render(None, 40, plain=True))
        self.assertIn("No checklist yet", text)
        self.assertIn("Alt+L", text)

    def test_theme_colours_are_used(self):
        lines = cl.render({"items": [{"step": "go", "status": "doing"}]}, 40, {"ITH_CYAN": "#38e1ff"})
        self.assertTrue(any("\033[38;2;56;225;255m" in line for line in lines))


class Mcp(unittest.TestCase):
    def test_serves_the_tool_over_stdio(self):
        with tempfile.TemporaryDirectory() as tmp:
            msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                     "params": {"name": "checklist", "arguments": {"items": ["a", "b"]}}}]
            env = {**os.environ, "XDG_STATE_HOME": tmp, "TMUX_PANE": ""}
            env.pop("TMUX", None)
            out = subprocess.run([str(BIN / "ith-checklist"), "serve"], input="\n".join(map(json.dumps, msgs)) + "\n",
                                 capture_output=True, text=True, env=env, timeout=20).stdout
        replies = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(replies[1]["result"]["tools"][0]["name"], "checklist")
        self.assertIn("0 of 2 done", replies[2]["result"]["content"][0]["text"])


class Wiring(unittest.TestCase):
    def test_every_claude_window_gets_the_tool_and_rules(self):
        run = (BIN / "ith-run").read_text()
        self.assertIn('"checklist":{"command":"/opt/ithaca/bin/ith-checklist","args":["serve"]}', run)
        self.assertIn("mcp__handoff__hand_to_claude,mcp__checklist__checklist", run)
        self.assertIn("local-first.md /opt/ithaca/config/claude/ithaca.md", run)
        self.assertIn("agent=plain_claude", run)
        self.assertNotIn("then claude --model", run)
        rules = (ROOT / "config/claude/ithaca.md").read_text()
        self.assertIn("never stop at \"I can't\"", rules)
        self.assertIn("checklist", rules)

    def test_key_does_not_take_claude_codes_thinking_toggle(self):
        conf = (ROOT / "config/tmux.conf").read_text()
        self.assertIn("bind -n M-l run -b \"/opt/ithaca/bin/ith-checklist toggle", conf)
        self.assertNotIn("bind -n M-t", conf)

    def test_bar_buttons_type_into_the_agent_not_the_checklist(self):
        go = (BIN / "ith-go").read_text()
        self.assertIn('send-keys -t "$(agent_pane)"', go)
        self.assertNotIn('send-keys -t "=$ITH_SESSION:" "${range#send:}"', go)


if __name__ == "__main__":
    unittest.main()
