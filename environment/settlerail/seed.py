"""Deterministic synthetic dataset: 8 assets, 300 accounts, 12000 journals, 72h chain."""
import random
from datetime import datetime, timedelta, timezone

from . import audit
from .db import connect, drop_schema, init_schema
from .money import parse_amount
import simchain.sim as sim

SEED = 20261221
ASSETS = [
    ("BTC", "Bitcoin", 8, "crypto"),
    ("ETH", "Ether", 18, "crypto"),
    ("EUR", "Euro", 2, "fiat"),
    ("GBP", "Pound Sterling", 2, "fiat"),
    ("JPY", "Japanese Yen", 0, "fiat"),
    ("USD", "US Dollar", 2, "fiat"),
    ("USDC", "USD Coin", 6, "stablecoin"),
    ("USDT", "Tether USD", 6, "stablecoin"),
]
ACCOUNTS = 300
JOURNALS = 12000
SETTLED_SEED_ENTRIES = 10
BASE_TIME = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)


def account_id(index: int) -> str:
    return f"ACC-{index:04d}"


def reset_and_seed() -> dict:
    rng = random.Random(SEED)
    summary = {}
    with connect() as conn:
        drop_schema(conn)
        init_schema(conn)
        with conn.cursor() as cur:
            cur.executemany(
            "INSERT INTO accounts(account_id, display_name, created_at) VALUES (%s,%s,%s)",
            [
                (account_id(i), f"Synthetic Party {i:03d}", BASE_TIME - timedelta(days=30))
                for i in range(1, ACCOUNTS + 1)
            ],
        )
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO assets(symbol, name, scale, kind) VALUES (%s,%s,%s,%s)", ASSETS)
        # Deterministically shuffle the asset order so every asset is exercised.
        order = list(ASSETS)
        rng.shuffle(order)
        entries = []
        postings = []
        for i in range(1, JOURNALS + 1):
            symbol, _, scale, _ = order[(i - 1) % len(order)]
            three_way = (i % 5 == 0)
            units = rng.randint(2, 5000) if three_way else rng.randint(1, 5000)
            amount = units * (10 ** scale)
            participants = rng.sample(range(1, ACCOUNTS + 1), 3 if three_way else 2)
            created_at = BASE_TIME - timedelta(seconds=(JOURNALS - i) * 200)
            external_ref = f"SEED-{i:05d}"
            cycle_id = "SEED-CYCLE" if i <= SETTLED_SEED_ENTRIES else None
            entries.append((i, external_ref, symbol, f"Synthetic transfer {i:05d}", cycle_id, created_at))
            payer = participants[0]
            postings.append((i, account_id(payer), -amount, created_at))
            if three_way:
                first = amount // 2
                second = amount - first
                postings.append((i, account_id(participants[1]), first, created_at))
                postings.append((i, account_id(participants[2]), second, created_at))
            else:
                postings.append((i, account_id(participants[1]), amount, created_at))
        with conn.cursor() as cur:
            cur.executemany(
            "INSERT INTO journal_entries(entry_id, external_ref, asset, description, cycle_id, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
            entries,
        )
        with conn.cursor() as cur:
            cur.executemany(
            "INSERT INTO postings(entry_id, account_id, amount_minor, created_at) VALUES (%s,%s,%s,%s)",
            postings,
        )
        conn.execute("SELECT setval(pg_get_serial_sequence('journal_entries', 'entry_id'), (SELECT MAX(entry_id) FROM journal_entries))")
        blocks = sim.genesis_blocks()
        with conn.cursor() as cur:
            cur.executemany(
            "INSERT INTO chain_blocks(height, hash, parent_hash, timestamp, salt, tx_root) VALUES (%s,%s,%s,%s,%s,%s)",
            blocks,
        )
        with conn.cursor() as cur:
            cur.executemany(
            "INSERT INTO chain_meta(key, value) VALUES (%s,%s)",
            [("seed", str(SEED)), ("base_ts", str(sim.BASE_TS)), ("operator", sim.OPERATOR)],
        )
        summary = {
            "assets": len(ASSETS),
            "accounts": ACCOUNTS,
            "journal_entries": len(entries),
            "postings": len(postings),
            "settled_seed_entries": SETTLED_SEED_ENTRIES,
            "chain_blocks": len(blocks),
            "chain_height": len(blocks) - 1,
        }
        audit.append(conn, "system", "dataset.seeded", "dataset", "settlerail", summary)
        conn.commit()
    return summary


if __name__ == "__main__":
    print(reset_and_seed())