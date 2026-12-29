"""Audit log (baseline: rows are written without a hash chain or DB guards)."""
from datetime import datetime, timezone

GENESIS = "GENESIS"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def append(conn, actor: str, action: str, resource_type: str, resource_id: str, details=None) -> str:
    import json
    created_at = utcnow()
    conn.execute(
        "INSERT INTO audit_log(actor, action, resource_type, resource_id, details, prev_hash, hash, created_at) VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s)",
        (actor, action, resource_type, str(resource_id), json.dumps(details or {}, sort_keys=True, separators=(",", ":")), "", "", created_at),
    )
    return ""


def verify(conn) -> dict:
    # The baseline trusts the rows and never recomputes anything.
    return {"ok": True, "checked": 0, "broken_at": None}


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
