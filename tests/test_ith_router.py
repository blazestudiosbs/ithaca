"""How the Claude tab's router decides between the home models and the real Claude."""
import importlib.machinery
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
import unittest.mock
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


def image(size=300_000):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBOR" + "A" * size}}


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

    def long_talk(self, last="are you still working on it?"):
        """A conversation whose words alone outgrow the home model, ending with a nudge."""
        msgs = []
        for i in range(1, 40):
            msgs += [ask(f"request {i}: " + "w" * 3000), {"role": "assistant", "content": [{"type": "text", "text": "r" * 3000}]}]
        return msgs + [ask(last)]

    def test_a_long_conversation_leaves_out_its_oldest_turns_instead_of_going_to_claude(self):
        b = body(self.long_talk())
        decision = router.decide(b)
        self.assertEqual(decision["route"], "main")
        self.assertGreater(decision["dropped"], 0)
        self.assertLess(router.estimate_tokens(b), router.CONTEXT)
        first, second = b["messages"][0], b["messages"][1]
        self.assertTrue(first["content"][0]["text"].startswith(router.DROPPED_NOTE))
        self.assertIn("request 1", first["content"][0]["text"])          # what was asked in the part left out
        self.assertEqual(second["role"], "assistant")                       # starts at a reply, never a lone tool result
        self.assertEqual(router.last_request(b["messages"]), "are you still working on it?")
        again = body(self.long_talk() + [{"role": "assistant", "content": "ok"}, ask("and now?")])
        router.decide(again)   # the next turn keeps the same cut, so the prompt's start stays the same
        self.assertEqual(again["messages"][:3], b["messages"][:3])

    def test_claude_gets_every_request_not_just_the_nudge(self):
        caveat = ("<local-command-caveat>The command below was run directly</local-command-caveat>\n<command-name>/compact"
                  "</command-name>\n<local-command-stdout>Compacted</local-command-stdout>\n")
        msgs = [ask(caveat + "I need to have blackhat able to see the projects and reach the repos"),
                {"role": "assistant", "content": [{"type": "text", "text": "Working on the projects list."}]},
                ask("<task-notification>\n<task-id>k1</task-id>\n</task-notification>"),
                ask("are you still working on it?")]
        args = router.handoff_input(body(msgs), {"reason": "the conversation no longer fits the local model"})
        self.assertTrue(args["task"].startswith("are you still working on it?"))
        self.assertIn("- I need to have blackhat able to see the projects and reach the repos", args["task"])
        self.assertNotIn("local-command", args["task"])
        self.assertNotIn("/compact", args["task"])
        self.assertNotIn("task-id", args["task"])
        self.assertIn("Working on the projects list.", args["notes"])

    def test_a_conversation_that_cant_be_cut_still_goes_to_claude_whole(self):
        msgs = [ask("first job"), {"role": "assistant", "content": "ok"}, ask("z" * 200000)]
        b = body(msgs)
        self.assertEqual(router.decide(b)["route"], "claude")
        self.assertEqual(b["messages"][0], msgs[0])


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

    def test_paused_for_training_says_so(self):
        self.up.stop()
        patch.object(router, "ollama_up", return_value=False).start()
        patch.object(router, "LLAMA", "http://100.64.0.5:8781").start()
        feed = {"details": {"model_servers_paused": [
            {"host": "100.64.0.9", "why": "model check", "until_local": "7:00 AM"},
            {"host": "100.64.0.5", "why": "training", "until_local": "6:01 AM"}]}}
        done = unittest.mock.Mock(stdout=json.dumps(feed))
        with patch.object(router.subprocess, "run", return_value=done):
            decision = router.decide(body([ask("add a test")]))
        self.assertEqual(decision["route"], "none")
        self.assertIn("paused for training until about 6:01 AM", decision["message"])
        with patch.object(router.subprocess, "run", side_effect=OSError("no feed")):   # no feed: the plain note
            self.assertIn("aren't answering", router.decide(body([ask("add a test")]))["message"])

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


