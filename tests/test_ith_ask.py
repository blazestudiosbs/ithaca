"""The Blackhat tab's GPU swap: the main model gives the GPU to the uncensored one, and gets it back."""
import importlib.machinery
import importlib.util
import os
import sys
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
        self.patches = [patch.object(self.ask, "call", self.ollama), patch.object(self.ask, "say", lambda *a, **k: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_the_main_model_makes_room_once_and_comes_back_to_stay(self):
        swap = self.ask.GpuSwap(idle=600)
        swap.begin("dolphin3:8b")
        swap.end()
        swap.begin("dolphin3:8b")          # later messages don't unload anything again
        swap.end()
        self.assertEqual(self.ollama.calls, [("/api/generate", "qwen3.5:9b", 0)])
        self.assertFalse(swap.due(swap.last + 599))
        self.assertTrue(swap.due(swap.last + 600))
        swap.give_back(announce=False)
        self.assertEqual(self.ollama.calls[1:], [("/api/generate", "dolphin3:8b", 0), ("/api/generate", "qwen3.5:9b", -1)])
        self.assertFalse(swap.due(swap.last + 10_000))   # given back once

    def test_never_given_back_mid_reply(self):
        swap = self.ask.GpuSwap(idle=1)
        swap.begin("dolphin3:8b")
        self.assertFalse(swap.due(swap.last + 3600))

    def test_switching_uncensored_models_drops_the_previous_one(self):
        swap = self.ask.GpuSwap()
        swap.begin("dolphin3:8b")
        swap.end()
        swap.begin("other-uncensored:7b")
        self.assertEqual(self.ollama.calls[-1], ("/api/generate", "dolphin3:8b", 0))
        self.assertEqual(swap.active, "other-uncensored:7b")

    def test_closing_the_tab_hands_the_gpu_back_from_a_detached_helper(self):
        swap = self.ask.GpuSwap()
        swap.begin("dolphin3:8b")
        with patch.object(self.ask.subprocess, "Popen") as popen:
            swap.hand_off()
            swap.hand_off()                # twice is harmless
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(popen.call_args[0][0][-2:], ["--restore-gpu", "dolphin3:8b"])
        self.assertTrue(popen.call_args[1]["start_new_session"])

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
