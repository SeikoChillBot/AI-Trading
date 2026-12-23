"""Publish an already captured flux observation without recollecting on a ref race.

Only the two known paths may be touched. Every attempt is a non-force push.
A newer or duplicate observation on origin is authoritative; never replace it.
"""
import json
import subprocess
from pathlib import Path
from datetime import datetime

LATEST = "docs/v3/flux-data.json"
PREFIX = "state/v3_flux/"


def git(root, *args, check=True):
    return subprocess.run(["git", *args], cwd=root, check=check, capture_output=True)


def read_at(root, ref, path):
    result = git(root, "show", f"{ref}:{path}", check=False)
    if result.returncode:
        return None
    return result.stdout


def observation_end(raw):
    obj = json.loads(raw)
    if (obj.get("schema"), obj.get("source"), obj.get("scope")) != (
        1, "Kraken Spot", "market_observation_only"
    ):
        raise ValueError("unexpected observation schema")
    return datetime.fromisoformat(obj["window_end"])


def local_observation(root):
    paths = set(git(root, "diff", "--name-only", "HEAD^", "HEAD").stdout.decode().splitlines())
    archives = paths - {LATEST}
    if LATEST not in paths or len(archives) != 1:
        raise RuntimeError("publication commit must contain exactly archive and latest")
    archive = archives.pop()
    if not archive.startswith(PREFIX) or not archive[len(PREFIX):-5].isdigit() or not archive.endswith(".json"):
        raise RuntimeError("unexpected archive path")
    data = read_at(root, "HEAD", archive)
    if data is None or read_at(root, "HEAD", LATEST) != data:
        raise RuntimeError("archive and latest must be byte-identical")
    end = observation_end(data)
    if int(end.timestamp()) - 1800 != int(archive[len(PREFIX):-5]):
        raise RuntimeError("slot does not match archive name")
    return archive, data, end


def publish(root, attempts=3):
    root = Path(root)
    archive, data, end = local_observation(root)
    for i in range(attempts):
        if git(root, "push", "origin", "HEAD:main", check=False).returncode == 0:
            return "published"
        git(root, "fetch", "origin", "main")
        remote = "origin/main"
        existing = read_at(root, remote, archive)
        latest = read_at(root, remote, LATEST)
        if latest is None:
            raise RuntimeError("missing origin latest observation")
        remote_end = observation_end(latest)
        if existing is not None:
            if remote_end < end:
                raise RuntimeError("archive exists but latest is inconsistent")
            return "already_recorded"
        if remote_end > end:
            return "newer_observation"
        if remote_end == end:
            raise RuntimeError("latest exists without its archive")
        if i == attempts - 1:
            break
        if git(root, "rebase", remote, check=False).returncode:
            git(root, "rebase", "--abort", check=False)
            raise RuntimeError("observation rebase conflicted; preserve the collected commit")
        if local_observation(root) != (archive, data, end):
            raise RuntimeError("observation changed during retry")
    raise RuntimeError("non-force publication retries exhausted")


if __name__ == "__main__":
    print(publish(Path.cwd()))
