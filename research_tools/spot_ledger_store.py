"""Private SQLite persistence for the isolated research ledger.

No network, no collector, no trading. Caller owns the private database and
trusted clock. Do not publish database snapshots or derived account values.
Hashes detect accidental corruption, not a malicious database administrator or
a deliberately truncated chain without an external anchor.
"""
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal as D
import hashlib
import json
import sqlite3

from research_tools.spot_ledger_pilot import (
    Account, Ledger, Policy, STEP, start, advance,
)
from research_tools.spot_quote_pilot import utc, Unavailable

SCHEMA = """
CREATE TABLE IF NOT EXISTS pilot_registry (
    identity TEXT PRIMARY KEY, policy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pilot_events (
    identity TEXT NOT NULL REFERENCES pilot_registry(identity),
    seq INTEGER NOT NULL CHECK(seq>=0),
    close TEXT NOT NULL,
    payload TEXT NOT NULL,
    parent TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY(identity,seq), UNIQUE(identity,close)
);
CREATE TRIGGER IF NOT EXISTS pilot_registry_no_replace BEFORE INSERT ON pilot_registry
WHEN EXISTS(SELECT 1 FROM pilot_registry WHERE identity=NEW.identity)
BEGIN SELECT RAISE(ABORT,'immutable_registry'); END;
CREATE TRIGGER IF NOT EXISTS pilot_events_no_replace BEFORE INSERT ON pilot_events
WHEN EXISTS(SELECT 1 FROM pilot_events WHERE identity=NEW.identity
            AND (seq=NEW.seq OR close=NEW.close))
BEGIN SELECT RAISE(ABORT,'immutable_event'); END;
CREATE TRIGGER IF NOT EXISTS pilot_registry_no_update BEFORE UPDATE ON pilot_registry
BEGIN SELECT RAISE(ABORT,'immutable_registry'); END;
CREATE TRIGGER IF NOT EXISTS pilot_registry_no_delete BEFORE DELETE ON pilot_registry
BEGIN SELECT RAISE(ABORT,'immutable_registry'); END;
CREATE TRIGGER IF NOT EXISTS pilot_events_no_update BEFORE UPDATE ON pilot_events
BEGIN SELECT RAISE(ABORT,'immutable_event'); END;
CREATE TRIGGER IF NOT EXISTS pilot_events_no_delete BEFORE DELETE ON pilot_events
BEGIN SELECT RAISE(ABORT,'immutable_event'); END;
"""
ZERO_HASH = "0"*64
DECIMAL_FIELDS = {"start","cash","units","fees","peak","equity","worst_dd"}


def _default(value):
    if isinstance(value, D):
        return str(value)
    if isinstance(value, datetime):
        return utc(value).isoformat()
    raise TypeError("unsupported payload")


