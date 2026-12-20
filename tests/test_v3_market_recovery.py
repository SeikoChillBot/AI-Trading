import json
import unittest
from unittest.mock import Mock
from research.v3_market_recovery import attempt, collect_recovery

END = 1800000

def stamp(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat()

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = Mock(return_value=END+420)
        self.archive = None
        self.pointer = {"schema": 1, "source":"Kraken Spot", "scope":"market_observation_only",
                        "window_start": stamp(END-3600), "window_end": stamp(END-1800)}
        self.runs = Mock(return_value=[{"created_at":stamp(END-1800),"status":"completed","event":"schedule"}])
        self.dispatch = Mock()

    def read(self, path):
        if path.startswith("state"):
            self.assertEqual(path, f"state/v3_flux/{END-1800}.json")
            return self.archive
        return json.dumps(self.pointer)

    def call(self):
        return attempt(self.now,self.read,self.runs,self.dispatch)

    def test_single_attempt(self):
        self.assertEqual(self.call(),"dispatched")
        self.runs.return_value.append({"created_at":stamp(END+420),"status":"completed","event":"workflow_dispatch"})
        self.assertEqual(self.call(),"already_attempted")
        self.dispatch.assert_called_once_with(END)

    def test_old_queued_collector(self):
        self.runs.return_value[0]["status"]="queued"
        self.assertEqual(self.call(),"collector_busy")
        self.dispatch.assert_not_called()

    def test_existing_archive_avoids_api(self):
        self.archive = "{}"
        self.assertEqual(self.call(),"archived")
        self.runs.assert_not_called()
        self.dispatch.assert_not_called()

    def test_pointer_current_or_future_disagrees_with_archives(self):
        for end in (END, END+1800):
            self.pointer.update(window_end=stamp(end), window_start=stamp(end-1800))
            self.assertEqual(self.call(),"pointer_not_strictly_older")
        self.runs.assert_not_called()
        self.dispatch.assert_not_called()

    def test_clock_boundaries(self):
        self.now.return_value = END+359
        self.assertEqual(self.call(),"outside_recovery_window")
        self.now.side_effect = [END+500, END+1810]
        self.assertEqual(self.call(),"recovery_window_elapsed")
        self.dispatch.assert_not_called()

    def test_api_unavailable_and_empty_fails_closed(self):
        self.runs.return_value=[]
        self.assertEqual(self.call(),"run_history_unavailable")
        self.runs.side_effect = OSError("offline")
        with self.assertRaises(OSError):
            self.call()
        self.dispatch.assert_not_called()

    def test_collection_late_runner_and_pinned_now(self):
        collector = Mock()
        clock = Mock(return_value=END+1801)
        self.assertFalse(collect_recovery("/root", str(END), clock, collector))
        collector.assert_not_called()
        # Collector still receives exact validated time even if next read crosses into next slot.
        clock.side_effect = [END+500, END+1801]
        self.assertTrue(collect_recovery("/root", str(END), clock, collector))
        collector.assert_called_once_with("/root", END+500, finished=clock)
