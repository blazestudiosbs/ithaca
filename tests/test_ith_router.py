"""How the Claude tab's router decides between the home models and the real Claude."""
import importlib.machinery
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "bin"


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(BIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


router = load("ith-router")
handoff = load("ith-handoff")
H = router.HANDOFF_TOOL


def use(i, name="Bash"):
    return {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": {}}]}


def result(i, error=False, text="ok"):
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "is_error": error, "content": text}]}


def ask(text):
    return {"role": "user", "content": [{"type": "text", "text": "<system-reminder>ignore me</system-reminder>"},
                                        {"type": "text", "text": text}]}


def body(messages, model="local-main", tools=(H, "Bash")):
    return {"model": model, "max_tokens": 32000, "messages": messages, "tools": [{"name": t} for t in tools]}


class Decisions(unittest.TestCase):
    def setUp(self):
        self.up = patch.object(router, "ollama_up", return_value=True)
        self.up.start()
        patch.object(router, "local_only", return_value=False).start()

    def tearDown(self):
        patch.stopall()

    def test_ordinary_work_stays_local(self):
        self.assertEqual(router.decide(body([ask("add a test"), use(1), result(1)]))["route"], "main")

    def test_background_requests_go_to_the_small_model(self):
        self.assertEqual(router.decide(body([ask("title this")], model="local-small"))["route"], "small")

    def test_three_failures_in_a_row_go_to_claude_with_the_errors(self):
        msgs = [ask("fix the build"), use(1), result(1, True, "E1"), use(2), result(2, True, "E2"), use(3), result(3, True, "E3")]
        decision = router.decide(body(msgs))
        self.assertEqual(decision["route"], "claude")
        args = router.handoff_input(body(msgs), decision)
        self.assertEqual(args["task"], "fix the build")
        self.assertIn("E3", args["notes"])

    def test_a_success_or_a_new_request_resets_the_count(self):
        msgs = [ask("x"), use(1), result(1, True), use(2), result(2, True), use(3), result(3), use(4), result(4, True)]
        self.assertEqual(router.decide(body(msgs))["route"], "main")
        msgs = [ask("x"), use(1), result(1, True), use(2), result(2, True), ask("try another way"), use(3), result(3, True)]
        self.assertEqual(router.decide(body(msgs))["route"], "main")

    def test_failures_before_claude_worked_on_it_dont_count_again(self):
        msgs = [ask("x"), use(1), result(1, True), use(2), result(2, True), use(3), result(3, True),
                use(4, H), result(4, False, "Claude fixed it"), use(5), result(5, True)]
        self.assertEqual(router.decide(body(msgs))["route"], "main")

    def test_asking_for_claude(self):
        self.assertEqual(router.decide(body([ask("!claude refactor the auth module")]))["route"], "claude")
        env_note = {"role": "system", "content": [{"type": "text", "text": "# Environment ..."}]}   # newer Claude Code adds this
        self.assertEqual(router.decide(body([ask("!claude refactor"), env_note]))["route"], "claude")
        args = router.handoff_input(body([ask("!claude refactor the auth module")]), {"reason": "you asked for Claude"})
        self.assertEqual(args["task"], "refactor the auth module")

    def test_laptop_asleep_goes_to_claude_but_never_straight_back(self):
        patch.object(router, "ollama_up", return_value=False).start()
        self.assertEqual(router.decide(body([ask("add a test")]))["route"], "claude")
        after = router.decide(body([ask("add a test"), use(1, H), result(1, False, "Added tests/test_x.py"),
                                    {"role": "system", "content": "# Environment"}]))
        self.assertEqual(after["route"], "text")
        self.assertIn("Added tests/test_x.py", after["text"])

    def test_old_tool_output_is_trimmed_to_fit_and_only_then_claude(self):
        big = "x" * 30000
        msgs = [ask("x")] + sum(([use(i), result(i, text=big)] for i in range(1, 8)), []) + [ask("next")]
        b = body(msgs)
        decision = router.decide(b)
        self.assertEqual(decision["route"], "main")
        self.assertGreater(decision["trimmed"], 0)
        self.assertLess(router.estimate_tokens(b), router.CONTEXT)
        huge = body([ask("y" * 400000)])
        self.assertEqual(router.decide(huge)["route"], "claude")