def _json(value):
    return json.dumps(value, default=_default, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(identity, seq, close, parent, payload):
    return hashlib.sha256(_json([identity,seq,close,parent,payload]).encode()).hexdigest()


def _policy(raw):
    data = json.loads(raw)
    for name in ("first_close","registered_at"):
        data[name] = utc(datetime.fromisoformat(data[name]))
    for name in ("allocation","shock","drawdown"):
        data[name] = D(data[name])
    p=Policy(**data)
    if _json(asdict(p)) != raw:
        raise Unavailable("invalid_policy_encoding")
    return p


def _state(ledger):
    data = asdict(ledger)
    del data["policy"]
    return _json(data)


def _load_state(policy, raw):
    data = json.loads(raw)
    accounts=[]
    for a in data["accounts"]:
        for name in DECIMAL_FIELDS:
            a[name]=D(a[name])
            if not a[name].is_finite() or a[name]<0:
                raise Unavailable("invalid_balance")
        if any(type(a[n]) is not int or a[n]<0 for n in ("orders","closures")):
            raise Unavailable("invalid_counter")
        if a["closures"] > a["orders"] or not 0 <= a["worst_dd"] <= 1:
            raise Unavailable("invalid_counter")
        if any(type(a[n]) is not bool for n in ("locked","comparable")):
            raise Unavailable("invalid_flag")
        accounts.append(Account(**a))
    data["accounts"]=tuple(accounts)
    if data["last_close"] is not None:
        data["last_close"]=utc(datetime.fromisoformat(data["last_close"]))
    l=Ledger(policy, **data)
    if l.paper_only is not True or l.real_orders is not False or type(l.halted) is not bool:
        raise Unavailable("invalid_paper_state")
    if type(l.observations) is not int or l.observations<0:
        raise Unavailable("invalid_counter")
    expected=start(policy)
    if [(a.start,a.stress,a.kind) for a in l.accounts] != [
            (a.start,a.stress,a.kind) for a in expected.accounts]:
        raise Unavailable("invalid_account_identity")
    if _state(l)!=raw:
        raise Unavailable("invalid_state_encoding")
    return l


class Store:
    """One explicit private connection, no auto-connect or filesystem writes.

    A caller may use two separate connections to the same private file.
    Full integrity replay is intentionally conservative, not scale-tested.
    """
    def __init__(self, conn):
        if not isinstance(conn, sqlite3.Connection) or conn.in_transaction:
            raise Unavailable("clean_private_connection_required")
        self.conn=conn
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)

    def register(self, policy, *, registered_at):
        # The supplied actual registration timestamp is a trusted caller input.
        if utc(registered_at)!=policy.registered_at:
            raise Unavailable("registration_time_mismatch")
        identity=policy.identity
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row=self.conn.execute("SELECT policy FROM pilot_registry WHERE identity=?",(identity,)).fetchone()
            encoded=_json(asdict(policy))
            if row is not None:
                if row[0]!=encoded:
                    raise Unavailable("identity_conflict")
                state,_,_=self._read(identity)
            else:
                self.conn.execute("INSERT INTO pilot_registry VALUES (?,?)",(identity,encoded))
                state=start(policy)
            self.conn.commit()
            return state
        except BaseException:
            self.conn.rollback()
            raise

    def _read(self, identity):
        row=self.conn.execute("SELECT policy FROM pilot_registry WHERE identity=?",(identity,)).fetchone()
        if row is None:
            raise Unavailable("unregistered_policy")
        policy=_policy(row[0])
        if policy.identity!=identity:
            raise Unavailable("registry_digest_mismatch")
        state=start(policy)
        previous=ZERO_HASH
        count=0
        for seq,close,payload,parent,digest in self.conn.execute(
                "SELECT seq,close,payload,parent,digest FROM pilot_events WHERE identity=? ORDER BY seq",(identity,)):
            if (seq!=count or parent!=previous
                    or digest!=_digest(identity,seq,close,parent,payload) or state.halted):
                raise Unavailable("event_chain_mismatch")
            closed=utc(datetime.fromisoformat(close))
            next_state=_load_state(policy,payload)
            if next_state.halted:
                if (next_state.last_close!=state.last_close or next_state.observations!=state.observations
                        or next_state.accounts!=state.accounts or not next_state.halt_reason
                        or (state.last_close is not None and closed<=state.last_close)):
                    raise Unavailable("invalid_terminal_event")
            else:
                expected=policy.first_close if state.last_close is None else state.last_close+STEP
                if (closed!=expected or next_state.last_close!=closed
                        or next_state.observations!=state.observations+1 or next_state.halt_reason is not None
                        or any(b.orders<a.orders or b.closures<a.closures or b.fees<a.fees
                               or b.peak<a.peak or b.worst_dd<a.worst_dd or (a.locked and not b.locked)
                               for a,b in zip(state.accounts,next_state.accounts))):
                    raise Unavailable("invalid_event_transition")
            state,previous,count=next_state,digest,count+1
        return state,count,previous

    def read(self, identity):
        if self.conn.in_transaction:
            raise Unavailable("clean_private_connection_required")
        self.conn.execute("BEGIN")
        try:
            result=self._read(identity)[0]
            self.conn.commit()
            return result
        except BaseException:
            self.conn.rollback()
            raise

    def submit(self, identity, **observation):
        """Read and append atomically; duplicate/old close makes no write.

        A halted state is persisted as an explicit terminal event without
        overwriting the last successful mark. No raw quote is stored.
        """
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            state,seq,parent=self._read(identity)
            result=advance(state,**observation)
            if result is not state:
                close=utc(observation["timing"].closed_at).isoformat()
                payload=_state(result)
                digest=_digest(identity,seq,close,parent,payload)
                self.conn.execute("INSERT INTO pilot_events VALUES (?,?,?,?,?,?)",
                                  (identity,seq,close,payload,parent,digest))
            self.conn.commit()
            return result
        except BaseException:
            self.conn.rollback()
            raise
