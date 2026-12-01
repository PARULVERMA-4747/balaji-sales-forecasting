"""Append-only, hash-chained audit log stored in the SQL table audit_log (Steps 19, 34).
Every event stores the hash of the previous event, so editing any old row breaks verify()."""
import hashlib
import json
import threading
from datetime import datetime, timezone

_lock = threading.Lock()


def _digest(rec: dict) -> str:
    return hashlib.sha256(json.dumps(rec, sort_keys=True, default=str).encode()).hexdigest()


def write(con, event: str, ref: str, actor: str, payload: dict) -> str:
    with _lock:
        row = con.execute("SELECT hash FROM audit_log ORDER BY event_id DESC LIMIT 1").fetchone()
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, "ref": ref, "actor": actor,
               "payload": json.dumps(payload, sort_keys=True, default=str), "prev_hash": row[0] if row else "GENESIS"}
        rec["hash"] = _digest(rec)
        con.execute("INSERT INTO audit_log (ts, event, ref, actor, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                    (rec["ts"], event, ref, actor, rec["payload"], rec["prev_hash"], rec["hash"]))
        con.commit()
        return rec["hash"]


def verify(con) -> dict:
    prev, n = "GENESIS", 0
    for row in con.execute("SELECT event_id, ts, event, ref, actor, payload, prev_hash, hash FROM audit_log ORDER BY event_id"):
        n += 1
        eid, ts, event, ref, actor, payload, prev_hash, h = row
        rec = {"ts": ts, "event": event, "ref": ref, "actor": actor, "payload": payload, "prev_hash": prev_hash}
        if prev_hash != prev or _digest(rec) != h:
            return {"valid": False, "broken_at_event": eid, "events": n}
        prev = h
    return {"valid": True, "events": n}
