"""Non-force publication of one already-calculated V3 research commit.

Retry only a ref race against independent flux observations / research journal
edits. Never merge competing state, source changes, or Alpha changes.
No collection, API-model call or simulation is repeated.
"""
import subprocess
from pathlib import Path

OUTPUTS = {
    "state/seiko_v3/bars.json", "state/seiko_v3/continuity.json",
    "state/seiko_v3/legacy_archive.json", "state/seiko_v3/roster.json",
    "docs/v3/status.json", "docs/v3/archive.json", "docs/v3/replay.json",
    "docs/v3/legacy-summary.json", "docs/v3/capital.json",
    "docs/legacy.html", "docs/index.html",
    "reports/challenger_walkforward.json", "reports/challenger_candles.json",
    "reports/ai_research.md", "reports/ai_research_status.json",
    "reports/ai_research_proposals.json",
}


def git(root, *args, check=True):
    return subprocess.run(["git", *args], cwd=root, check=check, capture_output=True)


def names(root, left, right):
    return set(git(root, "diff", "--no-renames", "--name-only", "-z", left, right)
               .stdout.decode().rstrip("\0").split("\0")) - {""}


def snapshot(root):
    paths = names(root, "HEAD^", "HEAD")
    if not paths or not paths <= OUTPUTS:
        raise RuntimeError("unexpected research publication paths")
    return {p: git(root, "show", f"HEAD:{p}").stdout for p in paths}


def independent(path):
    return (path in {"docs/v3/flux-data.json", "docs/v3/journal-recherche.html",
                     "reports/gpt_supervision_latest.md"}
            or (path.startswith("state/v3_flux/") and path.endswith(".json")
                and path[len("state/v3_flux/"):-5].isdigit()))


def publish(root, attempts=3):
    root = Path(root)
    original = snapshot(root)
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout:
        raise RuntimeError("dirty research publication worktree")
    for attempt in range(attempts):
        if git(root, "push", "origin", "HEAD:main", check=False).returncode == 0:
            return "published"
        git(root, "fetch", "origin", "main")
        remote = "origin/main"
        if git(root, "merge-base", "--is-ancestor", "HEAD", remote, check=False).returncode == 0:
            return "already_published"
        if git(root, "merge-base", "--is-ancestor", "HEAD^", remote, check=False).returncode:
            raise RuntimeError("publication base is not an ancestor of main")
        changed = names(root, "HEAD^", remote)
        if not changed or not all(independent(p) for p in changed):
            raise RuntimeError("main changed outside independent publication paths")
        if attempt + 1 == attempts:
            break
        if git(root, "rebase", remote, check=False).returncode:
            git(root, "rebase", "--abort", check=False)
            raise RuntimeError("research publication rebase conflict")
        if snapshot(root) != original:
            raise RuntimeError("research output changed during retry")
    raise RuntimeError("non-force research publication retries exhausted")


if __name__ == "__main__":
    print("V3 research publication:", publish(Path.cwd()))
