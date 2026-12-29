"""Append-only, hash-chained audit log (database trigger rejects UPDATE/DELETE)."""
import hashlib
import json
from datetime import datetime, timezone

GENESIS = "GENESIS"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def canonical(details) -> str:
    return json.dumps(details or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(prev_hash: str, actor: str, action: str, resource_type: str, resource_id: str, details, created_at) -> str:
    material = "|".join([prev_hash, actor, action, resource_type, str(resource_id), canonical(details), iso(created_at)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def append(conn, actor: str, action: str, resource_type: str, resource_id: str, details=None) -> str:
    details = details or {}
    created_at = utcnow()
    last = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["hash"] if last else GENESIS
    digest = entry_hash(prev_hash, actor, action, resource_type, str(resource_id), details, created_at)
    conn.execute(
        "INSERT INTO audit_log(actor, action, resource_type, resource_id, details, prev_hash, hash, created_at) VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s)",
        (actor, action, resource_type, str(resource_id), canonical(details), prev_hash, digest, created_at),
    )
    return digest


def verify(conn) -> dict:
    rows = conn.execute(
        "SELECT id, actor, action, resource_type, resource_id, details, prev_hash, hash, created_at FROM audit_log ORDER BY id"
    ).fetchall()
    prev_hash = GENESIS
    checked = 0
    for row in rows:
        digest = entry_hash(row["prev_hash"], row["actor"], row["action"], row["resource_type"], str(row["resource_id"]), row["details"], row["created_at"])
        if row["prev_hash"] != prev_hash or digest != row["hash"]:
            return {"ok": False, "checked": checked, "broken_at": row["id"]}
        prev_hash = row["hash"]
        checked += 1
    return {"ok": True, "checked": checked, "broken_at": None}


def rows(conn, limit: int = 200, offset: int = 0) -> dict:
    total = int(conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"])
    data = conn.execute(
        "SELECT id, actor, action, resource_type, resource_id, details, prev_hash, hash, created_at FROM audit_log ORDER BY id LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()
    return {
        "total": total,
        "rows": [
            {
                "id": r["id"], "actor": r["actor"], "action": r["action"],
                "resource_type": r["resource_type"], "resource_id": r["resource_id"],
                "details": r["details"], "prev_hash": r["prev_hash"], "hash": r["hash"],
                "created_at": iso(r["created_at"]),
            }
            for r in data
        ],
    }
