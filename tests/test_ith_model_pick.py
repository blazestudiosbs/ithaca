"""Our model picker for hand-offs: named model first, then the job's size, then your limits."""
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

loader = importlib.machinery.SourceFileLoader("ith_model_pick", str(Path(__file__).resolve().parents[1] / "bin" / "ith-model-pick"))
spec = importlib.util.spec_from_loader(loader.name, loader)
pick_mod = importlib.util.module_from_spec(spec)
loader.exec_module(pick_mod)
pick = pick_mod.pick
LOW = {"five_hour": 10, "seven_day": 20}


class Picks(unittest.TestCase):
    def test_small_ordinary_and_hard_jobs(self):
        self.assertEqual(pick({"task": "fix the typo in README.md"}, LOW)[0], "haiku")
        self.assertEqual(pick({"task": "add a delete button to the settings page"}, LOW)[0], "sonnet")
        self.assertEqual(pick({"task": "refactor the auth module and fix the race condition"}, LOW)[0], "opus")
        self.assertEqual(pick({"task": "update a.py b.py c.py d.py e.py to the new API"}, LOW)[0], "opus")

    def test_repeated_failures_get_the_strongest(self):
        notes = "Error: x\n" * 3 + "Traceback ...\n" * 200
        self.assertEqual(pick({"task": "make the build pass", "notes": notes}, LOW)[0], "opus")

    def test_naming_a_model_wins_even_near_the_limit(self):
        self.assertEqual(pick({"task": "use opus to fix the typo"}, {"five_hour": 99})[0], "opus")
        self.assertEqual(pick({"task": "with haiku: refactor everything"}, LOW)[0], "haiku")

    def test_limits_step_the_model_down(self):
        self.assertEqual(pick({"task": "redesign the scheduler"}, {"five_hour": 85, "seven_day": 20})[0], "sonnet")
        self.assertEqual(pick({"task": "redesign the scheduler"}, {"five_hour": 10, "seven_day": 90})[0], "sonnet")
        self.assertEqual(pick({"task": "add a delete button"}, {"five_hour": 96})[0], "haiku")
        self.assertEqual(pick({"task": "fix the typo"}, {"five_hour": 96})[0], "haiku")


if __name__ == "__main__":
    unittest.main()
