"""PostgreSQL schema, connection helper and database-level guards."""
import psycopg
from psycopg.rows import dict_row

from .config import dsn

TABLES = [
    "audit_log",
    "settlement_confirmations",
    "settlement_positions",
    "settlement_batches",
    "netting_cycles",
    "disputes",
    "postings",
    "journal_entries",
    "accounts",
    "assets",
    "chain_txs",
    "chain_blocks",
    "chain_meta",
]

DDL = [
    "CREATE TABLE assets (symbol TEXT PRIMARY KEY, name TEXT NOT NULL, scale INT NOT NULL CHECK (scale BETWEEN 0 AND 18), kind TEXT NOT NULL)",
    "CREATE TABLE accounts (account_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL)",
    "CREATE TABLE journal_entries (entry_id BIGSERIAL PRIMARY KEY, external_ref TEXT UNIQUE, asset TEXT NOT NULL REFERENCES assets(symbol), description TEXT NOT NULL, cycle_id TEXT, created_at TIMESTAMPTZ NOT NULL)",
    "CREATE TABLE postings (posting_id BIGSERIAL PRIMARY KEY, entry_id BIGINT NOT NULL REFERENCES journal_entries(entry_id) ON DELETE CASCADE, account_id TEXT NOT NULL REFERENCES accounts(account_id), amount_minor NUMERIC(38,0) NOT NULL, created_at TIMESTAMPTZ NOT NULL)",
    "CREATE INDEX postings_account_idx ON postings(account_id)",
    "CREATE INDEX postings_entry_idx ON postings(entry_id)",
    "CREATE INDEX journal_entries_cycle_idx ON journal_entries(cycle_id)",
    "CREATE TABLE netting_cycles (period_id TEXT PRIMARY KEY, entry_count INT NOT NULL, batch_count INT NOT NULL, created_at TIMESTAMPTZ NOT NULL)",
    "CREATE TABLE settlement_batches (batch_id TEXT PRIMARY KEY, period_id TEXT NOT NULL, asset TEXT NOT NULL, status TEXT NOT NULL, on_hold BOOLEAN NOT NULL DEFAULT false, total_debit_minor NUMERIC(38,0) NOT NULL, positions_sha256 TEXT NOT NULL, commitment TEXT NOT NULL, txid TEXT, nonce BIGINT, attempt INT NOT NULL DEFAULT 0, confirmations INT NOT NULL DEFAULT 0, block_height BIGINT, block_hash TEXT, commitment_ok BOOLEAN NOT NULL DEFAULT true, chain_ok BOOLEAN NOT NULL DEFAULT true, created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL, finalized_at TIMESTAMPTZ)",
    "CREATE TABLE settlement_positions (batch_id TEXT NOT NULL REFERENCES settlement_batches(batch_id) ON DELETE CASCADE, account_id TEXT NOT NULL REFERENCES accounts(account_id), net_minor NUMERIC(38,0) NOT NULL, PRIMARY KEY (batch_id, account_id))",
    "CREATE TABLE settlement_confirmations (batch_id TEXT PRIMARY KEY REFERENCES settlement_batches(batch_id) ON DELETE CASCADE, txid TEXT NOT NULL, block_height BIGINT NOT NULL, block_hash TEXT NOT NULL, confirmations INT NOT NULL, finalized_at TIMESTAMPTZ NOT NULL)",
    "CREATE TABLE disputes (dispute_id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id), reason TEXT NOT NULL, status TEXT NOT NULL, opened_at TIMESTAMPTZ NOT NULL, released_at TIMESTAMPTZ)",
    "CREATE INDEX disputes_account_idx ON disputes(account_id, status)",
    "CREATE TABLE chain_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE chain_blocks (height BIGINT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, parent_hash TEXT NOT NULL, timestamp BIGINT NOT NULL, salt TEXT NOT NULL, tx_root TEXT NOT NULL)",
    "CREATE TABLE chain_txs (txid TEXT PRIMARY KEY, operator TEXT NOT NULL, nonce BIGINT NOT NULL, batch_id TEXT NOT NULL, asset TEXT NOT NULL, commitment TEXT NOT NULL, payload JSONB NOT NULL, payload_hash TEXT NOT NULL, submitted_at BIGINT NOT NULL, status TEXT NOT NULL, block_height BIGINT, block_hash TEXT, included_at BIGINT, attempt INT NOT NULL)",
    "CREATE INDEX chain_txs_status_idx ON chain_txs(status)",
    "CREATE TABLE audit_log (id BIGSERIAL PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, resource_type TEXT NOT NULL, resource_id TEXT NOT NULL, details JSONB NOT NULL DEFAULT '{}'::jsonb, prev_hash TEXT NOT NULL, hash TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL)",
]

TRIGGER_DDL = [
    """CREATE OR REPLACE FUNCTION audit_forbid_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END;
$$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log",
    "CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_forbid_mutation()",
]


def connect():
    return psycopg.connect(dsn(), row_factory=dict_row)


def drop_schema(conn):
    for table in TABLES:
        conn.execute("DROP TABLE IF EXISTS " + table + " CASCADE")
    conn.execute("DROP FUNCTION IF EXISTS audit_forbid_mutation() CASCADE")


def init_schema(conn):
    for statement in DDL + TRIGGER_DDL:
        conn.execute(statement)
