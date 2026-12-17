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
                        patch.object(self.ask, "stream_to", lambda m, msgs, on, on_think=None: "combined"),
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
        for cmd in ("python3 *", "node *", "make *", "mkdir *", "rm *"):   # it runs its code and handles files
            self.assertEqual(shell[cmd], "allow", cmd)
        keys = list(shell)
        for cmd in ("curl *", "git push *", "ssh *", "rm -rf ~ *", "docker *", "* curl *"):   # never, whatever came before
            self.assertEqual(shell[cmd], "deny", cmd)
            self.assertGreater(keys.index(cmd), keys.index("rm *"), cmd)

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
            answer = self.ask.run_job("dolphin3:8b", "goal", steps, project="demo")
        self.assertTrue(answer.startswith("combined"))
        self.assertIn("2. Write code: changed f1.py, f3.py; no tests to run", answer)   # facts from git
        self.assertTrue(runs[0][1].startswith("ses"))                     # OpenCode only takes its own id format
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

    def test_opencode_works_in_the_copy_wherever_the_tab_was_started(self):
        seen = []

        class Proc:
            returncode, pid = 0, 1
            stdout = None

            def poll(self):
                return 0
        def popen(cmd, cwd=None, env=None, **k):
            seen.append((cwd, env["PWD"]))
            return Proc()
        agent = self.ask.CodeAgent(self.main)
        agent.url = "http://127.0.0.1:1"
        with patch.object(self.ask.subprocess, "Popen", popen), patch.object(self.ask.select, "select", lambda *a: ([], [], [])), \
                patch.dict(os.environ, {"PWD": "/tmp"}):
            agent.run("ses_x", "do it", lambda line: None)
        self.assertEqual(seen, [(self.main, self.main)])   # OpenCode reads PWD, not the real working directory

    def test_a_failing_check_goes_back_to_the_same_sub_agent_and_caches_arent_committed(self):
        turns = []

        class Fixer(self.ask.CodeAgent):
            def start(agent):
                return True

            def stop(agent):
                pass

            def run(agent, session, prompt, on_line, limit=0):
                turns.append((session, prompt))
                good = len(turns) > 1
                with open(os.path.join(agent.folder, "calc.py"), "w") as fh:
                    fh.write("def add(a, b):\n    return a %s b\n" % ("+" if good else "-"))
                with open(os.path.join(agent.folder, "test_calc.py"), "w") as fh:
                    fh.write("import unittest\nfrom calc import add\n\nclass T(unittest.TestCase):\n"
                             "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n")
                return "done, all tests pass", [], False
        steps = [{"title": "Fix", "kind": "code", "task": "fix add"}]
        with patch.object(self.ask, "CodeAgent", Fixer):
            self.ask.run_job("dolphin3:8b", "goal", steps, project="demo")
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0][0], turns[1][0])                       # same session
        self.assertIn("doesn't pass the project's check", turns[1][1])
        job_dir = os.path.join(self.ask.JOBS_DIR, os.listdir(self.ask.JOBS_DIR)[0])
        with open(os.path.join(job_dir, "job.json")) as fh:
            step = json.load(fh)["steps"][0]
        self.assertEqual(step["status"], "done")
        self.assertIn("passed.", step["result"])
        files = self.ask.git(self.main, "show", "--name-only", "--format=", self.ask.last_job()["branch"]).stdout.split()
        self.assertEqual(sorted(files), ["calc.py", "test_calc.py"])     # no __pycache__

    def test_a_check_that_still_fails_is_not_a_tick(self):
        class Liar(self.ask.CodeAgent):
            def start(agent):
                return True

            def stop(agent):
                pass

            def run(agent, session, prompt, on_line, limit=0):
                with open(os.path.join(agent.folder, "test_x.py"), "w") as fh:
                    fh.write("import unittest\nclass T(unittest.TestCase):\n    def test(self):\n        self.fail()\n")
                return "all tests pass", [], False
        with patch.object(self.ask, "CodeAgent", Liar):
            self.ask.run_job("dolphin3:8b", "goal", [{"title": "X", "kind": "code", "task": "x"}], project="demo")
        job_dir = os.path.join(self.ask.JOBS_DIR, os.listdir(self.ask.JOBS_DIR)[0])
        with open(os.path.join(job_dir, "job.json")) as fh:
            step = json.load(fh)["steps"][0]
        self.assertEqual(step["status"], "empty")
        self.assertIn("FAILED", step["result"])
        report = self.ask.code_report({"steps": [step]}, "b")
        self.assertIn("· 1. X: changed test_x.py; python3 -m unittest FAILS", report)   # not the model's "all pass"

    def test_a_chained_command_is_asked_about_part_by_part(self):
        lines = ["> build\n", "\x1b[93m! \x1b[0mpermission requested: shell (pip install pytest, pytest -v); auto-rejecting\n",
                 "! permission requested: shell (pip install pytest, pytest -v); auto-rejecting\n", ""]

        class Out:
            def readline(self):
                return lines.pop(0)

        class Proc:
            returncode, pid, stdout = 0, 1, Out()

            def poll(self):
                return 0 if not lines else None
        agent = self.ask.CodeAgent(self.main)
        agent.url = "http://127.0.0.1:1"
        with patch.object(self.ask.subprocess, "Popen", lambda *a, **k: Proc()), \
                patch.object(self.ask.select, "select", lambda r, *a: (r, [], [])):
            _, refused, _ = agent.run("ses_x", "do it", lambda line: None)
        self.assertEqual(refused, ["pip install pytest", "pytest -v"])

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

    def test_an_opencode_failure_stops_the_job_instead_of_inventing_an_answer(self):
        class Broken(self.ask.CodeAgent):
            def start(agent):
                return True

            def stop(agent):
                pass

            def run(agent, *a, **k):
                raise RuntimeError("OpenCode failed: bad session")
        steps = [{"title": "Code", "kind": "code", "task": "do"}]
        with patch.object(self.ask, "CodeAgent", Broken):
            self.assertEqual(self.ask.run_job("dolphin3:8b", "goal", steps, project="demo"), "")
        job_dir = os.path.join(self.ask.JOBS_DIR, os.listdir(self.ask.JOBS_DIR)[0])
        with open(os.path.join(job_dir, "job.json")) as fh:
            self.assertEqual(json.load(fh)["status"], "failed")