class Images(unittest.TestCase):
    def test_an_image_counts_as_a_fixed_cost_not_its_characters(self):
        plain = router.estimate_tokens(body([ask("look")]))
        shot = router.estimate_tokens(body([{"role": "user", "content": [image(), {"type": "text", "text": "look"}]}]))
        self.assertLess(shot - plain, router.IMAGE_TOKENS + 50)
        self.assertGreater(shot - plain, router.IMAGE_TOKENS - 50)

    def test_old_images_are_left_out_first_when_trimming(self):
        messages = [{"role": "user", "content": [image(), {"type": "text", "text": "first"}]}]
        for i in range(6):
            messages += [use(i), result(i, text="y" * 400)]
        messages += [ask("again"), use(9), result(9)]
        convo = body(messages)
        router.trim(convo, router.estimate_tokens(convo) - router.IMAGE_TOKENS + 10)
        first = convo["messages"][0]["content"]
        self.assertEqual(first[0], {"type": "text", "text": router.IMAGE_TRIMMED})
        self.assertEqual(first[1]["text"], "first")


class LlamaServer(unittest.TestCase):
    """With ITHACA_MODEL_URL, the router sends home-model requests to a llama-server, with its key."""

    def setUp(self):
        import os
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.seen = []
        seen = self.seen
        self.ctl = ctl = {"ratio": None, "ctx_fail": False}
        self.fake_props = props = {"n_ctx": 32768, "vision": False}

        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, status, data):
                raw = json.dumps(data, separators=(",", ":")).encode()   # compact, as llama-server writes it
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def authorized(self):
                return self.headers.get("authorization") == "Bearer sekrit"

            def do_GET(self):
                if not self.authorized():
                    return self.reply(401, {"error": "no"})
                answers = {"/health": {"status": "ok"}, "/v1/models": {"data": [{"id": "qwen4-test"}]},
                           "/props": {"default_generation_settings": {"n_ctx": props["n_ctx"]},
                                      "modalities": {"vision": props["vision"], "audio": False}}}
                self.reply(200, answers.get(self.path, {}))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
                if self.path == "/v1/messages/count_tokens":   # a tokenizer that counts more than the estimate
                    if ctl["ratio"] is None:
                        return self.reply(404, {"error": "no"})
                    size = sum(len(json.dumps(body.get(k, ""))) for k in ("system", "messages", "tools"))
                    return self.reply(200, {"input_tokens": int(size / 4 * ctl["ratio"])})
                seen.append({"auth": self.headers.get("authorization"), "body": body})
                if not self.authorized():
                    return self.reply(401, {"error": "no"})
                if ctl["ctx_fail"]:
                    return self.reply(500, {"error": {"code": 500, "message": "Context size has been exceeded.",
                                                      "type": "server_error"}})
                self.reply(200, {"id": "m", "type": "message", "role": "assistant", "model": body["model"],
                                 "content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn", "usage": {}})

        self.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        key = os.path.join(self.tmp.name, "model_key")
        Path(key).write_text("sekrit\n")
        env = {"ITHACA_MODEL_URL": f"http://127.0.0.1:{self.fake.server_port}", "ITHACA_MODEL_KEY_FILE": key,
               "ITHACA_OLLAMA_URL": "http://127.0.0.1:9", "ITHACA_MODEL_RULES": "/nonexistent"}
        with patch.dict(os.environ, env):
            for name in ("ITHACA_MAIN_MODEL", "ITHACA_SMALL_MODEL", "ITHACA_LOCAL_CONTEXT"):
                os.environ.pop(name, None)
            self.r = load("ith-router")
        self.r.LOCAL_ONLY_FILE = os.path.join(self.tmp.name, "local-only")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.r.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.fake.shutdown()
        self.tmp.cleanup()

    def send(self, model, messages=None):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        conn.request("POST", "/v1/messages", json.dumps(body(messages or [ask("fix the bug")], model=model)),
                     {"content-type": "application/json"})
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data

    def test_requests_go_to_the_llama_server_with_its_key_and_its_model(self):
        self.assertTrue(self.r.ollama_up())
        self.assertEqual((self.r.MAIN, self.r.SMALL, self.r.CONTEXT), ("qwen4-test", "qwen4-test", 32768))
        status, data = self.send("local-main")
        self.assertEqual(status, 200, data)
        self.assertIn(b'"model":"local-main"', data)   # Claude Code sees the name it asked for
        main = self.seen[-1]
        self.assertEqual((main["auth"], main["body"]["model"]), ("Bearer sekrit", "qwen4-test"))
        self.assertNotIn("chat_template_kwargs", main["body"])            # real work keeps its thinking
        self.send("local-small")
        self.assertEqual(self.seen[-1]["body"]["chat_template_kwargs"], {"enable_thinking": False})

    def long_conversation(self):
        messages = [ask("fix the bug")]
        for i in range(60):   # ~60 x 2,000 chars of tool output: well over a 32k context's budget by the real count
            messages += [use(i), result(i, text="x" * 2000)]
        messages.append(ask("carry on"))
        return messages

    def test_a_request_that_fits_only_by_the_estimate_is_fitted_again_by_the_real_count(self):
        self.assertTrue(self.r.ollama_up())
        self.ctl["ratio"] = 1.4
        self.r.CONTEXT = 20000
        convo = body(self.long_conversation())
        decision = self.r.decide(convo)
        self.assertEqual(decision["route"], "main")
        budget = self.r.CONTEXT - self.r.MAX_OUTPUT - 1500
        self.assertLessEqual(self.r.count_tokens(convo), budget)        # fits by the server's own count
        self.assertGreater(self.r._scale["value"], 1.3)                 # and the estimate learned the ratio

    def test_without_a_count_the_estimate_decides(self):
        self.assertTrue(self.r.ollama_up())
        self.r.CONTEXT = 20000
        convo = body(self.long_conversation())
        self.assertEqual(self.r.decide(convo)["route"], "main")
        self.assertEqual(self.r._scale["value"], 1.0)

    def test_context_exceeded_is_answered_with_an_error_claude_code_does_not_retry(self):
        self.assertTrue(self.r.ollama_up())
        self.ctl["ctx_fail"] = True
        status, data = self.send("local-main")
        self.assertEqual(status, 400, data)
        self.assertIn(b"prompt is too long", data)
        self.assertGreater(self.r._scale["value"], 1.0)

    def test_a_new_context_on_the_server_is_learned_without_a_restart(self):
        self.assertTrue(self.r.ollama_up())
        self.assertEqual(self.r.CONTEXT, 32768)
        self.fake_props["n_ctx"] = 65536
        self.assertTrue(self.r.ollama_up())
        self.assertEqual(self.r.CONTEXT, 32768)              # not asked again straight away
        self.r._server["asked"] -= 301
        self.assertTrue(self.r.ollama_up())
        self.assertEqual(self.r.CONTEXT, 65536)

    def with_screenshot(self):
        shot = {"role": "user", "content": [image(), {"type": "text", "text": "what's wrong on this screen?"}]}
        return [ask("fix the bug"), use(1, "Read"), {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [image()]}]}, shot]

    def test_images_reach_a_server_that_can_see_them(self):
        self.fake_props["vision"] = True
        status, data = self.send("local-main", self.with_screenshot())
        self.assertEqual(status, 200, data)
        sent = json.dumps(self.seen[-1]["body"]["messages"])
        self.assertEqual(sent.count('"type": "image"'), 2)
        self.assertNotIn("can't see images", sent)

    def test_without_vision_images_become_a_note_saying_why(self):
        status, data = self.send("local-main", self.with_screenshot())
        self.assertEqual(status, 200, data)
        messages = self.seen[-1]["body"]["messages"]
        sent = json.dumps(messages)
        self.assertNotIn('"type": "image"', sent)
        self.assertEqual(sent.count("can't see images"), 2)
        self.assertEqual(messages[-1]["content"][1]["text"], "what's wrong on this screen?")
        self.assertEqual(messages[2]["content"][0]["tool_use_id"], "t1")     # the tool result keeps its call

    def test_a_wrong_key_means_the_home_model_is_down(self):
        Path(self.r.KEY_FILE).write_text("wrong")
        self.assertFalse(self.r.ollama_up())
