"""Disputes (baseline): records a dispute but does not freeze accounts or hold batches."""
import uuid

from fastapi import HTTPException

from . import audit
from .audit import utcnow


def open_dispute(conn, body, actor="api"):
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="invalid_body")
    account_id = body.get("account_id")
    reason = body.get("reason")
    if not isinstance(account_id, str) or not account_id:
        raise HTTPException(status_code=422, detail="invalid_account")
    if not isinstance(reason, str) or not reason.strip():
        raise HTTPException(status_code=422, detail="invalid_reason")
    if conn.execute("SELECT 1 FROM accounts WHERE account_id = %s", (account_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="account_not_found")
    dispute_id = "dsp-" + uuid.uuid4().hex[:16]
    now = utcnow()
    conn.execute(
        "INSERT INTO disputes(dispute_id, account_id, reason, status, opened_at) VALUES (%s,%s,%s,'open',%s)",
        (dispute_id, account_id, reason.strip(), now),
    )
    audit.append(conn, actor, "dispute.opened", "dispute", dispute_id, {"dispute_id": dispute_id, "account_id": account_id})
    return {"dispute_id": dispute_id, "account_id": account_id, "status": "open", "held_batches": [], "opened_at": audit.iso(now)}


def release_dispute(conn, dispute_id, actor="api"):
    row = conn.execute("SELECT * FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="dispute_not_found")
    now = utcnow()
    conn.execute("UPDATE disputes SET status = 'released', released_at = %s WHERE dispute_id = %s", (now, dispute_id))
    audit.append(conn, actor, "dispute.released", "dispute", dispute_id, {"dispute_id": dispute_id, "account_id": row["account_id"]})
    return {"dispute_id": dispute_id, "account_id": row["account_id"], "status": "released", "released_batches": [], "batches": []}