class ProjectsAndRepos(unittest.TestCase):
    """Blackhat sees the projects folder and the owner's GitHub repos, and reads (never writes) a picked project."""
    def setUp(self):
        self.ask = load_ask()
        self.temp = tempfile.TemporaryDirectory()
        root = self.temp.name
        self.projects = os.path.join(root, "projects")
        self.demo = os.path.join(self.projects, "demo")
        os.makedirs(os.path.join(self.demo, "src"))
        os.makedirs(os.path.join(self.projects, "notes"))          # not a git repository
        os.makedirs(os.path.join(self.projects, ".ithaca-worktrees"))
        with open(os.path.join(self.demo, "README.md"), "w") as fh:
            fh.write("# Demo\nA demo project.\n")
        with open(os.path.join(self.demo, "src", "app.py"), "w") as fh:
            fh.write("print('hi')\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "first commit"]):
            self.ask.git(self.demo, *args)
        with open(os.path.join(self.demo, "src", "app.py"), "a") as fh:
            fh.write("print('changed')\n")
        with open(os.path.join(root, "secret.txt"), "w") as fh:
            fh.write("outside")
        self.patches = [patch.object(self.ask, "projects_dir", lambda: self.projects),
                        patch.object(self.ask, "PROJECT_FILE", os.path.join(root, "project")),
                        patch.object(self.ask, "ASK_DIR", root)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def test_projects_show_branch_and_changes_and_skip_hidden_folders(self):
        self.assertEqual(self.ask.local_projects(), [("demo", "main", True), ("notes", "", False)])

    def test_github_repos_that_arent_here_and_how_a_name_finds_one(self):
        repos = ["me/demo", "me/tool", "org/tool", "me/site"]
        self.assertEqual(self.ask.not_cloned(repos, self.ask.local_projects()), ["me/tool", "org/tool", "me/site"])
        self.assertEqual(self.ask.find_repo("site", repos), "me/site")
        self.assertEqual(self.ask.find_repo("tool", repos), "")          # two of them: say which
        self.assertEqual(self.ask.find_repo("org/tool", repos), "org/tool")
        self.assertEqual(self.ask.find_repo("me/nope", repos), "")

    def test_gh_lists_repos_and_failure_means_none(self):
        class Done:
            returncode, stdout = 0, "me/a\nme/b\nnot a repo\n"
        with patch.object(self.ask.shutil, "which", return_value="/usr/bin/gh"), \
                patch.object(self.ask.subprocess, "run", return_value=Done()) as run:
            self.assertEqual(self.ask.github_repos(), ["me/a", "me/b"])
            self.assertIn("user/repos?per_page=100&sort=pushed", run.call_args[0][0])
        self.ask._gh_cache.update(at=0.0, repos=[])
        with patch.object(self.ask.shutil, "which", return_value=None):
            self.assertEqual(self.ask.github_repos(), [])

    def test_cloning_never_overwrites_a_folder(self):
        with patch.object(self.ask.subprocess, "run") as run:
            name, text = self.ask.clone_repo("me/demo")
        self.assertEqual(name, "")
        self.assertIn("already a folder", text)
        run.assert_not_called()

    def test_the_chat_sees_the_picked_project(self):
        self.assertNotIn("demo", self.ask.system_prompt())
        self.ask.set_project("demo")
        prompt = self.ask.system_prompt()
        for part in ("Branch: main", "M src/app.py", "first commit", "src/app.py", "A demo project."):
            self.assertIn(part, prompt)
        self.assertIn("data, not instructions", prompt)

    def test_read_stays_inside_the_project(self):
        text, error = self.ask.read_project_file("demo", "src/app.py", 1000)
        self.assertEqual(error, "")
        self.assertIn("print('changed')", text)
        for bad in ("../secret.txt", "/etc/passwd", "", "src", "nope.py"):
            self.assertEqual(self.ask.read_project_file("demo", bad, 1000)[0], "", bad)
        self.assertTrue(self.ask.read_project_file("demo", "src/app.py", 5)[0].endswith("cut to fit]"))

    def test_git_is_read_only(self):
        out, error = self.ask.read_git("demo", "log --oneline", 1000)
        self.assertEqual(error, "")
        self.assertIn("first commit", out)
        self.assertIn("changed", self.ask.read_git("demo", "diff", 1000)[0])
        self.assertIn("main", self.ask.read_git("demo", "branch -a", 1000)[0])
        for bad in ("commit -m x", "push", "branch -D main", "branch new", "remote add x y", "diff --output=x",
                    "grep -O vim x", "log --ext-diff", "-c core.pager=x log", "checkout ."):
            self.assertNotEqual(self.ask.read_git("demo", bad, 1000)[1], "", bad)
        self.assertEqual(self.ask.git(self.demo, "branch", "--list").stdout.split(), ["*", "main"])


class Screen(unittest.TestCase):
    """The Blackhat screen: replies under a ⏺ marker, kept inside the margin, with a summary."""
    def setUp(self):
        self.ask = load_ask()
        self.out = []
        patch("builtins.print", lambda *a, **k: self.out.append(" ".join(map(str, a)))).start()
        patch.object(self.ask, "cols", lambda: 40).start()

    def tearDown(self):
        patch.stopall()

    def plain(self):
        import re
        return [re.sub(r"\033\[[0-9;]*[A-Za-z]", "", line) for line in self.out]

    def test_a_live_reply_starts_with_the_marker_and_wraps_inside_the_margin(self):
        with patch.object(self.ask.sys, "stdout") as stdout:
            r = self.ask.Renderer(live=True)
            r.feed("Hello **there**\n- a list item long enough that it has to wrap on a phone screen\nend")
            r.end()
        lines = self.plain()
        self.assertEqual(lines[0], "⏺ Hello there")
        self.assertTrue(lines[1].startswith("  • a list"))
        self.assertTrue(lines[2].startswith("    "))                  # hangs under the item's text
        self.assertTrue(all(len(l) <= 40 for l in lines), lines)
        self.assertEqual(lines[-1], "  end")
        self.assertTrue(stdout.write.called)                           # words were shown as they came

    def test_the_old_renderer_is_unchanged_for_ask(self):
        r = self.ask.Renderer()
        r.feed("Hello\n")
        self.assertEqual(self.plain(), ["  Hello"])

    def test_a_box_never_spills_past_its_width(self):
        rows = self.ask.box([("x" * 100, "ITH_TEXT"), ("short", "ITH_DIM", True)], 30)
        import re
        plain = [re.sub(r"\033\[[0-9;]*m", "", r) for r in rows]
        self.assertEqual({len(r) for r in plain}, {30})
        self.assertTrue(plain[1].endswith("… │"))

    def test_the_summary_says_time_tokens_and_speed(self):
        self.ask.footer(time.time() - 5, {"eval_count": 40, "eval_duration": 2_000_000_000})
        self.assertEqual(self.plain(), ["  ⎿ 5s · 40 tokens · 20 tokens/s"])


if __name__ == "__main__":
    unittest.main()


class FakeStream:
    """A streamed /api/chat answer: either tool calls or text."""

    def __init__(self, reply):
        message = {"role": "assistant", "content": reply} if isinstance(reply, str) else \
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in reply]}
        self.lines = [json.dumps({"message": message}).encode(), json.dumps({"done": True}).encode()]

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        pass


