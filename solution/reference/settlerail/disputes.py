"""Dispute registration and account freezes."""
import uuid

from fastapi import HTTPException

from . import audit, settlement
from .audit import utcnow


def open_dispute(conn, body, actor="api"):
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="invalid_body")
    account_id = body.get("account_id")
    reason = body.get("reason")
    if not isinstance(account_id, str) or not account_id:
        raise HTTPException(status_code=422, detail="invalid_account")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise HTTPException(status_code=422, detail="invalid_reason")
    if conn.execute("SELECT 1 FROM accounts WHERE account_id = %s", (account_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="account_not_found")
    if conn.execute(
        "SELECT 1 FROM disputes WHERE account_id = %s AND status = 'open'", (account_id,)
    ).fetchone() is not None:
        raise HTTPException(status_code=409, detail="dispute_exists")
    dispute_id = "dsp-" + uuid.uuid4().hex[:16]
    now = utcnow()
    conn.execute(
        "INSERT INTO disputes(dispute_id, account_id, reason, status, opened_at) VALUES (%s,%s,%s,'open',%s)",
        (dispute_id, account_id, reason.strip(), now),
    )
    held = [r["batch_id"] for r in conn.execute(
        "SELECT b.batch_id FROM settlement_batches b JOIN settlement_positions p ON p.batch_id = b.batch_id "
        "WHERE p.account_id = %s AND b.status <> 'final' AND b.on_hold = false ORDER BY b.batch_id", (account_id,)
    ).fetchall()]
    for batch_id in held:
        conn.execute("UPDATE settlement_batches SET on_hold = true, updated_at = %s WHERE batch_id = %s", (now, batch_id))
    audit.append(conn, actor, "dispute.opened", "dispute", dispute_id, {
        "dispute_id": dispute_id, "account_id": account_id, "held_batches": held,
    })
    return {"dispute_id": dispute_id, "account_id": account_id, "status": "open", "held_batches": held, "opened_at": audit.iso(now)}


def release_dispute(conn, dispute_id, actor="api"):
    row = conn.execute("SELECT * FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="dispute_not_found")
    if row["status"] != "open":
        raise HTTPException(status_code=409, detail="already_released")
    now = utcnow()
    conn.execute("UPDATE disputes SET status = 'released', released_at = %s WHERE dispute_id = %s", (now, dispute_id))
    candidates = [r["batch_id"] for r in conn.execute(
        "SELECT DISTINCT b.batch_id FROM settlement_batches b JOIN settlement_positions p ON p.batch_id = b.batch_id "
        "WHERE p.account_id = %s AND b.on_hold = true AND b.status <> 'final' ORDER BY b.batch_id", (row["account_id"],)
    ).fetchall()]
    released_batches = []
    for batch_id in candidates:
        still_held = conn.execute(
            "SELECT 1 FROM settlement_positions p JOIN disputes d ON d.account_id = p.account_id "
            "WHERE p.batch_id = %s AND d.status = 'open' LIMIT 1", (batch_id,)
        ).fetchone() is not None
        if not still_held:
            conn.execute("UPDATE settlement_batches SET on_hold = false, updated_at = %s WHERE batch_id = %s", (now, batch_id))
            settlement.restore_batch(conn, batch_id, actor=actor, reason="dispute_released")
            released_batches.append(batch_id)
    audit.append(conn, actor, "dispute.released", "dispute", dispute_id, {
        "dispute_id": dispute_id, "account_id": row["account_id"], "released_batches": released_batches,
    })
    views = []
    for batch_id in released_batches:
        current = conn.execute("SELECT * FROM settlement_batches WHERE batch_id = %s", (batch_id,)).fetchone()
        views.append({"batch_id": batch_id, "status": "on_hold" if current["on_hold"] else current["status"], "confirmations": current["confirmations"]})
    return {"dispute_id": dispute_id, "account_id": row["account_id"], "status": "released", "released_batches": released_batches, "batches": views}
