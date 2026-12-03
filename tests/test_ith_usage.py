"""The Claude usage bar: one bar, a colour per limit, smaller limits drawn over larger ones."""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "bin"
loader = importlib.machinery.SourceFileLoader("ith_usage", str(BIN / "ith-usage"))
spec = importlib.util.spec_from_loader(loader.name, loader)
usage = importlib.util.module_from_spec(spec)
loader.exec_module(usage)


class LayeredBar(unittest.TestCase):
    def test_smaller_limits_sit_on_top_of_larger_ones(self):
        self.assertEqual(usage.cells([("wk", 60), ("5h", 20)], 10), ["5h"] * 2 + ["wk"] * 4 + [None] * 4)
        self.assertEqual(usage.cells([("5h", 100), ("wk", 30), ("mo", 50)], 10), ["wk"] * 3 + ["mo"] * 2 + ["5h"] * 5)

    def test_tmux_bar_colours_each_limit(self):
        with patch.object(usage, "layers", return_value=[("5h", 50), ("wk", 95)]), \
             patch.dict(os.environ, {"ITH_CYAN": "#c", "ITH_ACCENT": "#a", "ITH_DIM": "#d", "ITH_RED": "#r"}):
            out = usage.bar(tmux=True)
        self.assertTrue(out.startswith("#[fg=#c]████#[fg=#a]████"))
        self.assertIn("#[fg=#c]5h 50%", out)
        self.assertIn("#[fg=#r]wk 95%", out)          # nearly out: shown in red

    def test_a_limit_past_its_reset_time_reads_zero(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rl.json")
            with open(path, "w") as fh:
                json.dump({"updated_at": 100, "five_hour": {"used_percentage": 80, "resets_at": 200},
                           "seven_day": {"used_percentage": 40, "resets_at": 9999}}, fh)
            with patch.object(usage, "LIMIT_FILES", [path]):
                lim = usage.limits(now=500)
        self.assertEqual(lim["five_hour"]["used"], 0.0)
        self.assertTrue(lim["five_hour"]["rolled_over"])
        self.assertEqual(lim["seven_day"]["used"], 40.0)


if __name__ == "__main__":
    unittest.main()
