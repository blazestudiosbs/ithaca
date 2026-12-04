"""Run with: python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bin"))
import ith_prompt  # noqa: E402

HERE = os.path.dirname(__file__)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as handle:
        return handle.read()


class ParseTests(unittest.TestCase):
    def test_real_permission_prompt(self):
        dialog = ith_prompt.parse(fixture("permission_prompt.txt"))
        self.assertEqual(dialog["question"], "Do you want to proceed?")
        self.assertEqual(dialog["options"], [{"key": "1", "label": "Yes"}, {"key": "2", "label": "No"}])
        self.assertIn("curl -sI https://example.com", dialog["detail"])
        self.assertIn("Bash command", dialog["detail"])

    def test_numbered_list_in_claudes_text_is_not_a_dialog(self):
        text = "Here is the plan:\n1. Add the route\n2. Write tests\n3. Update docs\n\n> \n"
        self.assertIsNone(ith_prompt.parse(text))

    def test_answered_dialog_with_output_below_is_not_live(self):
        text = fixture("permission_prompt.txt").replace("Esc to cancel · Tab to amend", "HTTP/2 200\ncontent-type: text/html")
        self.assertIsNone(ith_prompt.parse(text))

    def test_boxed_dialog_from_older_versions(self):
        text = ("╭──────────────────────────────╮\n│ Bash command                 │\n│   git push origin main       │\n"
                "│ Do you want to proceed?      │\n│ ❯ 1. Yes                     │\n│   2. Yes, and don't ask again │\n"
                "│   3. No (esc)                │\n╰──────────────────────────────╯\n")
        dialog = ith_prompt.parse(text)
        self.assertEqual(dialog["question"], "Do you want to proceed?")
        self.assertEqual(len(dialog["options"]), 3)
        self.assertIn("git push origin main", dialog["detail"])

    def test_fingerprint_changes_with_the_question(self):
        first = ith_prompt.parse(fixture("permission_prompt.txt"))
        second = ith_prompt.parse(fixture("permission_prompt.txt").replace("curl -sI https://example.com", "curl -sI https://example.org"))
        self.assertNotEqual(ith_prompt.fingerprint(first), ith_prompt.fingerprint(second))
        self.assertEqual(ith_prompt.fingerprint(first), ith_prompt.fingerprint(ith_prompt.parse(fixture("permission_prompt.txt"))))

    def test_standing_options(self):
        self.assertTrue(ith_prompt.STANDING.search("Yes, and don't ask again for git push commands"))
        self.assertFalse(ith_prompt.STANDING.search("Yes"))


if __name__ == "__main__":
    unittest.main()
