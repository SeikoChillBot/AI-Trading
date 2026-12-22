import os
import subprocess
import sys
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from test_spot_ledger_pilot import policy, frame
from research_tools.spot_ledger_store import Store
from research_tools.spot_quote_pilot import Unavailable


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"private.sqlite"
        self.conn=sqlite3.connect(self.path)
        self.store=Store(self.conn)
        self.policy=policy()
        self.identity=self.policy.identity
        self.initial=self.store.register(self.policy,registered_at=self.policy.registered_at)

    def tearDown(self):
        self.conn.close()
        self.temp.cleanup()

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM pilot_events").fetchone()[0]

    def test_roundtrip_reopen(self):
        a=self.store.submit(self.identity,**frame())
        b=self.store.submit(self.identity,**frame(1,signal="exit"))
        self.conn.close()
        self.conn=sqlite3.connect(self.path)
        self.store=Store(self.conn)
        self.assertEqual(self.store.read(self.identity),b)
        self.assertEqual(self.store.register(self.policy,registered_at=self.policy.registered_at),b)
        self.assertEqual(self.count(),2)

    def test_registration_mismatch(self):
        with self.assertRaises(Unavailable):
            self.store.register(self.policy,registered_at=self.policy.registered_at+timedelta(seconds=1))

    def test_unregistered(self):
        with self.assertRaises(Unavailable):
            self.store.submit("b"*64,**frame())
        self.assertEqual(self.count(),0)

    def test_duplicate_and_old(self):
        a=self.store.submit(self.identity,**frame())
        self.assertEqual(self.store.submit(self.identity,**frame(signal="exit")),a)
        self.assertEqual(self.store.submit(self.identity,**frame(-1)),a)
        self.assertEqual(self.count(),1)

    def test_gap_terminal_persisted(self):
        a=self.store.submit(self.identity,**frame())
        b=self.store.submit(self.identity,**frame(2))
        self.assertTrue(b.halted)
        self.assertEqual(b.accounts,a.accounts)
        self.assertEqual(self.store.read(self.identity),b)
        self.assertEqual(self.store.submit(self.identity,**frame(1)),b)
        self.assertEqual(self.count(),2)

    def test_no_raw_quote(self):
        self.store.submit(self.identity,**frame())
        payload=self.conn.execute("SELECT payload FROM pilot_events").fetchone()[0]
        self.assertNotIn('"asks"',payload)
        self.assertNotIn('"bids"',payload)
        self.assertNotIn('"price_assumption"',payload)
        self.assertNotIn('"server_unix"',payload)

    def test_append_only(self):
        self.store.submit(self.identity,**frame())
        for sql in ("UPDATE pilot_events SET payload='tampered'",
                    "DELETE FROM pilot_events",
                    "UPDATE pilot_registry SET policy='tampered'",
                    "DELETE FROM pilot_registry",
                    "INSERT OR REPLACE INTO pilot_registry SELECT * FROM pilot_registry",
                    "INSERT OR REPLACE INTO pilot_events SELECT * FROM pilot_events"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(self.count(),1)

    def test_abort_rolls_back(self):
        self.conn.execute("CREATE TRIGGER inject_failure BEFORE INSERT ON pilot_events BEGIN SELECT RAISE(ABORT,'test crash'); END;")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.submit(self.identity,**frame())
        self.assertEqual(self.store.read(self.identity),self.initial)
        self.assertEqual(self.count(),0)
        self.conn.execute("DROP TRIGGER inject_failure")
        self.conn.commit()
        self.assertEqual(self.store.submit(self.identity,**frame()).observations,1)

    def test_process_exit_with_uncommitted_append(self):
        # Abrupt process termination after an actual SQLite insert, before commit.
        # Uses synthetic data only and a temporary private file.
        script = """import sqlite3,os,sys
c=sqlite3.connect(sys.argv[1])
c.execute('BEGIN IMMEDIATE')
c.execute('INSERT INTO pilot_events VALUES (?,?,?,?,?,?)',
          (sys.argv[2],0,'uncommitted','synthetic','test','test'))
os._exit(47)
"""
        r=subprocess.run([sys.executable,"-c",script,str(self.path),self.identity],timeout=10)
        self.assertEqual(r.returncode,47)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.store.read(self.identity),self.initial)
        self.assertEqual(self.store.submit(self.identity,**frame()).observations,1)

    def test_exception_rolls_back(self):
        with patch("research_tools.spot_ledger_store.advance",side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                self.store.submit(self.identity,**frame())
        self.assertEqual(self.store.read(self.identity),self.initial)

    def test_detect_accidental_corruption(self):
        self.store.submit(self.identity,**frame())
        self.conn.execute("DROP TRIGGER pilot_events_no_update")
        self.conn.execute("UPDATE pilot_events SET digest=? ",("f"*64,))
        self.conn.commit()
        with self.assertRaisesRegex(Unavailable,"event_chain"):
            self.store.read(self.identity)

    def test_two_connections_same_close_exactly_once(self):
        barrier=threading.Barrier(2)
        results=[]
        errors=[]
        def worker():
            conn=sqlite3.connect(self.path,timeout=10)
            try:
                s=Store(conn)
                barrier.wait(timeout=10)
                results.append(s.submit(self.identity,**frame()))
            except Exception as e:
                errors.append(e)
            finally:
                conn.close()
        ts=[threading.Thread(target=worker) for _ in range(2)]
        for t in ts:t.start()
        for t in ts:t.join(20)
        self.assertFalse(errors)
        self.assertEqual(len(results),2)
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.count(),1)

    def test_independent_policy(self):
        other=replace(self.policy,signal_id="c"*64)
        self.store.register(other,registered_at=other.registered_at)
        self.store.submit(self.identity,**frame())
        self.assertEqual(self.store.read(other.identity).observations,0)


if __name__=="__main__":
    unittest.main()
