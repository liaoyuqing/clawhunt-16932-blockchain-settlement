"""Deterministic settlement-chain simulator for the SettleRail task.

Verifier-owned module: the solver must not modify it. It maintains a linear
chain in PostgreSQL (tables chain_blocks / chain_txs / chain_meta). Block
hashes are deterministic; timestamps advance 60 seconds per block. Every
round the settlement operator submits at most one transaction per batch;
transactions carry a strictly sequential nonce (1, 2, 3 ...) and are mined
in nonce order into successive blocks.

Public helpers (all take a psycopg3 connection with dict_row):
    genesis_blocks()            seed rows for the initial 72-hour chain
    mine(conn, blocks=1)        append blocks, include pending txs in nonce order
    reorg(conn, fork_height, drop_txids=())  orphan blocks above fork_height
                                and mine an alternative branch of equal height
    verify_chain(conn)          (ok, broken_height_or_none)
    tip(conn)                   {"height", "hash"} of the canonical tip
    canonical_nonce(conn, op)   number of canonical txs of the operator
    pending_count(conn, op)     pending txs of the operator
    next_nonce(conn, op)        canonical + pending + 1 (rejects gaps)
"""

import hashlib

BASE_TS = 1767225600  # chain timestamp of the genesis block (seconds, UTC)
BLOCK_SECONDS = 60
SEED_BLOCKS = 4320    # 72 hours of one-minute blocks
GENESIS_PARENT = "GENESIS"
EMPTY_ROOT = "EMPTY"
OPERATOR = "operator-001"
TX_STATUSES = ("pending", "included", "orphaned")


def h32(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def block_hash(height: int, parent_hash: str, ts: int, salt: str, tx_root: str) -> str:
    return h32(f"{height}|{parent_hash}|{ts}|{salt}|{tx_root}")


def tx_root(txids) -> str:
    ids = sorted(txids)
    if not ids:
        return EMPTY_ROOT
    return h32("|".join(ids))


def genesis_blocks():
    """Return [(height, hash, parent_hash, timestamp, salt, tx_root)] for the seeded chain."""
    rows = []
    parent = GENESIS_PARENT
    for height in range(SEED_BLOCKS):
        ts = BASE_TS + height * BLOCK_SECONDS
        bh = block_hash(height, parent, ts, "main", EMPTY_ROOT)
        rows.append((height, bh, parent, ts, "main", EMPTY_ROOT))
        parent = bh
    return rows


def tip(conn):
    row = conn.execute(
        "SELECT height, hash FROM chain_blocks ORDER BY height DESC LIMIT 1"
    ).fetchone()
    return {"height": int(row["height"]), "hash": row["hash"]} if row else None


def canonical_nonce(conn, operator: str = OPERATOR) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM chain_txs WHERE operator = %s AND status = 'included'",
        (operator,),
    ).fetchone()
    return int(row["c"])


def pending_count(conn, operator: str = OPERATOR) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM chain_txs WHERE operator = %s AND status = 'pending'",
        (operator,),
    ).fetchone()
    return int(row["c"])


def pending_nonces(conn, operator: str = OPERATOR):
    rows = conn.execute(
        "SELECT nonce FROM chain_txs WHERE operator = %s AND status = 'pending' ORDER BY nonce",
        (operator,),
    ).fetchall()
    return [int(r["nonce"]) for r in rows]


def has_nonce_gap(conn, operator: str = OPERATOR) -> bool:
    base = canonical_nonce(conn, operator)
    return pending_nonces(conn, operator) != [base + i + 1 for i in range(pending_count(conn, operator))]


def next_nonce(conn, operator: str = OPERATOR) -> int:
    return canonical_nonce(conn, operator) + pending_count(conn, operator) + 1


