"""Conservative recovery of the latest missing V3 observation; never collects data."""
import json
import os
import subprocess
import time
from datetime import datetime
from urllib.request import Request, urlopen

PERIOD = 1800
WORKFLOW = "v3-market-flux.yml"

def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("UTC offset required")
    return dt.timestamp()

def attempt(clock, read, list_runs, dispatch):
    now = clock()
    end = int(now) // PERIOD * PERIOD
    # Grace for native cron and enough time to avoid queuing at the boundary.
    if not 360 <= now - end < 1440:
        return "outside_recovery_window"
    if read(f"state/v3_flux/{end-PERIOD}.json") is not None:
        return "archived"
    pointer = json.loads(read("docs/v3/flux-data.json"))
    previous_end = timestamp(pointer["window_end"])
    if (pointer["schema"] != 1 or pointer["scope"] != "market_observation_only"
            or pointer["source"] != "Kraken Spot" or previous_end >= end or previous_end % PERIOD != 0
            or timestamp(pointer["window_start"]) != previous_end-PERIOD):
        return "pointer_not_strictly_older"
    runs = list_runs()
    if not isinstance(runs, list) or not runs:
        return "run_history_unavailable"
    if len(runs) >= 30 and min(timestamp(r["created_at"]) for r in runs) >= end:
        return "run_history_truncated"
    for r in runs:
        if r["status"] != "completed":
            return "collector_busy"
        if timestamp(r["created_at"]) >= end and r["event"] == "workflow_dispatch":
            return "already_attempted"
    # Recheck the clock after network I/O; no cross-slot dispatch.
    if not end + 360 <= clock() < end + 1440:
        return "recovery_window_elapsed"
    dispatch(end)
    return "dispatched"

def collect_recovery(root, requested_slot, clock, collect):
    """Pin one timestamp for validation and market collector slot selection."""
    now = clock()
    end = int(now) // PERIOD * PERIOD
    if requested_slot != str(end) or now >= end + PERIOD - 60:
        return False
    collect(root, now, finished=clock)
    return True


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=30)

def main():
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
            heartbeat = json.load(handle)["workflow_run"]
        if not 0 <= time.time() - timestamp(heartbeat["updated_at"]) < 900:
            print("V3 market recovery skipped: stale heartbeat")
            return
        # Fetch after acquiring the existing watchdog concurrency lock.
        git("fetch", "--no-tags", "origin", "main")
        head = git("rev-parse", "FETCH_HEAD").strip()

        def read(path):
            found = git("ls-tree", "-r", "--name-only", head, "--", path)
            if path not in found.splitlines():
                return None
            return git("show", f"{head}:{path}")

        repo = os.environ["GITHUB_REPOSITORY"]
        token = os.environ["GH_TOKEN"]
        base = f"https://api.github.com/repos/{repo}/actions/workflows/{WORKFLOW}"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

        def list_runs():
            url = base + "/runs?branch=main&per_page=30&exclude_pull_requests=true"
            with urlopen(Request(url, headers=headers), timeout=10) as response:
                return json.load(response)["workflow_runs"]

        def dispatch(end):
            # Recheck latest main after API read, avoiding dispatch if an
            # external fallback wrote during the decision.
            git("fetch", "--no-tags", "origin", "main")
            latest = git("rev-parse", "FETCH_HEAD").strip()
            if latest != head:
                raise ValueError("main changed during recovery check")
            if not end + 360 <= time.time() < end + 1440:
                raise ValueError("recovery window elapsed")
            data = json.dumps({"ref": "main", "inputs": {"recovery_slot": str(end)}}).encode()
            request = Request(base + "/dispatches", data=data,
                              headers={**headers, "Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=10) as response:
                if response.status not in (200, 201, 202, 204):
                    raise ValueError("unexpected dispatch status")

        print("V3 market recovery:", attempt(time.time, read, list_runs, dispatch))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        # Fail closed. Never expose API errors, details or tokens; never retry the POST.
        print("V3 market recovery unavailable:", type(error).__name__)

if __name__ == "__main__":
    main()
