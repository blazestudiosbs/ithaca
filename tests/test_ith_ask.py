"""The Blackhat tab's GPU swap: the main model gives the GPU to the uncensored one, and gets it back."""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import time
import unittest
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


if __name__ == "__main__":
    unittest.main()
