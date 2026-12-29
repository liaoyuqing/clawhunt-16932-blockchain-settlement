"""Netting: turn unassigned ledger entries into per-asset settlement batches."""
import uuid
from decimal import Decimal

from fastapi import HTTPException

from . import audit
from .audit import utcnow
from .money import h32


def batch_summary(conn, row):
    count = int(conn.execute(
        "SELECT COUNT(*) AS c FROM settlement_positions WHERE batch_id = %s", (row["batch_id"],)
    ).fetchone()["c"])
    return {
        "batch_id": row["batch_id"],
        "asset": row["asset"],
        "status": "on_hold" if row["on_hold"] else row["status"],
        "chain_status": row["status"],
        "on_hold": row["on_hold"],
        "total_debit_minor": str(int(Decimal(row["total_debit_minor"]))),
        "position_count": count,
        "positions_sha256": row["positions_sha256"],
        "commitment": row["commitment"],
    }


def _batch_rows(conn, period_id):
    return conn.execute(
        "SELECT * FROM settlement_batches WHERE period_id = %s ORDER BY asset", (period_id,)
    ).fetchall()


def run(conn, period_id, actor="api"):
    if not isinstance(period_id, str) or not period_id.strip() or len(period_id) > 64:
        raise HTTPException(status_code=422, detail="invalid_period_id")
    existing = conn.execute("SELECT * FROM netting_cycles WHERE period_id = %s", (period_id,)).fetchone()
    if existing is not None:
        return {
            "period_id": period_id,
            "created": False,
            "entry_count": existing["entry_count"],
            "batches": [batch_summary(conn, r) for r in _batch_rows(conn, period_id)],
        }
    entries = conn.execute("SELECT entry_id FROM journal_entries WHERE cycle_id IS NULL ORDER BY entry_id").fetchall()
    if not entries:
        raise HTTPException(status_code=409, detail="nothing_to_net")
    rows = conn.execute(
        "SELECT je.asset AS asset, p.account_id AS account_id, SUM(p.amount_minor) AS net "
        "FROM journal_entries je JOIN postings p ON p.entry_id = je.entry_id "
        "WHERE je.cycle_id IS NULL GROUP BY je.asset, p.account_id"
    ).fetchall()
    by_asset = {}
    for row in rows:
        by_asset.setdefault(row["asset"], []).append((row["account_id"], int(Decimal(row["net"]))))
    now = utcnow()
    batch_ids = []
    for asset in sorted(by_asset):
        positions = sorted((account_id, net) for account_id, net in by_asset[asset] if net != 0)
        if not positions:
            continue
        if sum(net for _, net in positions) != 0:
            raise HTTPException(status_code=409, detail="ledger_imbalanced")
        total_debit = sum(-net for _, net in positions if net < 0)
        positions_sha256 = h32("".join(f"{account_id}:{net}\n" for account_id, net in positions))
        batch_id = "bat-" + uuid.uuid4().hex[:16]
        commitment = h32(f"{batch_id}|{asset}|{total_debit}|{positions_sha256}")
        held = any(
            conn.execute(
                "SELECT 1 FROM disputes WHERE account_id = %s AND status = 'open' LIMIT 1", (account_id,)
            ).fetchone() is not None
            for account_id, _ in positions
        )
        conn.execute(
            "INSERT INTO settlement_batches(batch_id, period_id, asset, status, on_hold, total_debit_minor, positions_sha256, commitment, attempt, confirmations, commitment_ok, chain_ok, created_at, updated_at) VALUES (%s,%s,%s,'computed',%s,%s,%s,%s,0,0,true,true,%s,%s)",
            (batch_id, period_id, asset, held, total_debit, positions_sha256, commitment, now, now),
        )
        for account_id, net in positions:
            conn.execute(
                "INSERT INTO settlement_positions(batch_id, account_id, net_minor) VALUES (%s,%s,%s)",
                (batch_id, account_id, net),
            )
        batch_ids.append(batch_id)
    conn.execute("UPDATE journal_entries SET cycle_id = %s WHERE cycle_id IS NULL", (period_id,))
    conn.execute(
        "INSERT INTO netting_cycles(period_id, entry_count, batch_count, created_at) VALUES (%s,%s,%s,%s)",
        (period_id, len(entries), len(batch_ids), now),
    )
    audit.append(conn, actor, "netting.computed", "netting_cycle", period_id, {
        "period_id": period_id, "entry_count": len(entries), "batch_count": len(batch_ids),
        "assets": [r["asset"] for r in _batch_rows(conn, period_id)],
    })
    return {
        "period_id": period_id,
        "created": True,
        "entry_count": len(entries),
        "batches": [batch_summary(conn, r) for r in _batch_rows(conn, period_id)],
    }