def verify_chain(conn):
    """Return (ok, broken_height). Verifies parent links and recomputed hashes."""
    rows = conn.execute(
        "SELECT height, hash, parent_hash, timestamp, salt, tx_root FROM chain_blocks ORDER BY height"
    ).fetchall()
    if not rows:
        return False, 0
    prev = GENESIS_PARENT
    for index, row in enumerate(rows):
        height = int(row["height"])
        if height != index:
            return False, index
        if row["parent_hash"] != prev:
            return False, height
        expected = block_hash(height, row["parent_hash"], int(row["timestamp"]), row["salt"], row["tx_root"])
        if expected != row["hash"]:
            return False, height
        prev = row["hash"]
    return True, None


def _mine_block(conn, salt: str, ts: int):
    head = tip(conn)
    height = head["height"] + 1
    nonce = canonical_nonce(conn)
    pending = conn.execute(
        "SELECT txid, nonce FROM chain_txs WHERE operator = %s AND status = 'pending' ORDER BY nonce, txid",
        (OPERATOR,),
    ).fetchall()
    picked = []
    for row in pending:
        if int(row["nonce"]) != nonce + 1:
            break
        picked.append(row["txid"])
        nonce += 1
    root = tx_root(picked)
    parent = head["hash"]
    bh = block_hash(height, parent, ts, salt, root)
    conn.execute(
        "INSERT INTO chain_blocks(height, hash, parent_hash, timestamp, salt, tx_root) VALUES (%s,%s,%s,%s,%s,%s)",
        (height, bh, parent, ts, salt, root),
    )
    for txid in picked:
        conn.execute(
            "UPDATE chain_txs SET status = 'included', block_height = %s, block_hash = %s, included_at = %s WHERE txid = %s",
            (height, bh, ts, txid),
        )
    return {"height": height, "hash": bh, "txids": picked, "timestamp": ts}


def mine(conn, blocks: int = 1):
    """Append ``blocks`` main-branch blocks, mining pending txs in nonce order."""
    if blocks < 1:
        raise ValueError("blocks must be >= 1")
    head = tip(conn)
    ts0 = int(head["timestamp"]) if "timestamp" in head else int(
        conn.execute("SELECT timestamp FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()["timestamp"]
    )
    made = []
    for i in range(blocks):
        made.append(_mine_block(conn, "main", ts0 + BLOCK_SECONDS * (i + 1)))
    return made


def reorg(conn, fork_height: int, drop_txids=()):
    """Orphan blocks above fork_height and mine an alternative branch of equal height.

    Included txs of orphaned blocks return to pending unless listed in drop_txids,
    in which case they become status orphaned. Alternative-branch blocks reuse the
    timestamps but carry a different salt, so hashes differ.
    """
    drop = set(drop_txids or ())
    head = tip(conn)
    tip_height = head["height"]
    if fork_height < 0 or fork_height >= tip_height:
        raise ValueError("fork_height must be in [0, tip_height - 1]")
    orphaned = conn.execute(
        "SELECT txid FROM chain_txs WHERE status = 'included' AND block_height > %s",
        (fork_height,),
    ).fetchall()
    orphan_ids = [r["txid"] for r in orphaned]
    for txid in orphan_ids:
        if txid in drop:
            conn.execute(
                "UPDATE chain_txs SET status = 'orphaned', block_height = NULL, block_hash = NULL, included_at = NULL WHERE txid = %s",
                (txid,),
            )
        else:
            conn.execute(
                "UPDATE chain_txs SET status = 'pending', block_height = NULL, block_hash = NULL, included_at = NULL WHERE txid = %s",
                (txid,),
            )
    conn.execute("DELETE FROM chain_blocks WHERE height > %s", (fork_height,))
    ts0 = int(conn.execute("SELECT timestamp FROM chain_blocks WHERE height = %s", (fork_height,)).fetchone()["timestamp"])
    made = []
    for i in range(tip_height - fork_height):
        made.append(_mine_block(conn, "alt", ts0 + BLOCK_SECONDS * (i + 1)))
    return {
        "fork_height": fork_height,
        "new_tip": tip_height,
        "orphaned_txids": sorted(orphan_ids),
        "dropped_txids": sorted(t for t in orphan_ids if t in drop),
        "blocks": made,
    }
