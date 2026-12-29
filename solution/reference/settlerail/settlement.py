"""Settlement orchestration: nonce-managed chain submission, 12-confirmation
finality, reorg handling, dispute holds and reconciliation against the chain."""
import json
from decimal import Decimal

from fastapi import HTTPException

from . import audit, config
from .audit import utcnow
from .money import canonical_json, h32
import simchain.sim as sim

CONFIRMATIONS = 12


def operator_id() -> str:
    return config.operator()


def get_batch(conn, batch_id, lock=False):
    sql = "SELECT * FROM settlement_batches WHERE batch_id = %s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(sql, (batch_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="batch_not_found")
    return row


def positions_of(conn, batch_id):
    rows = conn.execute(
        "SELECT account_id, net_minor FROM settlement_positions WHERE batch_id = %s ORDER BY account_id", (batch_id,)
    ).fetchall()
    return [(r["account_id"], int(Decimal(r["net_minor"]))) for r in rows]


def positions_digest(positions):
    return h32("".join(f"{account_id}:{net}\n" for account_id, net in positions))


def batch_view(conn, row):
    positions = positions_of(conn, row["batch_id"])
    return {
        "batch_id": row["batch_id"],
        "period_id": row["period_id"],
        "asset": row["asset"],
        "status": "on_hold" if row["on_hold"] else row["status"],
        "chain_status": row["status"],
        "on_hold": row["on_hold"],
        "total_debit_minor": str(int(Decimal(row["total_debit_minor"]))),
        "positions_sha256": row["positions_sha256"],
        "commitment": row["commitment"],
        "positions": [{"account_id": a, "net_minor": str(n)} for a, n in positions],
        "txid": row["txid"],
        "nonce": row["nonce"],
        "attempt": row["attempt"],
        "confirmations": row["confirmations"],
        "block_height": row["block_height"],
        "block_hash": row["block_hash"],
        "commitment_ok": row["commitment_ok"],
        "chain_ok": row["chain_ok"],
        "finalized_at": audit.iso(row["finalized_at"]) if row["finalized_at"] else None,
    }


