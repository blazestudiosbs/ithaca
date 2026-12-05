"""Pictures sent with a coding task: validated, saved in the task's copy and kept out of git."""
import base64
import importlib.machinery
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
loader = importlib.machinery.SourceFileLoader("ith_answer", str(BIN / "ith-answer"))
spec = importlib.util.spec_from_loader(loader.name, loader)
answer = importlib.util.module_from_spec(spec)
loader.exec_module(answer)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def pic(raw):
    return {"name": "x", "data": base64.b64encode(raw).decode()}


class TaskImages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name
        subprocess.run(["git", "init", "-q", self.folder], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_saves_and_excludes_from_git(self):
        paths, problem = answer.save_task_images(self.folder, [pic(PNG), pic(b"RIFF\0\0\0\0WEBPxx")])
        self.assertEqual(problem, "")
        self.assertEqual(paths, [".ithaca-images/picture-1.png", ".ithaca-images/picture-2.webp"])
        self.assertEqual((Path(self.folder) / paths[0]).read_bytes(), PNG)
        status = subprocess.run(["git", "-C", self.folder, "status", "--porcelain"], capture_output=True, text=True).stdout
        self.assertEqual(status, "")
        answer.save_task_images(self.folder, [pic(PNG)])
        exclude = (Path(self.folder) / ".git/info/exclude").read_text()
        self.assertEqual(exclude.count(".ithaca-images/"), 1)

    def test_refuses_bad_pictures(self):
        for bad in ([pic(b"not a picture")], [pic(b"")], [{"data": "!!!"}], [pic(PNG)] * 7,
                    [pic(PNG + b"0" * answer.MAX_IMAGE_BYTES)], "x"):
            paths, problem = answer.save_task_images(self.folder, bad)
            self.assertEqual((paths, bool(problem)), ([], True), bad if len(str(bad)) < 80 else "big")
        self.assertFalse((Path(self.folder) / ".ithaca-images").exists())

    def test_none_is_fine(self):
        self.assertEqual(answer.save_task_images(self.folder, []), ([], ""))


if __name__ == "__main__":
    unittest.main()
