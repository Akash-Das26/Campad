"""Tests for scripts/check_diff_sane.sh (one-commit diff guard).

Each test builds a small temporary git repo and runs the repo copy of the
script against a commit. The real history is not read.
"""
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_diff_sane.sh")


def readme(sections=9, body=2):
    lines = ["# campad", ""]
    for i in range(1, sections + 1):
        lines.append(f"## Section {i}")
        lines.append("")
        for j in range(body):
            lines.append(f"text {i}.{j}")
        lines.append("")
    return "\n".join(lines) + "\n"


def logdoc(sections=7, body=2):
    lines = ["# campad research log", ""]
    for i in range(1, sections + 1):
        lines.append(f"## Log {i}")
        lines.append("")
        for j in range(body):
            lines.append(f"log {i}.{j}")
        lines.append("")
    return "\n".join(lines) + "\n"


class Repo:
    def __init__(self, path):
        self.path = path
        self.git("init", "-q")

    def git(self, *args):
        res = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.path, capture_output=True, text=True)
        if res.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {res.stderr}")
        return res

    def write(self, name, text):
        path = os.path.join(self.path, name)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        mode = "wb" if isinstance(text, bytes) else "w"
        with open(path, mode) as fh:
            fh.write(text)

    def commit(self, message="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(self, commit="HEAD"):
        return subprocess.run(["sh", SCRIPT, commit], cwd=self.path,
                              capture_output=True, text=True)


class TestCheckDiffSane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(tmp.name)
        self.repo.write("README.md", readme())
        self.repo.write("big.txt", "".join(f"line {i}\n" for i in range(2500)))
        self.repo.write("mid.txt", "".join(f"line {i}\n" for i in range(100)))
        self.repo.write("small.txt", "line\n" * 10)
        self.repo.write("blob.bin", b"\x00\x01\x02\x03" * 500)
        self.repo.commit("base")

    def assertPass(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("RESULT: PASS", res.stdout)

    def assertFail(self, res):
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("RESULT: FAIL", res.stdout)

    def test_small_edit_passes(self):
        self.repo.write("mid.txt", "".join(f"line {i}\n" for i in range(95)))
        self.repo.write("README.md", readme().replace("text 1.0", "changed"))
        self.repo.commit()
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("README.md top-level headings=9", res.stdout)
        self.assertIn("skip docs/research-log.md not in commit", res.stdout)

    def test_loses_over_20_percent_fails(self):
        # 100 -> 70 lines: 30 lost (under 200) but 30.0% > 20%.
        self.repo.write("mid.txt", "".join(f"line {i}\n" for i in range(70)))
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL mid.txt", res.stdout)
        self.assertIn("(30.0%)", res.stdout)

    def test_exactly_20_percent_and_200_lines_passes(self):
        self.repo.write("big.txt", "".join(f"line {i}\n" for i in range(2300)))
        self.repo.commit()
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("removed=200 (8.0%)", res.stdout)

    def test_loses_more_than_200_lines_fails(self):
        # 2500 -> 2299: 201 lost (8.0% only) but > 200 lines.
        self.repo.write("big.txt", "".join(f"line {i}\n" for i in range(2299)))
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL big.txt", res.stdout)
        self.assertIn("lost 201 lines (> 200)", res.stdout)

    def test_deleted_text_file_fails(self):
        os.unlink(os.path.join(self.repo.path, "small.txt"))
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL small.txt", res.stdout)
        self.assertIn("100.0%", res.stdout)

    def test_rename_without_loss_passes(self):
        self.repo.git("mv", "mid.txt", "moved.txt")
        self.repo.commit("rename")
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("ok   mid.txt -> moved.txt before=100 after=100 removed=0",
                      res.stdout)

    def test_rename_into_folder_without_loss_passes(self):
        self.repo.git("mv", "mid.txt", "tools_mid.txt")
        self.repo.commit("rename to prefixed name")
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("ok   mid.txt -> tools_mid.txt", res.stdout)

    def test_rename_with_over_20_percent_loss_fails(self):
        self.repo.git("mv", "mid.txt", "moved.txt")
        self.repo.write("moved.txt", "".join(f"line {i}\n" for i in range(70)))
        self.repo.commit("rename and trim")
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL mid.txt -> moved.txt", res.stdout)
        self.assertIn("before=100 after=70 removed=30", res.stdout)
        self.assertIn("(30.0%)", res.stdout)

    def test_rename_with_small_loss_passes(self):
        self.repo.git("mv", "mid.txt", "moved.txt")
        self.repo.write("moved.txt", "".join(f"line {i}\n" for i in range(90)))
        self.repo.commit("rename and trim slightly")
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("ok   mid.txt -> moved.txt before=100 after=90 removed=10",
                      res.stdout)

    def test_binary_file_shrink_skipped(self):
        self.repo.write("blob.bin", b"\x00\x01\x02\x03" * 10)
        self.repo.commit()
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("skip blob.bin binary", res.stdout)

    def test_readme_with_6_headings_fails(self):
        text = readme()
        for i in (1, 2, 3):
            text = text.replace(f"## Section {i}\n", f"### Section {i}\n")
        self.repo.write("README.md", text)
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL README.md top-level headings=6 (< 7)", res.stdout)

    def test_readme_with_7_headings_passes(self):
        text = readme()
        for i in (1, 2):
            text = text.replace(f"## Section {i}\n", f"### Section {i}\n")
        self.repo.write("README.md", text)
        self.repo.commit()
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("README.md top-level headings=7", res.stdout)

    def test_fenced_headings_not_counted(self):
        text = readme()
        for i in (1, 2, 3):
            text = text.replace(f"## Section {i}\n", f"### Section {i}\n")
        text += "```bash\n## fake one\n## fake two\n```\n"
        self.repo.write("README.md", text)
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL README.md top-level headings=6 (< 7)", res.stdout)

    def test_log_with_4_headings_fails(self):
        self.repo.write("docs/research-log.md", logdoc(4))
        self.repo.commit()
        res = self.repo.check()
        self.assertFail(res)
        self.assertIn("FAIL docs/research-log.md top-level headings=4 (< 5)",
                      res.stdout)

    def test_log_with_5_headings_passes(self):
        self.repo.write("docs/research-log.md", logdoc(5))
        self.repo.commit()
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("docs/research-log.md top-level headings=5", res.stdout)

    def test_missing_log_is_skipped(self):
        res = self.repo.check()
        self.assertPass(res)
        self.assertIn("skip docs/research-log.md not in commit", res.stdout)

    def test_root_commit_passes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Repo(tmp.name)
        repo.write("README.md", readme())
        repo.write("a.txt", "line\n" * 5)
        repo.commit("root")
        self.assertPass(repo.check())

    def test_bad_commit_is_usage_error(self):
        res = self.repo.check("does-not-exist")
        self.assertEqual(res.returncode, 2)
        self.assertIn("not a commit", res.stderr)

    def test_too_many_arguments_is_usage_error(self):
        res = subprocess.run(["sh", SCRIPT, "HEAD", "HEAD"], cwd=self.repo.path,
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