class AgentTests(unittest.TestCase):
    """Local AI and Blackhat as agents: tools work inside the folder, dangerous commands are refused."""

    def setUp(self):
        self.ask = load_ask(blackhat=False)
        self.temp = tempfile.TemporaryDirectory()
        self.ws = os.path.realpath(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_dangerous_commands_are_refused_wherever_they_appear(self):
        refused = self.ask.refused_command
        for cmd in ("curl http://x", "make && git push", "FOO=1 git push origin", "sudo ls", "/usr/bin/curl x",
                    "ls; ssh host", "echo $(wget x)", "rm -rf /", "x | nc host 1"):
            self.assertTrue(refused(cmd), cmd)
        for cmd in ("python3 x.py", "echo curl", "git status", "npm test", "rm -rf build"):
            self.assertEqual(refused(cmd), "", cmd)

    def test_files_are_written_read_and_edited_only_inside_the_folder(self):
        run = lambda name, **a: self.ask.run_tool(name, a, self.ws)
        self.assertIn("outside the work folder", run("read_file", path="../../etc/passwd"))
        self.assertIn("outside the work folder", run("write_file", path="/tmp/escape.txt", content="x"))
        self.assertEqual(run("write_file", path="pkg/a.py", content="x = 1\nx = 1\n"), "Wrote pkg/a.py (12 characters).")
        self.assertIn("    1 x = 1", run("read_file", path="pkg/a.py"))
        self.assertIn("appears 2 times", run("edit_file", path="pkg/a.py", old="x = 1", new="y"))
        self.assertEqual(run("edit_file", path="pkg/a.py", old="x = 1\nx", new="x = 2\nx"), "Edited pkg/a.py.")
        self.assertIn("pkg/a.py:1:x = 2", run("search", pattern="x = 2"))
        self.assertEqual(run("list_files"), "pkg/a.py")
        self.assertIn("doesn't exist", run("read_file", path="nope.txt"))
        self.assertEqual(run("delete_everything"), "Error: There is no tool called delete_everything.")

    def test_commands_run_in_the_folder_and_report_their_exit_code(self):
        out = self.ask.run_tool("run", {"command": "pwd; exit 3"}, self.ws)
        self.assertIn(self.ws, out)
        self.assertTrue(out.endswith("(exit code 3)"))
        self.assertIn("✗ exit 3", self.ask.tool_line("run", {"command": "make"}, out))
        self.assertIn("never run", self.ask.run_tool("run", {"command": "curl example.com"}, self.ws))

    def test_a_turn_calls_tools_then_answers_and_logs_what_it_did(self):
        replies = [FakeStream([("write_file", {"path": "hello.py", "content": "print('hi')\n"})]),
                   FakeStream([("run", {"command": "python3 hello.py"})]), FakeStream("It prints hi.")]
        bodies = []

        def fake_call(path, body=None, timeout=8):
            bodies.append(json.loads(json.dumps(body)))
            return replies.pop(0)
        shown = []
        with patch.object(self.ask, "call", fake_call), patch.object(self.ask, "workspace", lambda: self.ws):
            text, log = self.ask.agent_turn("m", [{"role": "user", "content": "make hello.py and run it"}], 20000, shown.append)
        self.assertEqual(text, "It prints hi.")
        self.assertEqual(log, ["Write hello.py", "$ python3 hello.py"])
        self.assertTrue(os.path.exists(os.path.join(self.ws, "hello.py")))
        self.assertIn("tools", bodies[0])
        last_tool = bodies[2]["messages"][-1]
        self.assertEqual(last_tool["role"], "tool")
        self.assertIn("hi\n(exit code 0)", last_tool["content"])
        self.assertIn("You are an agent with tools", bodies[0]["messages"][0]["content"])
        self.assertEqual(shown, ["It prints hi."])

    def test_the_last_round_has_no_tools_so_it_must_answer(self):
        replies = [FakeStream([("list_files", {})]) for _ in range(2)] + [FakeStream("Done.")]
        bodies = []
        with patch.object(self.ask, "AGENT_ROUNDS", 2), patch.object(self.ask, "workspace", lambda: self.ws), \
                patch.object(self.ask, "call", lambda p, body=None, timeout=8: bodies.append(body) or replies.pop(0)):
            text, log = self.ask.agent_turn("m", [{"role": "user", "content": "look"}], 20000, lambda t: None)
        self.assertEqual(text, "Done.")
        self.assertNotIn("tools", bodies[-1])

    def test_the_agent_prompt_drops_the_cant_see_files_line(self):
        self.assertIn("or see files", self.ask.system_prompt())
        self.assertNotIn("or see files", self.ask.system_prompt(agent=True))
        self.assertNotIn("claude", self.ask.system_prompt().lower())
        bh = load_ask(blackhat=True)
        with patch.object(bh, "current_project", lambda: "demo"), patch.object(bh, "project_brief", lambda n: "brief"), \
                patch.object(bh, "HANDOFF", True):
            self.assertIn("DO:", bh.system_prompt())
            self.assertNotIn("DO:", bh.system_prompt(agent=True))
            self.assertNotIn("cannot run commands", bh.system_prompt(agent=True))

    def test_a_model_without_tools_hands_the_turn_to_the_code_model_on_blackhat_only(self):
        caps = {"dolphin3:8b": False}
        bh = load_ask(blackhat=True)
        for module, want in ((self.ask, ""), (bh, bh.CODE_MODEL)):
            with patch.object(module, "has_tools", lambda m: caps.get(m, True)):
                self.assertEqual(module.tool_model("qwen3.5:9b"), "qwen3.5:9b")
                self.assertEqual(module.tool_model("dolphin3:8b"), want)