class LocalOnly(unittest.TestCase):
    """The never-hand-over-to-Claude switch: nothing goes to Claude while it's on."""

    def setUp(self):
        self.up = patch.object(router, "ollama_up", return_value=True)
        self.up.start()
        patch.object(router, "local_only", return_value=True).start()

    def tearDown(self):
        patch.stopall()

    def test_asking_for_claude_gets_a_note_instead(self):
        decision = router.decide(body([ask("!claude refactor the auth module")]))
        self.assertEqual(decision["route"], "text")
        self.assertIn("ith-local-only off", decision["text"])

    def test_a_stuck_job_stays_with_the_home_model(self):
        msgs = [ask("fix the build"), use(1), result(1, True), use(2), result(2, True), use(3), result(3, True)]
        self.assertEqual(router.decide(body(msgs))["route"], "main")

    def test_laptop_asleep_is_an_error_not_claude(self):
        self.up.stop()
        patch.object(router, "ollama_up", return_value=False).start()
        decision = router.decide(body([ask("add a test")]))
        self.assertEqual(decision["route"], "none")
        self.assertIn("local-only", decision["message"])

    def test_too_long_asks_for_compact(self):
        decision = router.decide(body([ask("y" * 400000)]))
        self.assertEqual(decision["route"], "text")
        self.assertIn("/compact", decision["text"])

    def test_the_model_loses_the_handoff_tool_and_is_told_why(self):
        for system in ("You are Claude Code.", [{"type": "text", "text": "You are Claude Code."}], None):
            b = body([ask("x")])
            if system is not None:
                b["system"] = system
            router.without_handoff(b)
            self.assertEqual([t["name"] for t in b["tools"]], ["Bash"])
            self.assertIn("Local-only mode is on", json.dumps(b["system"]))

    def test_the_switch_is_a_file(self):
        patch.stopall()
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "local-only"
            with patch.object(router, "LOCAL_ONLY_FILE", str(flag)):
                self.assertFalse(router.local_only())
                flag.touch()
                self.assertTrue(router.local_only())

    def test_handoff_tool_refuses_without_starting_claude(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "local-only"
            flag.touch()
            with patch.object(handoff, "LOCAL_ONLY_FILE", str(flag)), \
                 patch.object(handoff.subprocess, "run", side_effect=AssertionError("Claude was started")):
                text, failed = handoff.run_claude({"task": "fix it"})
        self.assertTrue(failed)
        self.assertIn("Local-only mode is on", text)


class HandoffTool(unittest.TestCase):
    def setUp(self):
        patch.object(handoff, "LOCAL_ONLY_FILE", "/nonexistent/ithaca/local-only").start()

    def tearDown(self):
        patch.stopall()

    def test_real_claude_never_inherits_the_router_settings(self):
        seen = {}

        def fake_run(cmd, env, **kw):
            seen.update(env=env, cmd=cmd)
            return type("Done", (), {"returncode": 0, "stdout": json.dumps({"result": "Done: edited a.py", "num_turns": 3}), "stderr": ""})()

        env = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:8765", "ANTHROPIC_AUTH_TOKEN": "local", "CLAUDE_CONFIG_DIR": "/x", "HOME": "/home/b"}
        with patch.dict(handoff.os.environ, env, clear=True), patch.object(handoff.subprocess, "run", side_effect=fake_run):
            text, failed = handoff.run_claude({"task": "fix it", "why": "stuck"})
        self.assertFalse(failed)
        self.assertIn("Done: edited a.py", text)
        self.assertEqual(set(seen["env"]), {"HOME"})
        self.assertIn("--permission-mode", seen["cmd"])
        self.assertIn("fix it", seen["cmd"][2])

    def test_model_picker_chooses_the_model(self):
        cmds = []

        def fake_run(cmd, env=None, input=None, **kw):
            cmds.append(cmd)
            if cmd[0] == "picker":
                self.assertIn("refactor auth", input)
                return type("P", (), {"returncode": 0, "stdout": "sonnet\n", "stderr": ""})()
            return type("Done", (), {"returncode": 0, "stdout": json.dumps({"result": "ok"}), "stderr": ""})()

        with patch.dict(handoff.os.environ, {"ITHACA_MODEL_PICKER": "picker --quiet", "HOME": "/h"}, clear=True), \
             patch.object(handoff.subprocess, "run", side_effect=fake_run):
            handoff.run_claude({"task": "refactor auth"})
        self.assertEqual(cmds[-1][-2:], ["--model", "sonnet"])

    def test_a_bad_picker_answer_keeps_the_default(self):
        with patch.dict(handoff.os.environ, {"ITHACA_HANDOFF_MODEL": "opus; rm -rf /"}, clear=True):
            self.assertIsNone(handoff.pick_model({}, {}))
        with patch.dict(handoff.os.environ, {"ITHACA_HANDOFF_MODEL": "sonnet"}, clear=True):
            self.assertEqual(handoff.pick_model({}, {}), "sonnet")


class ModelRules(unittest.TestCase):
    """The owner's QWEN.md rules go to the home models only, counted before the size check."""

    def test_the_main_model_gets_the_rules_after_claude_codes_prompt(self):
        body = {"model": "claude-opus", "system": [{"type": "text", "text": "Claude Code"}], "messages": []}
        router.with_rules(body, "RULES")
        self.assertEqual([b["text"] for b in body["system"]], ["Claude Code", "RULES"])
        body = {"model": "claude-opus", "system": "Claude Code", "messages": []}
        router.with_rules(body, "RULES")
        self.assertEqual(body["system"], "Claude Code\n\nRULES")

    def test_background_requests_and_a_missing_file_add_nothing(self):
        body = {"model": "claude-haiku", "system": "titles", "messages": []}
        router.with_rules(body, "RULES")
        self.assertEqual(body["system"], "titles")
        body = {"model": "claude-opus", "system": "x", "messages": []}
        router.with_rules(body, "")
        self.assertEqual(body["system"], "x")
        with patch.object(router, "RULES_FILE", "/nonexistent/QWEN.md"):
            self.assertEqual(router.model_rules(), "")

    def test_the_repo_rules_are_what_the_container_reads(self):
        self.assertTrue((BIN.parent / "config" / "opencode" / "QWEN.md").read_text().startswith("# QWEN.md"))
        self.assertEqual(router.RULES_FILE, "/opt/ithaca/config/opencode/QWEN.md")


if __name__ == "__main__":
    unittest.main()
