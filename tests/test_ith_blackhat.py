"""The Blackhat screen: what the sub-agents' output means, how a job's events become the Tasks and Live panes,
and the text layout it draws with."""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

BIN = Path(__file__).resolve().parent.parent / "bin"


def load_blackhat(state):
    env = {"XDG_STATE_HOME": state, "ITHACA_MAIN_MODEL": "qwen3.5:9b", "ITHACA_OLLAMA_URL": ""}
    with patch.object(sys, "argv", ["ith-blackhat"]), patch.dict(os.environ, env):
        loader = importlib.machinery.SourceFileLoader("ith_blackhat", str(BIN / "ith-blackhat"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
    return module


class FakeJob:
    def __init__(self, steps, branch=""):
        self.id = "20261208-120000"
        self.record = {"steps": steps, "copy": {"branch": branch} if branch else {}}


class BlackhatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bh = load_blackhat(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_it_runs_on_ith_ask_in_blackhat_mode(self):
        self.assertTrue(self.bh.A.BLACKHAT)
        self.assertTrue(self.bh.A.ASK_DIR.endswith("blackhat"))

    def test_opencode_lines_are_read_as_actions(self):
        c = self.bh.classify
        self.assertEqual(c("→ Read calc.py")[0], "read")
        self.assertEqual(c("← Edit calc.py")[0], "edit")
        self.assertEqual(c("✗ Edit calc.py failed")[0], "fail")
        self.assertEqual(c("$ python3 -m unittest")[0], "cmd")
        self.assertEqual(c("$ npm test   (Blackhat's own check)")[0], "check")
        self.assertEqual(c("+    return a + b")[0], "add")
        self.assertEqual(c("-    return a - b")[0], "del")
        self.assertEqual(c("> build · huihui_ai/qwen3-abliterated:8b")[0], "turn")
        self.assertEqual(self.bh.action("edit", "← Edit calc.py"), "Edit calc.py")
        self.assertEqual(self.bh.action("check", "$ npm test   (Blackhat's own check)"), "running npm test")

    def test_thinking_lasts_until_the_next_tool_or_blank_line(self):
        c, state, kinds = self.bh.classify, False, []
        for line in ("Thinking: the add function subtracts,", "so I change it.", "→ Read calc.py", "plain text"):
            kind, state = c(line, state)
            kinds.append(kind)
        self.assertEqual(kinds, ["think", "think", "read", "text"])
        self.assertFalse(self.bh.A.is_thinking("", True))

    def test_a_job_becomes_agents_with_states_actions_and_checks(self):
        board = self.bh.Board()
        job = FakeJob([{"title": "Notes", "kind": "text"}, {"title": "Fix add", "kind": "code"}], "ithaca/blackhat-x")
        board.on_job(job, {"t": "job", "goal": "fix it", "steps": ["Notes", "Fix add"], "at": 100.0})
        self.assertEqual([s["status"] for s in board.job["steps"]], ["waiting", "waiting"])
        board.on_job(job, {"t": "step", "i": 0, "n": 2, "title": "Notes", "kind": "text", "model": "dolphin3:8b"})
        board.on_job(job, {"t": "think", "s": "hmm, "})
        board.on_job(job, {"t": "think", "s": "let me see"})
        board.on_job(job, {"t": "text", "s": "the notes\n"})
        board.on_job(job, {"t": "stepdone", "i": 0, "ok": True, "why": ""})
        board.on_job(job, {"t": "step", "i": 1, "n": 2, "title": "Fix add  [code]", "kind": "code", "model": "coder"})
        self.assertIn("Sub-agent 2/2", board.activity)
        board.on_job(job, {"t": "text", "s": "→ Read calc.py\n← Edit calc.py\n"})
        step = board.job["steps"][1]
        self.assertEqual(step["status"], "running")
        self.assertEqual(step["last"], "Edit calc.py")
        self.assertEqual([k for k, _ in step["actions"]], ["read", "edit"])
        board.on_job(job, {"t": "check", "i": 1, "cmd": "python3 -m unittest", "state": "failed", "attempt": 1})
        board.on_job(job, {"t": "check", "i": 1, "cmd": "python3 -m unittest", "state": "passed", "attempt": 2})
        board.on_job(job, {"t": "stepdone", "i": 1, "ok": True, "why": ""})
        board.on_job(job, {"t": "end", "status": "done"})
        self.assertEqual(board.job["status"], "done")
        self.assertEqual(board.job["steps"][1]["check"], ("python3 -m unittest", "passed", 2))
        self.assertEqual(board.job["branch"], "ithaca/blackhat-x")
        live = [text for _, text in board.live]
        self.assertIn("✻ hmm, let me see", live)                 # thinking kept together on its own line
        self.assertIn("the notes", live)
        self.assertTrue(any("Sub-agent 2/2: Fix add" in line for line in live))

    def test_a_stopped_job_marks_the_unfinished_agents(self):
        board = self.bh.Board()
        job = FakeJob([{"title": "a"}, {"title": "b"}, {"title": "c"}])
        board.on_job(job, {"t": "job", "goal": "g", "steps": ["a", "b", "c"]})
        board.on_job(job, {"t": "step", "i": 0, "n": 3, "title": "a"})
        board.on_job(job, {"t": "end", "status": "stopped"})
        self.assertEqual([s["status"] for s in board.job["steps"]], ["stopped", "skipped", "skipped"])

    def test_a_screen_problem_never_stops_the_job(self):
        A = self.bh.A
        events = []
        A.JobLog.listeners[:] = [lambda job, ev: 1 / 0, lambda job, ev: events.append(ev["t"])]
        try:
            job = A.JobLog("goal", [{"title": "a", "task": "x"}])
            job.emit(t="text", s="hi")
            job.finish("done")
        finally:
            A.JobLog.listeners[:] = []
        self.assertEqual(events, ["job", "text", "end"])
        with open(os.path.join(job.dir, "events.jsonl")) as fh:
            self.assertEqual([json.loads(line)["t"] for line in fh], ["job", "text", "end"])

    def test_text_fits_the_cells_it_takes(self):
        bh = self.bh
        self.assertEqual(bh.width("ab✓"), 3)
        self.assertEqual(bh.width("日本"), 4)
        self.assertEqual(bh.cut("hello world", 6), "hello…")
        self.assertEqual(bh.cut("日本語", 5), "日本…")
        for line in bh.wrap("a fairly long sentence that has to wrap at a narrow phone width", 20, "  ", "    "):
            self.assertLessEqual(bh.width(line), 20)

    def test_replies_are_drawn_with_light_markdown(self):
        lines = self.bh.markdown_lines("## Title\n\nSome **bold** and `code`.\n- item\n```\nx = 1\n```", 40)
        texts = [t for t, _, _ in lines]
        self.assertEqual(texts[0], "⏺ Title")
        self.assertIn("  Some bold and code.", texts)
        self.assertIn("  • item", texts)
        self.assertIn("  │ x = 1", texts)

    def test_typed_text_wraps_into_input_lines(self):
        lines = self.bh.App.input_lines("abcdefghij\nxy", 4)
        self.assertEqual(lines, ["abcd", "efgh", "ij", "xy"])

    def test_theme_colours_map_to_the_terminal(self):
        self.assertEqual(self.bh.nearest("#ff0000", 256), 196)
        self.assertEqual(self.bh.nearest("#808080", 256), 244)
        self.assertEqual(self.bh.nearest("#00cd00", 8), 2)

    def test_earlier_jobs_are_listed_newest_first(self):
        A = self.bh.A
        for name, goal in (("20261201-010101", "old"), ("20261202-010101", "new")):
            os.makedirs(os.path.join(A.JOBS_DIR, name))
            with open(os.path.join(A.JOBS_DIR, name, "job.json"), "w") as fh:
                json.dump({"goal": goal, "status": "done"}, fh)
        self.assertEqual([r["goal"] for _, r in self.bh.recent_jobs(5)], ["new", "old"])
        # jobs from before the screen kept no times: their folder's name has one
        when = self.bh.job_time("20261202-010101", {"goal": "new"})
        self.assertEqual(time.strftime("%Y%m%d-%H%M%S", time.localtime(when)), "20261202-010101")
        self.assertEqual(self.bh.job_time("x", {"ended": 5.0}), 5.0)


class HandOffTests(unittest.TestCase):
    """The chat doesn't offer walkthroughs: with a project picked it ends a reply with "DO: <task>", and the screen
    runs that as a code job straight away."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bh = load_blackhat(self.tmp.name)
        self.A = self.bh.A
        os.makedirs(os.path.join(self.tmp.name, "projects", "demo"))

    def tearDown(self):
        self.A.HANDOFF = False
        self.tmp.cleanup()

    def test_the_rules_are_only_given_on_the_screen_and_say_to_pick_a_project(self):
        A = self.A
        with patch.object(A, "current_project", lambda: "demo"), patch.object(A, "project_brief", lambda n: "brief"):
            self.assertNotIn("DO:", A.system_prompt())          # the plain terminal can't run it
            A.HANDOFF = True
            prompt = A.system_prompt()
        self.assertIn("never explain how to do it yourself or offer to walk them through it", prompt)
        self.assertIn("DO: <the complete task", prompt)
        with patch.object(A, "current_project", lambda: ""):
            self.assertIn("/project <name>", A.system_prompt())

    def test_a_do_line_is_found_at_the_end_of_a_reply(self):
        reply = "I'll fix it.\nDO: Make add() return a + b and run the tests.  "
        self.assertEqual(self.A.DO_LINE.findall(reply), ["Make add() return a + b and run the tests."])
        self.assertEqual(self.A.DO_LINE.findall("Just an answer about DO: things"), [])

    def test_a_do_line_runs_the_job_and_the_chat_learns_what_happened(self):
        A, bh = self.A, self.bh
        app = bh.App.__new__(bh.App)
        app.b, app.swap, app.budget = bh.Board(), unittest.mock.Mock(), 20000
        app.messages = [{"role": "user", "content": "fix add"}, {"role": "assistant", "content": "I'll fix it.\nDO: fix add"}]
        app.focus_live_if_narrow = lambda: None
        ran, asked = [], []
        with patch.object(A, "current_project", lambda: "demo"), patch.object(A, "last_job", lambda: {}), \
                patch.object(A, "has_tools", lambda m: True), patch.object(A, "plan_job", lambda m, g, p: []), \
                patch.object(A, "save", lambda m: None), patch.object(A, "confirm", lambda q: asked.append(q) or False), \
                patch.object(A, "run_job", lambda *a, **k: ran.append((a, k)) or "What changed: calc.py; tests passed"):
            app.do("coder", "fix add")
        (model, goal, steps, *_), kwargs = ran[0]
        self.assertEqual(goal, "fix add")
        self.assertEqual(steps, [{"title": "fix add", "kind": "code", "task": "fix add"}])   # no plan: one code step
        self.assertTrue(kwargs["quiet"])
        self.assertEqual(asked, [])                                   # it ran without asking first
        self.assertIn("tests passed", app.messages[-1]["content"])    # the chat sees what really happened


class AgentReplyTests(unittest.TestCase):
    """A model that can use tools does the work itself: each tool call shows in the chat and Live, and the
    conversation keeps what was really done."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bh = load_blackhat(self.tmp.name)
        self.A = self.bh.A

    def tearDown(self):
        self.A.STOP.clear()
        self.tmp.cleanup()

    def app(self):
        app = self.bh.App.__new__(self.bh.App)
        app.b, app.swap, app.budget, app.messages = self.bh.Board(), unittest.mock.Mock(), 20000, []
        app.thinking_model = lambda m: False
        return app

    def fake_turn(self, stop=False):
        A = self.A

        def turn(model, messages, budget, on_text, on_think=None, on_tool=None, on_result=None, **kw):
            on_tool("run", {"command": "pytest"})
            on_result("run", "1 failed\n(exit code 1)")
            if stop:
                raise A.Stopped()
            on_tool("edit_file", {"path": "calc.py"})
            on_result("edit_file", "Edited calc.py.")
            on_text("Fixed add(); tests pass.")
            return "Fixed add(); tests pass.", ["$ pytest  ✗ exit 1", "Edit calc.py"]
        return turn

    def test_a_tool_model_works_and_the_chat_keeps_what_it_did(self):
        A, app, saved = self.A, self.app(), []
        with patch.object(A, "tool_model", lambda m: m), patch.object(A, "agent_turn", self.fake_turn()), \
                patch.object(A, "save", lambda m: saved.append(list(m))):
            app.reply("qwen3.5:9b", "fix add")
        notes = [c["text"] for c in app.b.chat if c.get("kind") == "note"]
        self.assertEqual(notes, ["  ⎿ $ pytest  ✗ exit 1", "  ⎿ Edit calc.py"])
        self.assertIn(("text", "  1 failed"), app.b.live)
        self.assertEqual(app.messages[-1]["content"], "Fixed add(); tests pass.\n\n[Tools used: $ pytest  ✗ exit 1; Edit calc.py]")
        app.swap.begin.assert_called_once_with("qwen3.5:9b")
        app.swap.end.assert_called_once()

    def test_a_stop_keeps_the_tools_already_used(self):
        A, app = self.A, self.app()
        with patch.object(A, "tool_model", lambda m: m), patch.object(A, "agent_turn", self.fake_turn(stop=True)), \
                patch.object(A, "save", lambda m: None):
            app.reply("qwen3.5:9b", "fix add")
        self.assertEqual(app.messages[-1]["content"], "[Tools used: $ pytest  ✗ exit 1]")

    def test_without_a_tool_model_it_chats_as_before(self):
        A, app = self.A, self.app()
        with patch.object(A, "tool_model", lambda m: ""), patch.object(app, "agent_reply") as agent, \
                patch.object(A, "ask_local", lambda *a, **k: "hi", create=True), patch.object(A, "save", lambda m: None):
            try:
                app.reply("dolphin3:8b", "hello")
            except Exception:  # noqa: BLE001 - the plain path needs more of the screen; only the routing matters
                pass
        agent.assert_not_called()


class StopTests(unittest.TestCase):
    """Esc on the screen sets ith-ask's STOP: a reply and the project's check both end at their next chance."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.A = load_blackhat(self.tmp.name).A

    def tearDown(self):
        self.A.STOP.clear()
        self.tmp.cleanup()

    def test_a_streamed_reply_stops(self):
        A = self.A

        class Reply:
            def __iter__(self):
                A.STOP.set()
                yield json.dumps({"message": {"content": "partial"}}).encode()

            def close(self):
                pass
        with patch.object(A, "call", lambda *a, **k: Reply()):
            with self.assertRaises(KeyboardInterrupt):
                A.stream_to("m", [], lambda piece: None)

    def test_a_check_is_killed(self):
        A = self.A
        A.STOP.set()
        with self.assertRaises(KeyboardInterrupt):
            A.run_check(self.tmp.name, ["sleep", "30"])

    def test_a_check_still_reports_its_result(self):
        ok, out = self.A.run_check(self.tmp.name, ["sh", "-c", "echo fine; exit 1"])
        self.assertFalse(ok)
        self.assertEqual(out, "fine")


if __name__ == "__main__":
    unittest.main()