def tx_payload_ok(tx, batch) -> bool:
    if not tx:
        return False
    try:
        payload = tx["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return False
        if h32(canonical_json(payload)) != tx["payload_hash"]:
            return False
        return (
            payload.get("batch_id") == batch["batch_id"]
            and payload.get("asset") == batch["asset"]
            and payload.get("period_id") == batch["period_id"]
            and payload.get("commitment") == batch["commitment"]
            and payload.get("operator") == tx["operator"]
            and int(payload.get("nonce")) == int(tx["nonce"])
            and int(payload.get("attempt")) == int(tx["attempt"])
            and tx["commitment"] == batch["commitment"]
            and tx["batch_id"] == batch["batch_id"]
        )
    except Exception:
        return False


def derive(conn, batch, head):
    """Derive the settlement status implied by the canonical chain."""
    tx = None
    payload_ok = True
    if batch["txid"]:
        tx = conn.execute("SELECT * FROM chain_txs WHERE txid = %s", (batch["txid"],)).fetchone()
        payload_ok = tx_payload_ok(tx, batch)
    confirmations, block_height, block_hash = 0, None, None
    derived = "computed" if not batch["txid"] else "reverted"
    if batch["txid"]:
        if tx is None or tx["status"] == "orphaned":
            derived = "reverted"
        elif tx["status"] == "pending":
            derived = "submitted"
        elif tx["status"] == "included":
            block_height = int(tx["block_height"])
            block_hash = tx["block_hash"]
            confirmations = int(head["height"]) - block_height + 1
            if payload_ok and confirmations >= CONFIRMATIONS and not batch["on_hold"]:
                derived = "final"
            else:
                derived = "tentative"
        else:
            derived = "reverted"
        if batch["on_hold"] and derived == "final":
            derived = "tentative"
    return {
        "derived": derived,
        "confirmations": confirmations,
        "block_height": block_height,
        "block_hash": block_hash,
        "payload_ok": payload_ok,
        "tx": tx,
    }


def apply_state(conn, batch, state, actor, reason):
    """Persist the derived state, keeping confirmation rows and audit in sync."""
    prev = batch["status"]
    new = state["derived"]
    now = utcnow()
    if prev != new:
        if new == "final":
            conn.execute(
                "INSERT INTO settlement_confirmations(batch_id, txid, block_height, block_hash, confirmations, finalized_at) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (batch_id) DO UPDATE SET txid = EXCLUDED.txid, block_height = EXCLUDED.block_height, block_hash = EXCLUDED.block_hash, confirmations = EXCLUDED.confirmations",
                (batch["batch_id"], batch["txid"], state["block_height"], state["block_hash"], state["confirmations"], now),
            )
            audit.append(conn, actor, "settlement.final", "settlement_batch", batch["batch_id"], {
                "txid": batch["txid"], "block_height": state["block_height"],
                "confirmations": state["confirmations"], "asset": batch["asset"],
            })
        else:
            if prev == "final":
                conn.execute("DELETE FROM settlement_confirmations WHERE batch_id = %s", (batch["batch_id"],))
            if prev in ("tentative", "final") and new in ("submitted", "reverted", "tentative"):
                audit.append(conn, actor, "settlement.reverted", "settlement_batch", batch["batch_id"], {
                    "txid": batch["txid"], "previous_status": prev, "new_status": new, "reason": reason,
                })
            if new == "tentative":
                audit.append(conn, actor, "settlement.tentative", "settlement_batch", batch["batch_id"], {
                    "txid": batch["txid"], "block_height": state["block_height"], "confirmations": state["confirmations"],
                })
        audit_details = {
            "previous_status": prev, "new_status": new, "reason": reason,
        }
    conn.execute(
        "UPDATE settlement_batches SET status = %s, confirmations = %s, block_height = %s, block_hash = %s, "
        "commitment_ok = %s, chain_ok = true, updated_at = %s, "
        "finalized_at = CASE WHEN %s = 'final' THEN COALESCE(finalized_at, %s) ELSE NULL END WHERE batch_id = %s",
        (new, state["confirmations"], state["block_height"], state["block_hash"], state["payload_ok"], now, new, now, batch["batch_id"]),
    )
    return prev != new


def submit(conn, batch_id, actor="api"):
    batch = get_batch(conn, batch_id, lock=True)
    if batch["on_hold"]:
        raise HTTPException(status_code=409, detail="batch_on_hold")
    if batch["status"] in ("submitted", "tentative", "final") and batch["txid"]:
        return {"batch": batch_view(conn, batch), "created": False}
    if batch["status"] not in ("computed", "reverted"):
        raise HTTPException(status_code=409, detail="invalid_state")
    positions = positions_of(conn, batch_id)
    if not positions or sum(net for _, net in positions) != 0:
        raise HTTPException(status_code=409, detail="positions_invalid")
    if positions_digest(positions) != batch["positions_sha256"]:
        raise HTTPException(status_code=409, detail="positions_invalid")
    if sim.canonical_nonce(conn, operator_id()) != sim.canonical_nonce(conn):
        raise HTTPException(status_code=409, detail="operator_mismatch")
    if sim.has_nonce_gap(conn, operator_id()):
        raise HTTPException(status_code=409, detail="nonce_gap")
    nonce = sim.next_nonce(conn, operator_id())
    attempt = int(batch["attempt"]) + 1
    payload = {
        "batch_id": batch_id, "asset": batch["asset"], "period_id": batch["period_id"],
        "commitment": batch["commitment"], "operator": operator_id(),
        "nonce": nonce, "attempt": attempt,
    }
    payload_hash = h32(canonical_json(payload))
    txid = h32(f"{operator_id()}|{nonce}|{batch_id}|{batch['commitment']}|{attempt}|{payload_hash}")
    head = sim.tip(conn)
    now = utcnow()
    conn.execute(
        "INSERT INTO chain_txs(txid, operator, nonce, batch_id, asset, commitment, payload, payload_hash, submitted_at, status, attempt) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,'pending',%s)",
        (txid, operator_id(), nonce, batch_id, batch["asset"], batch["commitment"], canonical_json(payload), payload_hash, int(now.timestamp()), attempt),
    )
    conn.execute(
        "UPDATE settlement_batches SET status = 'submitted', txid = %s, nonce = %s, attempt = %s, confirmations = 0, block_height = NULL, block_hash = NULL, commitment_ok = true, chain_ok = true, finalized_at = NULL, updated_at = %s WHERE batch_id = %s",
        (txid, nonce, attempt, now, batch_id),
    )
    audit.append(conn, actor, "settlement.submitted", "settlement_batch", batch_id, {
        "txid": txid, "nonce": nonce, "asset": batch["asset"], "commitment": batch["commitment"],
        "attempt": attempt, "anchor_parent_hash": head["hash"],
    })
    return {"batch": batch_view(conn, get_batch(conn, batch_id)), "created": True}


def observe(conn, actor="api"):
    chain_ok, broken_at = sim.verify_chain(conn)
    head = sim.tip(conn)
    rows = conn.execute(
        "SELECT * FROM settlement_batches WHERE txid IS NOT NULL AND status IN ('submitted','tentative','final') ORDER BY batch_id FOR UPDATE"
    ).fetchall()
    summary = []
    now = utcnow()
    for batch in rows:
        if not chain_ok:
            conn.execute("UPDATE settlement_batches SET chain_ok = false, updated_at = %s WHERE batch_id = %s", (now, batch["batch_id"]))
            summary.append({"batch_id": batch["batch_id"], "status": "on_hold" if batch["on_hold"] else batch["status"], "confirmations": 0, "txid": batch["txid"], "chain_ok": False, "commitment_ok": batch["commitment_ok"]})
            continue
        state = derive(conn, batch, head)
        apply_state(conn, batch, state, actor, "observe")
        summary.append({"batch_id": batch["batch_id"], "status": "on_hold" if batch["on_hold"] else state["derived"], "confirmations": state["confirmations"], "txid": batch["txid"], "chain_ok": True, "commitment_ok": state["payload_ok"]})
    return {"chain_ok": chain_ok, "broken_at": broken_at, "tip_height": head["height"], "tip_hash": head["hash"], "batches": summary}


def restore_batch(conn, batch_id, actor="api", reason="dispute_released"):
    batch = get_batch(conn, batch_id, lock=True)
    chain_ok, _ = sim.verify_chain(conn)
    if not chain_ok:
        return batch
    head = sim.tip(conn)
    apply_state(conn, batch, derive(conn, batch, head), actor, reason)
    return get_batch(conn, batch_id)


def reconcile(conn, actor="api"):
    chain_ok, broken_at = sim.verify_chain(conn)
    head = sim.tip(conn)
    discrepancies = []
    repaired = []
    if not chain_ok:
        discrepancies.append({"type": "chain_integrity", "batch_id": None, "detail": {"broken_at": broken_at}})
    rows = conn.execute("SELECT * FROM settlement_batches ORDER BY batch_id FOR UPDATE").fetchall()
    for batch in rows:
        batch_id = batch["batch_id"]
        positions = positions_of(conn, batch_id)
        net_sum = sum(net for _, net in positions)
        if not positions or net_sum != 0:
            discrepancies.append({"type": "positions_imbalanced", "batch_id": batch_id, "detail": {"sum": str(net_sum), "count": len(positions)}})
        elif positions_digest(positions) != batch["positions_sha256"]:
            discrepancies.append({"type": "positions_digest_mismatch", "batch_id": batch_id, "detail": {"expected": batch["positions_sha256"]}})
        state = derive(conn, batch, head)
        if batch["txid"] and not state["payload_ok"]:
            discrepancies.append({"type": "commitment_mismatch", "batch_id": batch_id, "detail": {"txid": batch["txid"]}})
        local = batch["status"]
        if local != state["derived"]:
            discrepancies.append({"type": "local_state_mismatch", "batch_id": batch_id, "detail": {"local": local, "chain": state["derived"]}})
            if chain_ok:
                apply_state(conn, batch, state, actor, "reconcile")
                repaired.append(batch_id)
        elif chain_ok and (
            int(batch["confirmations"]) != state["confirmations"]
            or batch["block_height"] != state["block_height"]
            or batch["block_hash"] != state["block_hash"]
            or bool(batch["commitment_ok"]) != bool(state["payload_ok"])
            or not batch["chain_ok"]
        ):
            conn.execute(
                "UPDATE settlement_batches SET confirmations = %s, block_height = %s, block_hash = %s, commitment_ok = %s, chain_ok = true, updated_at = %s WHERE batch_id = %s",
                (state["confirmations"], state["block_height"], state["block_hash"], state["payload_ok"], utcnow(), batch_id),
            )
    if chain_ok:
        conn.execute(
            "DELETE FROM settlement_confirmations sc WHERE NOT EXISTS (SELECT 1 FROM settlement_batches b WHERE b.batch_id = sc.batch_id AND b.status = 'final')"
        )
    if repaired:
        audit.append(conn, actor, "recon.repair", "settlement_batch", "reconcile", {
            "count": len(repaired), "batch_ids": repaired[:20],
        })
    return {
        "ok": not discrepancies, "chain_ok": chain_ok, "broken_at": broken_at,
        "tip_height": head["height"], "discrepancies": discrepancies, "repaired": repaired,
    }
