"""Settlement (baseline): submits and finalizes on first inclusion, no nonce/finality/reorg logic."""
from decimal import Decimal

from fastapi import HTTPException

from . import audit, config
from .audit import utcnow
from .money import canonical_json, h32
import simchain.sim as sim


def operator_id() -> str:
    return config.operator()


def get_batch(conn, batch_id, lock=False):
    row = conn.execute("SELECT * FROM settlement_batches WHERE batch_id = %s", (batch_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="batch_not_found")
    return row


def positions_of(conn, batch_id):
    rows = conn.execute(
        "SELECT account_id, net_minor FROM settlement_positions WHERE batch_id = %s ORDER BY account_id", (batch_id,)
    ).fetchall()
    return [(r["account_id"], int(Decimal(r["net_minor"]))) for r in rows]


def batch_view(conn, row):
    positions = positions_of(conn, row["batch_id"])
    return {
        "batch_id": row["batch_id"], "period_id": row["period_id"], "asset": row["asset"],
        "status": "on_hold" if row["on_hold"] else row["status"], "chain_status": row["status"],
        "on_hold": row["on_hold"],
        "total_debit_minor": str(int(Decimal(row["total_debit_minor"]))),
        "positions_sha256": row["positions_sha256"], "commitment": row["commitment"],
        "positions": [{"account_id": a, "net_minor": str(n)} for a, n in positions],
        "txid": row["txid"], "nonce": row["nonce"], "attempt": row["attempt"],
        "confirmations": row["confirmations"], "block_height": row["block_height"],
        "block_hash": row["block_hash"], "commitment_ok": row["commitment_ok"],
        "chain_ok": row["chain_ok"],
        "finalized_at": audit.iso(row["finalized_at"]) if row["finalized_at"] else None,
    }


def submit(conn, batch_id, actor="api"):
    batch = get_batch(conn, batch_id, lock=True)
    if batch["status"] in ("submitted", "tentative", "final") and batch["txid"]:
        return {"batch": batch_view(conn, batch), "created": False}
    nonce = 1
    attempt = int(batch["attempt"]) + 1
    payload = {
        "batch_id": batch_id, "asset": batch["asset"], "period_id": batch["period_id"],
        "commitment": batch["commitment"], "operator": operator_id(),
        "nonce": nonce, "attempt": attempt,
    }
    payload_hash = h32(canonical_json(payload))
    txid = h32(f"{operator_id()}|{nonce}|{batch_id}|{batch['commitment']}|{attempt}|{payload_hash}")
    now = utcnow()
    conn.execute(
        "INSERT INTO chain_txs(txid, operator, nonce, batch_id, asset, commitment, payload, payload_hash, submitted_at, status, attempt) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,'pending',%s) ON CONFLICT (txid) DO NOTHING",
        (txid, operator_id(), nonce, batch_id, batch["asset"], batch["commitment"], canonical_json(payload), payload_hash, int(now.timestamp()), attempt),
    )
    conn.execute(
        "UPDATE settlement_batches SET status = 'submitted', txid = %s, nonce = %s, attempt = %s, confirmations = 0, updated_at = %s WHERE batch_id = %s",
        (txid, nonce, attempt, now, batch_id),
    )
    audit.append(conn, actor, "settlement.submitted", "settlement_batch", batch_id, {"txid": txid, "nonce": nonce, "asset": batch["asset"]})
    return {"batch": batch_view(conn, get_batch(conn, batch_id)), "created": True}


def observe(conn, actor="api"):
    head = sim.tip(conn)
    rows = conn.execute("SELECT * FROM settlement_batches WHERE txid IS NOT NULL ORDER BY batch_id").fetchall()
    summary = []
    for batch in rows:
        tx = conn.execute("SELECT * FROM chain_txs WHERE txid = %s", (batch["txid"],)).fetchone()
        if tx is not None and tx["status"] == "included":
            confirmations = int(head["height"]) - int(tx["block_height"]) + 1
            conn.execute(
                "UPDATE settlement_batches SET status = 'final', confirmations = %s, block_height = %s, block_hash = %s, finalized_at = COALESCE(finalized_at, %s), updated_at = %s WHERE batch_id = %s",
                (confirmations, int(tx["block_height"]), tx["block_hash"], utcnow(), utcnow(), batch["batch_id"]),
            )
            summary.append({"batch_id": batch["batch_id"], "status": "final", "confirmations": confirmations, "txid": batch["txid"], "chain_ok": True, "commitment_ok": True})
        else:
            summary.append({"batch_id": batch["batch_id"], "status": batch["status"], "confirmations": 0, "txid": batch["txid"], "chain_ok": True, "commitment_ok": True})
    return {"chain_ok": True, "broken_at": None, "tip_height": head["height"], "tip_hash": head["hash"], "batches": summary}


def reconcile(conn, actor="api"):
    return {
        "ok": True, "chain_ok": True, "broken_at": None, "tip_height": sim.tip(conn)["height"],
        "discrepancies": [], "repaired": [],
    }


def restore_batch(conn, batch_id, actor="api", reason="dispute_released"):
    return get_batch(conn, batch_id)
