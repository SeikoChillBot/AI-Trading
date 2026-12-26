import subprocess
import tempfile
import unittest
from pathlib import Path
from research.v3_research_publish import publish


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL).decode().strip()


def commit(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    git(root, "add", path)
    git(root, "commit", "-m", text)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        git(d, "init", "--bare", "--initial-branch=main", "origin.git")
        self.a, self.b = d / "a", d / "b"
        git(d, "clone", "origin.git", "a")
        for p in [self.a]:
            git(p, "config", "user.name", "test")
            git(p, "config", "user.email", "test@example.invalid")
        commit(self.a, "docs/v3/status.json", "original")
        git(self.a, "push", "origin", "HEAD:main")
        git(d, "clone", "origin.git", "b")
        git(self.b, "config", "user.name", "test")
        git(self.b, "config", "user.email", "test@example.invalid")

    def race(self, path):
        commit(self.a, "docs/v3/status.json", "calculated")
        commit(self.b, path, "concurrent")
        git(self.b, "push", "origin", "HEAD:main")

    def test_independent_flux_race_preserves_exact_outputs(self):
        self.race("state/v3_flux/1800.json")
        self.assertEqual(publish(self.a), "published")
        git(self.b, "pull", "--ff-only")
        self.assertEqual((self.b / "docs/v3/status.json").read_text(), "calculated")
        self.assertEqual((self.b / "state/v3_flux/1800.json").read_text(), "concurrent")

    def test_concurrent_state_fails_closed(self):
        self.race("docs/v3/status.json")
        with self.assertRaises(RuntimeError):
            publish(self.a)
        self.assertEqual(git(self.b, "show", "origin/main:docs/v3/status.json"), "concurrent")

    def test_alpha_and_source_changes_fail_closed(self):
        self.race("project_alpha/data/state.json")
        with self.assertRaises(RuntimeError):
            publish(self.a)
        self.assertEqual(git(self.b, "show", "origin/main:project_alpha/data/state.json"), "concurrent")

    def test_unrecognized_local_paths_never_pushed(self):
        commit(self.a, "project_alpha/data/state.json", "unexpected")
        with self.assertRaises(RuntimeError):
            publish(self.a)
        self.assertEqual(git(self.b, "show", "origin/main:docs/v3/status.json"), "original")

    def test_normal_publish(self):
        commit(self.a, "docs/v3/status.json", "calculated")
        self.assertEqual(publish(self.a), "published")


if __name__ == "__main__":
    unittest.main()
