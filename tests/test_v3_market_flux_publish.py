import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone

from research.v3_flux_publish import publish, LATEST, PREFIX


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).decode().strip()


def write(root, path, text):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def record(root, start, label):
    end = datetime.fromtimestamp(start + 1800, timezone.utc).isoformat()
    raw = json.dumps(dict(schema=1, source="Kraken Spot",
                          scope="market_observation_only", window_end=end,
                          label=label)) + "\n"
    archive = f"{PREFIX}{start}.json"
    write(root, archive, raw)
    write(root, LATEST, raw)
    git(root, "add", archive, LATEST)
    git(root, "commit", "-m", label)
    return archive, raw


class FluxPublicationRace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        remote = d / "origin.git"
        git(d, "init", "--bare", "--initial-branch=main", str(remote))
        self.a = d / "a"
        git(d, "clone", str(remote), str(self.a))
        self.configure(self.a)
        record(self.a, 1800, "initial")
        git(self.a, "push", "origin", "HEAD:main")
        self.b = d / "b"
        git(d, "clone", str(remote), str(self.b))
        self.configure(self.b)

    def configure(self, root):
        git(root, "config", "user.name", "test")
        git(root, "config", "user.email", "test@example.invalid")

    def test_unrelated_race_republishes_identical_observation(self):
        archive, raw = record(self.a, 3600, "captured")
        write(self.b, "journal.html", "research")
        git(self.b, "add", "journal.html")
        git(self.b, "commit", "-m", "unrelated")
        git(self.b, "push", "origin", "HEAD:main")
        self.assertEqual(publish(self.a), "published")
        git(self.b, "pull", "--ff-only")
        self.assertEqual((self.b / archive).read_text(), raw)
        self.assertEqual((self.b / LATEST).read_text(), raw)
        self.assertEqual((self.b / "journal.html").read_text(), "research")

    def test_duplicate_slot_never_overwrites_remote_archive(self):
        archive, _ = record(self.a, 3600, "captured")
        _, other = record(self.b, 3600, "other")
        git(self.b, "push", "origin", "HEAD:main")
        self.assertEqual(publish(self.a), "already_recorded")
        self.assertEqual((self.b / archive).read_text(), other)

    def test_newer_slot_not_replaced_or_backfilled(self):
        archive, _ = record(self.a, 3600, "old")
        _, newer = record(self.b, 5400, "new")
        git(self.b, "push", "origin", "HEAD:main")
        self.assertEqual(publish(self.a), "newer_observation")
        self.assertFalse((self.b / archive).exists())
        self.assertEqual((self.b / LATEST).read_text(), newer)

    def test_unexpected_changes_rejected(self):
        record(self.a, 3600, "captured")
        write(self.a, "other.txt", "not a flux record")
        git(self.a, "add", "other.txt")
        git(self.a, "commit", "--amend", "--no-edit")
        with self.assertRaises(RuntimeError):
            publish(self.a)


if __name__ == "__main__":
    unittest.main()
