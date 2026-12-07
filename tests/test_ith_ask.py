"""The Blackhat tab's GPU swap: the main model gives the GPU to the uncensored one, and gets it back."""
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


def load_ask(blackhat=True):
    argv = ["ith-ask", "--blackhat"] if blackhat else ["ith-ask"]
    with patch.object(sys, "argv", argv), patch.dict(os.environ, {"ITHACA_MAIN_MODEL": "qwen3.5:9b"}):
        loader = importlib.machinery.SourceFileLoader("ith_ask", str(BIN / "ith-ask"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
    return module


class FakeOllama:
    def __init__(self):
        self.calls = []

    def __call__(self, path, body=None, timeout=8):
        self.calls.append((path, body.get("model"), body.get("keep_alive")))

        class Reply:
            def close(self):
                pass
        return Reply()


class GpuSwapTests(unittest.TestCase):
    def setUp(self):
        self.ask = load_ask()
        self.ollama = FakeOllama()
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(self.ask, "call", self.ollama), patch.object(self.ask, "say", lambda *a, **k: None),
                        patch.object(self.ask, "ASK_DIR", self.temp.name),
                        patch.object(self.ask, "GPU_FILE", os.path.join(self.temp.name, "gpu.json"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def chat(self, swap, model="dolphin3:8b"):
        swap.begin(model)
        swap.end()
        return self.ask.gpu_record()["last"]

    def test_the_main_model_makes_room_once_and_comes_back_only_after_the_quiet_time(self):
        swap = self.ask.GpuSwap(idle=600)
        self.chat(swap)
        last = self.chat(swap)              # later messages don't unload anything again
        self.assertEqual(self.ollama.calls, [("/api/generate", "qwen3.5:9b", 0)])
        self.assertEqual(self.ask.release_gpu(600, now=last + 599), "")
        self.assertEqual(self.ask.release_gpu(600, now=last + 600), "dolphin3:8b")
        self.assertEqual(self.ollama.calls[1:], [("/api/generate", "dolphin3:8b", 0), ("/api/generate", "qwen3.5:9b", -1)])
        self.assertEqual(self.ask.release_gpu(600, now=last + 10_000), "")   # given back once

    def test_never_given_back_mid_reply_unless_the_mark_is_stale(self):
        swap = self.ask.GpuSwap(idle=1)
        swap.begin("dolphin3:8b")
        last = self.ask.gpu_record()["last"]
        self.assertEqual(self.ask.release_gpu(1, now=last + 60), "")
        self.assertEqual(self.ask.release_gpu(1, now=last + self.ask.STALE_BUSY + 1), "dolphin3:8b")

    def test_done_gives_it_back_at_once(self):
        swap = self.ask.GpuSwap(idle=600)
        self.chat(swap)
        self.assertEqual(self.ask.release_gpu(force=True), "dolphin3:8b")
        self.assertEqual(self.ollama.calls[-1], ("/api/generate", "qwen3.5:9b", -1))

    def test_switching_uncensored_models_drops_the_previous_one(self):
        swap = self.ask.GpuSwap()
        self.chat(swap)
        swap.begin("other-uncensored:7b")
        self.assertEqual(self.ollama.calls[-1], ("/api/generate", "dolphin3:8b", 0))
        self.assertEqual(self.ask.gpu_record()["model"], "other-uncensored:7b")

    def test_closing_the_tab_doesnt_switch_but_leaves_a_timer(self):
        swap = self.ask.GpuSwap()
        self.chat(swap)
        calls = len(self.ollama.calls)
        with patch.object(self.ask.subprocess, "Popen") as popen:
            swap.hand_off()
            swap.hand_off()                # once is enough
        self.assertEqual(len(self.ollama.calls), calls)            # nothing unloaded or loaded on close
        self.assertEqual(popen.call_count, 1)
        self.assertIn("--gpu-timer", popen.call_args[0][0])
        self.assertTrue(popen.call_args[1]["start_new_session"])
        with patch.object(self.ask.subprocess, "Popen") as popen:
            self.ask.GpuSwap().hand_off()                           # a tab that never chatted leaves no timer
        popen.assert_not_called()

    def test_the_timer_waits_for_a_reopened_tab_and_then_gives_back(self):
        swap = self.ask.GpuSwap(idle=600)
        self.chat(swap)
        clock = [time.time()]
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 1:           # a reopened tab chats again: the quiet time starts over
                self.chat(swap)
            clock[0] += 300
        with patch.object(self.ask.time, "sleep", fake_sleep), patch.object(self.ask.time, "time", lambda: clock[0]):
            self.ask.gpu_timer(idle=600, tick=15)
        self.assertGreaterEqual(len(sleeps), 2)
        self.assertEqual(self.ask.gpu_record()["model"], "")
        self.assertEqual(self.ollama.calls[-1], ("/api/generate", "qwen3.5:9b", -1))

    def test_blackhat_chats_dont_keep_the_model_for_a_day(self):
        captured = {}

        def fake_call(path, body=None, timeout=8):
            captured.update(body)
            raise RuntimeError("stop here")
        with patch.object(self.ask, "call", fake_call):
            with self.assertRaises(RuntimeError):
                self.ask.ask_local("dolphin3:8b", [{"role": "user", "content": "hi"}], 20000)
        self.assertEqual(captured["keep_alive"], self.ask.BLACKHAT_IDLE + 300)

    def test_blackhat_only_uses_uncensored_models(self):
        self.assertEqual(self.ask.default_model(["qwen3.5:9b", "llama3.1:8b"]), "")
        self.assertEqual(self.ask.default_model(["qwen3.5:9b", "dolphin3:8b"]), "dolphin3:8b")


class StreamReply:
    """A fake streamed /api/chat reply."""

    def __init__(self, text):
        self.lines = [json.dumps({"message": {"content": w}}).encode() for w in text.split(" ")]
        self.lines.append(json.dumps({"done": True}).encode())

    def __iter__(self):
        return iter(self.lines)

    def read(self):
        return json.dumps({"message": {"content": self.plan}}).encode()

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class SubAgentTests(unittest.TestCase):
    def setUp(self):
        self.ask = load_ask()
        self.temp = tempfile.TemporaryDirectory()
        self.sent = []
        self.patches = [patch.object(self.ask, "say", lambda *a, **k: None),
                        patch.object(self.ask, "JOBS_DIR", os.path.join(self.temp.name, "jobs")),
                        patch.object(self.ask, "system_prompt", lambda: "SYSTEM"),
                        patch("builtins.print", lambda *a, **k: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def fake_call(self, path, body=None, timeout=8):
        self.sent.append(body)
        if not body.get("stream"):
            reply = StreamReply("")
            reply.plan = json.dumps({"steps": self.plan})
            return reply
        return StreamReply(f"result-{len(self.sent)}")

    def test_the_plan_is_cleaned_and_capped(self):
        self.plan = [{"title": "  A   first\nstep ", "task": "Do A"}, {"title": "", "task": ""}, "junk"] + \
            [{"title": f"S{n}", "task": f"Do {n}"} for n in range(10)]
        with patch.object(self.ask, "call", self.fake_call):
            steps = self.ask.plan_job("dolphin3:8b", "a big job")
        self.assertEqual(len(steps), self.ask.MAX_STEPS)
        self.assertEqual(steps[0], {"title": "A first step", "task": "Do A"})
        self.assertEqual(self.sent[0]["format"], self.ask.PLAN_SCHEMA)
        self.assertEqual(self.sent[0]["keep_alive"], self.ask.BLACKHAT_IDLE + 300)

    def test_each_step_is_its_own_sub_agent_and_the_answer_combines_them(self):
        steps = [{"title": "Outline", "task": "Write the outline"}, {"title": "Draft", "task": "Write the draft"}]
        with patch.object(self.ask, "call", self.fake_call), patch.object(self.ask, "open_panel", lambda d: True) as _:
            answer = self.ask.run_job("dolphin3:8b", "write a story", steps)
        self.assertEqual(len(self.sent), 3)                        # two sub-agents, then the combining pass
        first, second, combine = (b["messages"][-1]["content"] for b in self.sent)
        self.assertIn("You are doing step 1: Outline", first)
        self.assertNotIn("Notes from the steps before", first)
        self.assertIn("Notes from the steps before", second)
        self.assertIn("result-1", second)                          # step 2 sees step 1's result
        self.assertIn("## Outline\nresult-1", combine)
        self.assertIn("## Draft\nresult-2", combine)
        self.assertEqual(answer, "result-3")
        job_dir = os.path.join(self.ask.JOBS_DIR, os.listdir(self.ask.JOBS_DIR)[0])
        record = json.load(open(os.path.join(job_dir, "job.json")))
        self.assertEqual(record["status"], "done")
        self.assertEqual([s["status"] for s in record["steps"]], ["done", "done"])
        kinds = [json.loads(line)["t"] for line in open(os.path.join(job_dir, "events.jsonl"))]
        self.assertEqual(kinds[0], "job")
        self.assertEqual(kinds[-1], "end")
        self.assertEqual(kinds.count("step"), 2)

    def test_the_panel_opens_beside_the_chat_without_taking_focus(self):
        with patch.dict(os.environ, {"TMUX_PANE": "%7"}), patch.object(self.ask.shutil, "which", lambda n: "/usr/bin/tmux"), \
                patch.object(self.ask.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(self.ask.open_panel("/x/jobs/1"))
        command = run.call_args[0][0]
        self.assertEqual(command[:4], ["tmux", "split-window", "-h", "-d"])
        self.assertEqual(command[-3:], ["--blackhat", "--panel", "/x/jobs/1"])
        with patch.dict(os.environ, {"TMUX_PANE": ""}):
            self.assertFalse(self.ask.open_panel("/x/jobs/1"))     # outside tmux: steps print in the chat

    def test_stopping_a_job_marks_it_stopped_and_gives_the_gpu_clock_back(self):
        def interrupted(path, body=None, timeout=8):
            raise KeyboardInterrupt
        swap = unittest.mock.Mock()
        with patch.object(self.ask, "call", interrupted), patch.object(self.ask, "open_panel", lambda d: True):
            self.assertEqual(self.ask.run_job("dolphin3:8b", "job", [{"title": "A", "task": "a"}, {"title": "B", "task": "b"}], swap), "")
        record = json.load(open(os.path.join(self.ask.JOBS_DIR, os.listdir(self.ask.JOBS_DIR)[0], "job.json")))
        self.assertEqual(record["status"], "stopped")
        swap.end.assert_called_once()


class CodeSubAgentTests(unittest.TestCase):
    def setUp(self):
        self.ask = load_ask()
        self.temp = tempfile.TemporaryDirectory()
        root = self.temp.name
        self.projects = os.path.join(root, "projects")
        self.main = os.path.join(self.projects, "demo")
        os.makedirs(self.main)
        for args in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                                     "--allow-empty", "-m", "start"]):
            self.ask.git(self.main, *args)
        self.patches = [patch.object(self.ask, "say", lambda *a, **k: None),
                        patch.object(self.ask, "JOBS_DIR", os.path.join(root, "jobs")),
                        patch.object(self.ask, "ASK_DIR", root),
                        patch.object(self.ask, "LAST_JOB_FILE", os.path.join(root, "last.json")),
                        patch.object(self.ask, "PROJECT_FILE", os.path.join(root, "project")),
                        patch.object(self.ask, "projects_dir", lambda: self.projects),
                        patch.object(self.ask, "make_copy", self.make_copy),
                        patch.object(self.ask, "open_panel", lambda d: True),
                        patch.object(self.ask, "system_prompt", lambda: "SYSTEM"),
                        patch.object(self.ask, "stream_to", lambda m, msgs, on: "combined"),
                        patch("builtins.print", lambda *a, **k: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def make_copy(self, project, job_id):
        folder = os.path.join(self.projects, ".ithaca-worktrees", project, f"blackhat-{job_id}")
        self.ask.git(self.ask.project_path(project), "worktree", "add", "-q", "-b", f"ithaca/blackhat-{job_id}", folder)
        return folder, f"ithaca/blackhat-{job_id}"

    def test_the_rules_allow_files_and_tests_ask_for_the_rest_and_never_sudo_or_execute(self):
        rules = self.ask.permission_rules(["make docs"])
        self.assertEqual(rules["*"], "ask")
        self.assertEqual(rules["execute"], "deny")
        self.assertEqual(rules["external_directory"], "deny")
        for tool in ("read", "edit", "write"):
            self.assertEqual(rules[tool], "allow")
        shell = rules["bash"]
        self.assertEqual(shell["*"], "ask")
        self.assertEqual(shell["npm test *"], "allow")
        self.assertEqual(shell["python3 -m pytest *"], "allow")
        self.assertEqual(shell["make docs"], "allow")
        self.assertNotIn("make docs *", shell)            # allowed exactly as written
        self.assertEqual(shell["sudo *"], "deny")
        self.assertEqual(list(shell)[-1], "* sudo *")       # the deny comes last, so it wins

    def test_only_plain_single_commands_are_offered(self):
        self.assertTrue(self.ask.approvable("pip install requests"))
        for cmd in ("sudo apt install x", "ls && sudo rm -rf /", "rm *.py", "a\nb", ""):
            self.assertFalse(self.ask.approvable(cmd), cmd)

    def test_projects_are_names_in_the_projects_folder(self):
        self.assertEqual(self.ask.project_path("demo"), self.main)
        for bad in ("../etc", "nope", ".ithaca-worktrees", "a/b"):
            self.assertEqual(self.ask.project_path(bad), "", bad)

    def test_turned_down_commands_are_asked_about_and_the_same_session_carries_on(self):
        runs = []

        class FakeAgent(self.ask.CodeAgent):
            def start(agent):
                runs.append(("start", list(agent.approved)))
                return True

            def stop(agent):
                pass

            def run(agent, session, prompt, on_line, limit=0):
                runs.append(("run", session))
                with open(os.path.join(agent.folder, f"f{len(runs)}.py"), "w") as fh:
                    fh.write("x = 1\n")
                return "did it", (["pip install rich", "sudo reboot"] if len(runs) == 1 else []), False

        steps = [{"title": "Notes", "kind": "text", "task": "plan"}, {"title": "Write code", "kind": "code", "task": "do"}]
        with patch.object(self.ask, "CodeAgent", FakeAgent), patch("builtins.input", lambda *a: "y"):
            self.assertEqual(self.ask.run_job("dolphin3:8b", "goal", steps, project="demo"), "combined")
        self.assertEqual(runs[0], ("run", runs[0][1]))
        self.assertIn(("start", ["pip install rich"]), runs)              # only the plain command was offered
        self.assertEqual(runs[0][1], [r for r in runs if r[0] == "run"][1][1])   # same session
        job = self.ask.last_job()
        log = self.ask.git(self.main, "log", "--format=%s", job["branch"]).stdout
        self.assertIn("blackhat: step 2: Write code", log)
        self.assertEqual(self.ask.git(self.main, "status", "--porcelain").stdout, "")   # the project isn't touched

        open(os.path.join(self.main, "mine.txt"), "w").close()
        text, ok = self.ask.merge_job(job)
        self.assertFalse(ok)                                              # never into a project with its own changes
        os.remove(os.path.join(self.main, "mine.txt"))
        text, ok = self.ask.merge_job(job)
        self.assertTrue(ok, text)
        self.assertTrue(os.path.exists(os.path.join(self.main, "f1.py")))
        self.assertFalse(os.path.isdir(job["folder"]))
        self.assertEqual(self.ask.last_job(), {})

    def test_plans_on_a_project_mark_each_step_text_or_code(self):
        sent = []

        def fake_call(path, body=None, timeout=8):
            sent.append(body)
            reply = StreamReply("")
            reply.plan = json.dumps({"steps": [{"title": "A", "kind": "code", "task": "a"},
                                               {"title": "B", "kind": "weird", "task": "b"}]})
            return reply
        with patch.object(self.ask, "call", fake_call):
            steps = self.ask.plan_job("dolphin3:8b", "job", "demo")
        self.assertEqual([s["kind"] for s in steps], ["code", "text"])
        self.assertEqual(sent[0]["format"], self.ask.CODE_SCHEMA)


if __name__ == "__main__":
    unittest.main()
