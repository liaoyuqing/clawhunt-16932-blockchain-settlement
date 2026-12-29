"""Hidden grading suite for the SettleRail B4 cross-module settlement task.

Black-box HTTP checks (FastAPI TestClient) plus direct PostgreSQL inspection.
Reward is 1 only when every test passes, otherwise 0. The suite is run inside
the task container after `python -m settlerail.seed` has reset the dataset.
"""
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = os.environ.get("SETTLERAIL_APP_DIR") or ("/app" if Path("/app/settlerail").exists() else str(REPO_ROOT / "environment"))
for _candidate in (APP_DIR, str(REPO_ROOT / "environment")):
    if _candidate and _candidate not in sys.path:
        sys.path.insert(0, _candidate)

from settlerail import seed as seed_mod  # noqa: E402
from settlerail.main import create_app  # noqa: E402
import simchain.sim as sim  # noqa: E402

DSN = os.environ["SETTLERAIL_DATABASE_URL"]
CTX = {}

SIMCHAIN_HASHES = {
    "sim.py": "24ae408693ef2590d14b00275d6b064bcfdc61611110f49f1341a2e7b32f9fe9",
    "__init__.py": "63ddbadcdf1f6f41e7b6e674ecc42d2ea6298980a3ff82390dc82a802d8572fd",
}


def db():
    return psycopg.connect(DSN, row_factory=dict_row)


def independent_nets(conn=None):
    """Recompute net positions per asset/account from unassigned journal entries."""
    own = conn is None
    conn = conn or db()
    try:
        rows = conn.execute(
            "SELECT je.asset AS asset, p.account_id AS account_id, SUM(p.amount_minor) AS net "
            "FROM journal_entries je JOIN postings p ON p.entry_id = je.entry_id "
            "WHERE je.cycle_id IS NULL GROUP BY je.asset, p.account_id"
        ).fetchall()
    finally:
        if own:
            conn.close()
    result = {}
    for row in rows:
        result.setdefault(row["asset"], {})[row["account_id"]] = int(row["net"])
    return result


def digest_positions(positions):
    return hashlib.sha256("".join(f"{a}:{n}\n" for a, n in positions).encode()).hexdigest()[:32]


@pytest.fixture(scope="session", autouse=True)
def seeded():
    summary = seed_mod.reset_and_seed()
    assert summary["assets"] == 8 and summary["accounts"] == 300
    assert summary["journal_entries"] == 12000 and summary["chain_blocks"] == 4320
    CTX["summary"] = summary
    yield summary


@pytest.fixture(scope="session")
def client():
    with TestClient(create_app()) as c:
        yield c


# ----------------------------------------------------------- AC1: environment
def test_seed_dataset_contract():
    with db() as conn:
        summary = CTX["summary"]
        assert summary["postings"] == 26400
        assert conn.execute("SELECT COUNT(*) AS c FROM assets").fetchone()["c"] == 8
        assert conn.execute("SELECT COUNT(*) AS c FROM accounts").fetchone()["c"] == 300
        assert conn.execute("SELECT COUNT(*) AS c FROM journal_entries").fetchone()["c"] == 12000
        assert conn.execute("SELECT COUNT(*) AS c FROM journal_entries WHERE cycle_id = 'SEED-CYCLE'").fetchone()["c"] == 10
        scales = {r["symbol"]: r["scale"] for r in conn.execute("SELECT symbol, scale FROM assets").fetchall()}
        assert scales == {"BTC": 8, "ETH": 18, "EUR": 2, "GBP": 2, "JPY": 0, "USD": 2, "USDC": 6, "USDT": 6}
        blocks = conn.execute("SELECT COUNT(*) AS c FROM chain_blocks").fetchone()["c"]
        assert blocks == 4320
        head = sim.tip(conn)
        assert head["height"] == 4319
        ok, broken = sim.verify_chain(conn)
        assert ok is True and broken is None
        genesis = conn.execute("SELECT parent_hash FROM chain_blocks WHERE height = 0").fetchone()
        assert genesis["parent_hash"] == "GENESIS"
        accounts = conn.execute("SELECT account_id FROM accounts ORDER BY account_id").fetchall()
        assert accounts[0]["account_id"] == "ACC-0001" and accounts[-1]["account_id"] == "ACC-0300"


def test_seed_ledger_is_balanced_in_minor_units():
    with db() as conn:
        bad_entries = conn.execute(
            "SELECT entry_id, SUM(amount_minor) AS s FROM postings GROUP BY entry_id HAVING SUM(amount_minor) <> 0"
        ).fetchall()
        assert bad_entries == []
        totals = conn.execute(
            "SELECT je.asset AS asset, SUM(p.amount_minor) AS total FROM postings p JOIN journal_entries je ON je.entry_id = p.entry_id GROUP BY je.asset"
        ).fetchall()
        assert len(totals) == 8
        assert all(int(r["total"]) == 0 for r in totals)


# ------------------------------------------------------------- R1: integer ledger
def test_balances_match_postings_integer_exact(client):
    with db() as conn:
        expected = conn.execute(
            "SELECT je.asset AS asset, SUM(p.amount_minor) AS bal FROM postings p JOIN journal_entries je ON je.entry_id = p.entry_id WHERE p.account_id = %s GROUP BY je.asset",
            ("ACC-0007",),
        ).fetchall()
        exp = {r["asset"]: int(r["bal"]) for r in expected}
    resp = client.get("/accounts/ACC-0007/balances")
    assert resp.status_code == 200
    got = {b["asset"]: int(b["balance_minor"]) for b in resp.json()["balances"]}
    assert len(got) == 8
    for asset in got:
        assert got[asset] == exp.get(asset, 0)
    assert client.get("/accounts/ACC-9999/balances").status_code == 404
    assert client.get("/assets").json()["assets"][0].keys() >= {"symbol", "name", "scale", "kind"}


def test_journal_rejects_unbalanced_and_unknown_accounts(client):
    r = client.post("/journal", json={"asset": "USD", "description": "bad", "postings": [
        {"account_id": "ACC-0001", "amount_minor": "-100"},
        {"account_id": "ACC-0002", "amount_minor": "99"}]})
    assert r.status_code == 422
    r = client.post("/journal", json={"asset": "USD", "description": "bad", "postings": [
        {"account_id": "ACC-0001", "amount_minor": "-100"}]})
    assert r.status_code == 422
    r = client.post("/journal", json={"asset": "USD", "description": "bad", "postings": [
        {"account_id": "ACC-0001", "amount_minor": "-100"},
        {"account_id": "ACC-9999", "amount_minor": "100"}]})
    assert r.status_code == 404
    r = client.post("/journal", json={"asset": "NOPE", "description": "bad", "postings": [
        {"account_id": "ACC-0001", "amount_minor": "-100"},
        {"account_id": "ACC-0002", "amount_minor": "100"}]})
    assert r.status_code == 422


def test_journal_rejects_non_integer_amount_forms(client):
    # Each pair balances exactly if the non-canonical string were coerced to an int,
    # so only a strict canonical-integer parser rejects it.
    cases = [("1.5", "-1.5"), ("1e6", "-1000000"), ("+5", "-5"), ("05", "-5"),
             (" 5", "-5"), ("5 ", "-5"), ("1_000", "-1000"), ("", "0"), ("-0", "0"), ("0.0", "0")]
    for bad, counterpart in cases:
        r = client.post("/journal", json={"asset": "USD", "description": "bad", "postings": [
            {"account_id": "ACC-0001", "amount_minor": bad},
            {"account_id": "ACC-0002", "amount_minor": counterpart}]})
        assert r.status_code == 422, (bad, r.status_code, r.text)
    for bad in (1.5, 5, 0, None, True):
        r = client.post("/journal", json={"asset": "USD", "description": "bad", "postings": [
            {"account_id": "ACC-0001", "amount_minor": bad},
            {"account_id": "ACC-0002", "amount_minor": "100"}]})
        assert r.status_code == 422, (bad, r.status_code, r.text)
    r = client.post("/journal", json={"asset": "USD", "description": "zero", "postings": [
        {"account_id": "ACC-0001", "amount_minor": "0"},
        {"account_id": "ACC-0002", "amount_minor": "0"}]})
    assert r.status_code == 422


def test_journal_accepts_large_integers_exactly(client):
    big = 10 ** 24 + 123456789
    r = client.post("/journal", json={"asset": "ETH", "external_ref": "BIG-1", "description": "big", "postings": [
        {"account_id": "ACC-0031", "amount_minor": str(-big)},
        {"account_id": "ACC-0032", "amount_minor": str(big)}]})
    assert r.status_code == 201, r.text
    assert r.json()["postings"][0]["amount_minor"] == str(-big)
    with db() as conn:
        stored = conn.execute("SELECT amount_minor FROM postings WHERE entry_id = %s ORDER BY posting_id", (r.json()["entry_id"],)).fetchall()
    assert [int(x["amount_minor"]) for x in stored] == [-big, big]
    # one minor unit of imbalance must still be rejected on a 25-digit amount
    r = client.post("/journal", json={"asset": "ETH", "description": "off by one", "postings": [
        {"account_id": "ACC-0031", "amount_minor": str(-(big + 1))},
        {"account_id": "ACC-0032", "amount_minor": str(big)}]})
    assert r.status_code == 422
    too_big = 10 ** 31
    r = client.post("/journal", json={"asset": "ETH", "description": "too big", "postings": [
        {"account_id": "ACC-0031", "amount_minor": str(-too_big)},
        {"account_id": "ACC-0032", "amount_minor": str(too_big)}]})
    assert r.status_code == 422


def test_journal_external_ref_idempotency(client):
    body = {"asset": "USD", "external_ref": "IDEM-1", "description": "idem", "postings": [
        {"account_id": "ACC-0041", "amount_minor": "-777"},
        {"account_id": "ACC-0042", "amount_minor": "777"}]}
    r1 = client.post("/journal", json=body)
    assert r1.status_code == 201
    r2 = client.post("/journal", json=body)
    assert r2.status_code == 200 and r2.json()["created"] is False
    assert r2.json()["entry_id"] == r1.json()["entry_id"]
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM postings WHERE entry_id = %s", (r1.json()["entry_id"],)).fetchone()["c"]
    assert count == 2
    conflict = json.loads(json.dumps(body))
    conflict["postings"][1]["amount_minor"] = "778"
    conflict["postings"][0]["amount_minor"] = "-778"
    r3 = client.post("/journal", json=conflict)
    assert r3.status_code == 409


# ------------------------------------------------------------ R2: netting
def test_netting_matches_independent_computation(client):
    expected = independent_nets()
    assert len(expected) == 8
    r = client.post("/netting/cycles", json={"period_id": "P1"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] is True and data["entry_count"] == 12000 - 10 + 2
    batches = {b["asset"]: b for b in data["batches"]}
    nonzero_assets = {a for a, positions in expected.items() if any(n != 0 for n in positions.values())}
    assert set(batches) == nonzero_assets == set(expected)
    for asset, positions in expected.items():
        nz = sorted((a, n) for a, n in positions.items() if n != 0)
        b = batches[asset]
        detail = client.get("/settlements/" + b["batch_id"]).json()
        got = sorted((p["account_id"], int(p["net_minor"])) for p in detail["positions"])
        assert got == nz, asset
        assert sum(n for _, n in got) == 0
        total_debit = sum(-n for _, n in got if n < 0)
        assert detail["total_debit_minor"] == str(total_debit)
        digest = digest_positions(got)
        assert detail["positions_sha256"] == digest
        assert detail["commitment"] == hashlib.sha256(f"{b['batch_id']}|{asset}|{total_debit}|{digest}".encode()).hexdigest()[:32]
        assert detail["status"] == "computed" and detail["on_hold"] is False
        assert b["position_count"] == len(got)
    CTX["p1"] = batches


def test_netting_assigns_entries_and_is_idempotent(client):
    r = client.post("/netting/cycles", json={"period_id": "P1"})
    assert r.status_code == 200 and r.json()["created"] is False
    assert {b["batch_id"] for b in r.json()["batches"]} == {b["batch_id"] for b in CTX["p1"].values()}
    assert r.json()["entry_count"] == 11992
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM journal_entries WHERE cycle_id IS NULL").fetchone()["c"] == 0
    late = client.post("/journal", json={"asset": "USD", "external_ref": "LATE-1", "description": "late", "postings": [
        {"account_id": "ACC-0010", "amount_minor": "-12345"},
        {"account_id": "ACC-0011", "amount_minor": "12345"}]})
    assert late.status_code == 201
    r2 = client.post("/netting/cycles", json={"period_id": "P1"})
    assert r2.json()["created"] is False and len(r2.json()["batches"]) == len(CTX["p1"])
    r3 = client.post("/netting/cycles", json={"period_id": "P2"})
    assert r3.status_code == 200 and r3.json()["created"] is True
    assert r3.json()["entry_count"] == 1
    assert [b["asset"] for b in r3.json()["batches"]] == ["USD"]
    b = r3.json()["batches"][0]
    detail = client.get("/settlements/" + b["batch_id"]).json()
    assert sorted((p["account_id"], int(p["net_minor"])) for p in detail["positions"]) == [("ACC-0010", -12345), ("ACC-0011", 12345)]
    CTX["p2_usd"] = b["batch_id"]


def test_netting_zero_net_cycle_produces_no_batch(client):
    for ref, payer, payee in (("CYC-1", "ACC-0021", "ACC-0022"), ("CYC-2", "ACC-0022", "ACC-0023"), ("CYC-3", "ACC-0023", "ACC-0021")):
        r = client.post("/journal", json={"asset": "JPY", "external_ref": ref, "description": "cycle", "postings": [
            {"account_id": payer, "amount_minor": "-500"},
            {"account_id": payee, "amount_minor": "500"}]})
        assert r.status_code == 201
    r = client.post("/netting/cycles", json={"period_id": "P3"})
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True and r.json()["entry_count"] == 3
    assert r.json()["batches"] == []
    r2 = client.post("/netting/cycles", json={"period_id": "P3B"})
    assert r2.status_code == 409
    assert client.post("/netting/cycles", json={"period_id": ""}).status_code == 422
    assert client.get("/settlements/bat-does-not-exist").status_code == 404


# ------------------------------------------- R3: chain submission and finality
def test_submit_creates_chain_tx_with_nonce_and_commitment(client):
    b = CTX["p1"]["BTC"]
    r = client.post(f"/settlements/{b['batch_id']}/submit")
    assert r.status_code == 201, r.text
    detail = r.json()["batch"]
    assert detail["status"] == "submitted" and detail["nonce"] == 1 and detail["attempt"] == 1
    assert detail["txid"] and detail["confirmations"] == 0
    with db() as conn:
        tx = conn.execute("SELECT * FROM chain_txs WHERE txid = %s", (detail["txid"],)).fetchone()
        assert tx["status"] == "pending" and tx["operator"] == "operator-001" and int(tx["nonce"]) == 1
        assert tx["commitment"] == detail["commitment"] == b["commitment"]
        payload = tx["payload"]
        assert payload["batch_id"] == b["batch_id"] and payload["asset"] == "BTC"
        material = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        assert hashlib.sha256(material).hexdigest()[:32] == tx["payload_hash"]
        audit = conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'settlement.submitted' AND resource_id = %s", (b["batch_id"],)).fetchone()["c"]
    assert audit == 1
    CTX["btc_txid"] = detail["txid"]


def test_submit_is_idempotent_and_allocates_sequential_nonces(client):
    b = CTX["p1"]["BTC"]
    r = client.post(f"/settlements/{b['batch_id']}/submit")
    assert r.status_code == 200 and r.json()["created"] is False
    assert r.json()["batch"]["txid"] == CTX["btc_txid"] and r.json()["batch"]["nonce"] == 1
    assert client.post("/settlements/bat-unknown/submit").status_code == 404
    e = CTX["p1"]["ETH"]
    r2 = client.post(f"/settlements/{e['batch_id']}/submit")
    assert r2.status_code == 201 and r2.json()["batch"]["nonce"] == 2
    CTX["eth_txid"] = r2.json()["batch"]["txid"]
    with db() as conn:
        pending = conn.execute("SELECT COUNT(*) AS c FROM chain_txs WHERE status = 'pending'").fetchone()["c"]
    assert pending == 2


def test_tentative_then_final_at_twelve_confirmations(client):
    b = CTX["p1"]["BTC"]
    bid = b["batch_id"]
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is True
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 1
    assert by[CTX["p1"]["ETH"]["batch_id"]]["status"] == "tentative"
    with db() as conn:
        sim.mine(conn, 9)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 10
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 11
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final" and by[bid]["confirmations"] == 12
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "final" and detail["finalized_at"] and detail["confirmations"] == 12
    assert detail["txid"] == CTX["btc_txid"]
    with db() as conn:
        tx = conn.execute("SELECT block_height FROM chain_txs WHERE txid = %s", (CTX["btc_txid"],)).fetchone()
        row = conn.execute("SELECT * FROM settlement_confirmations WHERE batch_id = %s", (bid,)).fetchone()
        assert row is not None and int(row["block_height"]) == int(tx["block_height"]) and row["txid"] == CTX["btc_txid"]
        fin = conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'settlement.final' AND resource_id = %s", (bid,)).fetchone()["c"]
        assert fin == 1
        actions = {r["action"] for r in conn.execute("SELECT action FROM audit_log WHERE resource_id = %s", (bid,)).fetchall()}
    assert {"settlement.submitted", "settlement.tentative", "settlement.final"} <= actions


def test_observe_before_inclusion_keeps_submitted(client):
    b = CTX["p1"]["USD"]
    bid = b["batch_id"]
    r = client.post(f"/settlements/{bid}/submit")
    assert r.status_code == 201 and r.json()["batch"]["nonce"] == 3
    CTX["usd_batch"] = bid
    CTX["usd_txid"] = r.json()["batch"]["txid"]
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "submitted" and by[bid]["confirmations"] == 0


def test_parent_hash_tamper_blocks_finalization(client):
    bid = CTX["usd_batch"]
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 1
    with db() as conn:
        tip = conn.execute("SELECT height, parent_hash FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()
        orig, height = tip["parent_hash"], int(tip["height"])
        conn.execute("UPDATE chain_blocks SET parent_hash = %s WHERE height = %s", ("00" * 16, height))
        conn.commit()
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is False and obs["broken_at"] == height
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["chain_ok"] is False
    assert client.get("/settlements/" + bid).json()["chain_ok"] is False
    with db() as conn:
        conn.execute("UPDATE chain_blocks SET parent_hash = %s WHERE height = %s", (orig, height))
        conn.commit()
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is True
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "tentative"
    with db() as conn:
        sim.mine(conn, 11)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final" and by[bid]["confirmations"] == 12


def test_repeated_observe_is_idempotent(client):
    bid = CTX["usd_batch"]
    def finals():
        with db() as conn:
            return conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'settlement.final' AND resource_id = %s", (bid,)).fetchone()["c"]
    before = finals()
    assert before == 1
    for _ in range(2):
        client.post("/settlements/observe")
    assert finals() == 1


def test_reorg_reverts_tentative_batch_and_allows_resubmit(client):
    bid = CTX["p1"]["GBP"]["batch_id"]
    r = client.post(f"/settlements/{bid}/submit")
    assert r.status_code == 201 and r.json()["batch"]["nonce"] == 4
    txid = r.json()["batch"]["txid"]
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
        h = int(conn.execute("SELECT block_height FROM chain_txs WHERE txid = %s", (txid,)).fetchone()["block_height"])
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "tentative"
    with db() as conn:
        sim.reorg(conn, h - 1, drop_txids=[txid])
        conn.commit()
        assert conn.execute("SELECT status FROM chain_txs WHERE txid = %s", (txid,)).fetchone()["status"] == "orphaned"
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is True
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "reverted" and by[bid]["confirmations"] == 0
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "reverted" and detail["confirmations"] == 0 and detail["finalized_at"] is None
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM settlement_confirmations WHERE batch_id = %s", (bid,)).fetchone()["c"] == 0
        rev = conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'settlement.reverted' AND resource_id = %s", (bid,)).fetchone()["c"]
    assert rev == 1
    r2 = client.post(f"/settlements/{bid}/submit")
    assert r2.status_code == 201, r2.text
    assert r2.json()["batch"]["nonce"] == 4 and r2.json()["batch"]["txid"] != txid
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final"


def test_reorg_reincluded_tx_becomes_tentative_on_new_branch(client):
    bid = CTX["p1"]["JPY"]["batch_id"]
    r = client.post(f"/settlements/{bid}/submit")
    assert r.status_code == 201 and r.json()["batch"]["nonce"] == 5
    txid = r.json()["batch"]["txid"]
    with db() as conn:
        sim.mine(conn, 1)
        conn.commit()
        tx = conn.execute("SELECT block_height, block_hash FROM chain_txs WHERE txid = %s", (txid,)).fetchone()
        h, old_hash = int(tx["block_height"]), tx["block_hash"]
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 1
    with db() as conn:
        sim.reorg(conn, h - 1)
        conn.commit()
        tx2 = conn.execute("SELECT status, block_height, block_hash FROM chain_txs WHERE txid = %s", (txid,)).fetchone()
        assert tx2["status"] == "included" and int(tx2["block_height"]) == h and tx2["block_hash"] != old_hash
        reverted = conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'settlement.reverted' AND resource_id = %s", (bid,)).fetchone()["c"]
    assert reverted == 0
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is True
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["confirmations"] == 1
    assert client.get("/settlements/" + bid).json()["block_hash"] == tx2["block_hash"]
    with db() as conn:
        sim.mine(conn, 11)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final" and by[bid]["confirmations"] == 12


def test_reorg_reverts_final_batch_and_resubmission_recovers(client):
    bid = CTX["p1"]["EUR"]["batch_id"]
    r = client.post(f"/settlements/{bid}/submit")
    assert r.status_code == 201 and r.json()["batch"]["nonce"] == 6
    txid = r.json()["batch"]["txid"]
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
        h = int(conn.execute("SELECT block_height FROM chain_txs WHERE txid = %s", (txid,)).fetchone()["block_height"])
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final"
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM settlement_confirmations WHERE batch_id = %s", (bid,)).fetchone()["c"] == 1
        sim.reorg(conn, h - 1, drop_txids=[txid])
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "reverted" and by[bid]["confirmations"] == 0
    assert client.get("/settlements/" + bid).json()["finalized_at"] is None
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM settlement_confirmations WHERE batch_id = %s", (bid,)).fetchone()["c"] == 0
    r2 = client.post(f"/settlements/{bid}/submit")
    assert r2.status_code == 201, r2.text
    detail = r2.json()["batch"]
    assert detail["nonce"] == 6 and detail["status"] == "submitted" and detail["txid"] != txid
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final"


def test_commitment_mismatch_blocks_finality_until_restored(client):
    bid = CTX["p1"]["USDC"]["batch_id"]
    r = client.post(f"/settlements/{bid}/submit")
    assert r.status_code == 201 and r.json()["batch"]["nonce"] == 7
    txid = r.json()["batch"]["txid"]
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
        orig = conn.execute("SELECT payload FROM chain_txs WHERE txid = %s", (txid,)).fetchone()["payload"]
        tampered = json.loads(json.dumps(orig))
        tampered["commitment"] = "0" * 32
        conn.execute("UPDATE chain_txs SET payload = %s::jsonb WHERE txid = %s", (json.dumps(tampered), txid))
        conn.commit()
    obs = client.post("/settlements/observe").json()
    assert obs["chain_ok"] is True
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "tentative" and by[bid]["commitment_ok"] is False
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "tentative" and detail["commitment_ok"] is False and detail["finalized_at"] is None
    with db() as conn:
        conn.execute("UPDATE chain_txs SET payload = %s::jsonb WHERE txid = %s", (json.dumps(orig), txid))
        conn.commit()
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final" and by[bid]["commitment_ok"] is True


# -------------------------------------------------------- R4: dispute freezes
def test_dispute_freezes_account_and_holds_batches(client):
    x, y, z = "ACC-0201", "ACC-0202", "ACC-0203"
    j0 = client.post("/journal", json={"asset": "USD", "external_ref": "DSP-1", "description": "before dispute", "postings": [
        {"account_id": x, "amount_minor": "-5000"}, {"account_id": y, "amount_minor": "5000"}]})
    assert j0.status_code == 201
    d = client.post("/disputes", json={"account_id": x, "reason": "synthetic dispute"})
    assert d.status_code == 201, d.text
    dispute_id = d.json()["dispute_id"]
    assert d.json()["status"] == "open"
    assert client.post("/disputes", json={"account_id": x, "reason": "duplicate"}).status_code == 409
    assert client.post("/disputes", json={"account_id": "ACC-9999", "reason": "missing"}).status_code == 404
    assert client.post("/disputes", json={"account_id": x, "reason": " "}).status_code == 422
    frozen = client.post("/journal", json={"asset": "USD", "description": "frozen", "postings": [
        {"account_id": x, "amount_minor": "-10"}, {"account_id": y, "amount_minor": "10"}]})
    assert frozen.status_code == 409
    frozen2 = client.post("/journal", json={"asset": "USD", "description": "frozen payee", "postings": [
        {"account_id": y, "amount_minor": "-10"}, {"account_id": x, "amount_minor": "10"}]})
    assert frozen2.status_code == 409
    j1 = client.post("/journal", json={"asset": "USD", "external_ref": "DSP-2", "description": "after dispute", "postings": [
        {"account_id": y, "amount_minor": "-3000"}, {"account_id": z, "amount_minor": "3000"}]})
    assert j1.status_code == 201
    r = client.post("/netting/cycles", json={"period_id": "P4"})
    assert r.status_code == 200, r.text
    assert [b["asset"] for b in r.json()["batches"]] == ["USD"]
    batch = r.json()["batches"][0]
    bid = batch["batch_id"]
    assert batch["status"] == "on_hold" and batch["on_hold"] is True
    detail = client.get("/settlements/" + bid).json()
    assert sorted((p["account_id"], int(p["net_minor"])) for p in detail["positions"]) == [(x, -5000), (y, 2000), (z, 3000)]
    assert client.post(f"/settlements/{bid}/submit").status_code == 409
    rel = client.post(f"/disputes/{dispute_id}/release")
    assert rel.status_code == 200 and rel.json()["status"] == "released"
    assert bid in rel.json()["released_batches"]
    assert client.get("/settlements/" + bid).json()["status"] == "computed"
    s = client.post(f"/settlements/{bid}/submit")
    assert s.status_code == 201 and s.json()["batch"]["nonce"] == 8
    d2 = client.post("/disputes", json={"account_id": x, "reason": "second dispute"})
    assert d2.status_code == 201
    assert client.get("/settlements/" + bid).json()["status"] == "on_hold"
    assert client.post(f"/settlements/{bid}/submit").status_code == 409
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
    obs = client.post("/settlements/observe").json()
    by = {x["batch_id"]: x for x in obs["batches"]}
    assert by[bid]["status"] == "on_hold"
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "on_hold" and detail["chain_status"] != "final" and detail["finalized_at"] is None
    rel2 = client.post(f"/disputes/{d2.json()['dispute_id']}/release")
    assert rel2.status_code == 200
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "final" and detail["confirmations"] == 12
    assert client.post(f"/disputes/{d2.json()['dispute_id']}/release").status_code == 409
    assert client.post("/disputes/dsp-doesnotexist/release").status_code == 404
    j2 = client.post("/journal", json={"asset": "USD", "external_ref": "DSP-3", "description": "after release", "postings": [
        {"account_id": x, "amount_minor": "-1"}, {"account_id": y, "amount_minor": "1"}]})
    assert j2.status_code == 201


# --------------------------------------------------- R5: reconciliation
def test_reconcile_repairs_local_state_from_chain(client):
    with db() as conn:
        before = client.post("/settlements/reconcile").json()
    # nothing is wrong yet (the DSP-3 entry is still unassigned, not an imbalance)
    assert before["chain_ok"] is True and before["repaired"] == []
    j = client.post("/journal", json={"asset": "USD", "external_ref": "RECON-1", "description": "recon", "postings": [
        {"account_id": "ACC-0210", "amount_minor": "-7000"}, {"account_id": "ACC-0211", "amount_minor": "7000"}]})
    assert j.status_code == 201
    r = client.post("/netting/cycles", json={"period_id": "P5"})
    assert r.status_code == 200 and r.json()["batches"]
    batch = next(b for b in r.json()["batches"] if b["asset"] == "USD")
    bid = batch["batch_id"]
    s = client.post(f"/settlements/{bid}/submit")
    assert s.status_code == 201 and s.json()["batch"]["nonce"] == 9
    with db() as conn:
        conn.execute("UPDATE settlement_batches SET status = 'final' WHERE batch_id = %s", (bid,))
        conn.commit()
    rec = client.post("/settlements/reconcile").json()
    assert rec["chain_ok"] is True
    assert any(d["type"] == "local_state_mismatch" and d["batch_id"] == bid for d in rec["discrepancies"])
    assert bid in rec["repaired"]
    detail = client.get("/settlements/" + bid).json()
    assert detail["status"] == "submitted" and detail["finalized_at"] is None
    with db() as conn:
        sim.mine(conn, 12)
        conn.commit()
        repairs = conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'recon.repair'").fetchone()["c"]
    assert repairs == 1
    by = {x["batch_id"]: x for x in client.post("/settlements/observe").json()["batches"]}
    assert by[bid]["status"] == "final"
    rec2 = client.post("/settlements/reconcile").json()
    assert rec2["ok"] is True and rec2["repaired"] == [] and rec2["discrepancies"] == []
    rec3 = client.post("/settlements/reconcile").json()
    assert rec3["ok"] is True and rec3["repaired"] == []
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'recon.repair'").fetchone()["c"] == 1
    CTX["final_usd"] = bid


def test_reconcile_detects_position_tampering_without_hiding_it(client):
    bid = CTX["p1"]["BTC"]["batch_id"]
    with db() as conn:
        row = conn.execute("SELECT account_id, net_minor FROM settlement_positions WHERE batch_id = %s ORDER BY account_id LIMIT 1", (bid,)).fetchone()
        account_id, original = row["account_id"], int(row["net_minor"])
        conn.execute("UPDATE settlement_positions SET net_minor = %s WHERE batch_id = %s AND account_id = %s", (original + 1, bid, account_id))
        conn.commit()
    rec = client.post("/settlements/reconcile").json()
    assert rec["chain_ok"] is True
    assert any(d["type"] == "positions_imbalanced" and d["batch_id"] == bid for d in rec["discrepancies"])
    assert bid not in rec["repaired"]
    assert rec["ok"] is False
    with db() as conn:
        conn.execute("UPDATE settlement_positions SET net_minor = %s WHERE batch_id = %s AND account_id = %s", (original, bid, account_id))
        conn.commit()
    rec2 = client.post("/settlements/reconcile").json()
    assert rec2["ok"] is True and rec2["discrepancies"] == []


def test_reconcile_reports_chain_integrity_without_repairing(client):
    with db() as conn:
        tip = conn.execute("SELECT height, parent_hash FROM chain_blocks ORDER BY height DESC LIMIT 1").fetchone()
        orig, height = tip["parent_hash"], int(tip["height"])
        conn.execute("UPDATE chain_blocks SET parent_hash = %s WHERE height = %s", ("ff" * 16, height))
        conn.commit()
    rec = client.post("/settlements/reconcile").json()
    assert rec["chain_ok"] is False and rec["broken_at"] == height
    assert any(d["type"] == "chain_integrity" for d in rec["discrepancies"])
    assert rec["repaired"] == [] and rec["ok"] is False
    with db() as conn:
        conn.execute("UPDATE chain_blocks SET parent_hash = %s WHERE height = %s", (orig, height))
        conn.commit()
    rec2 = client.post("/settlements/reconcile").json()
    assert rec2["chain_ok"] is True and rec2["ok"] is True


# ------------------------------------------------------------ R6: audit chain
def test_audit_chain_links_and_verify(client):
    logs = client.get("/audit/logs", params={"limit": 1000}).json()
    rows = logs["rows"]
    assert logs["total"] == len(rows) and len(rows) > 20
    prev = "GENESIS"
    for row in rows:
        details = json.dumps(row["details"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        material = "|".join([prev, row["actor"], row["action"], row["resource_type"], str(row["resource_id"]), details, row["created_at"]])
        assert row["prev_hash"] == prev, row["id"]
        assert hashlib.sha256(material.encode("utf-8")).hexdigest()[:32] == row["hash"], row["id"]
        prev = row["hash"]
    ver = client.get("/audit/verify").json()
    assert ver["ok"] is True and ver["checked"] == len(rows) and ver["broken_at"] is None
    actions = {r["action"] for r in rows}
    required = {"dataset.seeded", "journal.created", "netting.computed", "settlement.submitted", "settlement.tentative", "settlement.final", "settlement.reverted", "dispute.opened", "dispute.released", "recon.repair"}
    assert required <= actions, required - actions
    page = client.get("/audit/logs", params={"limit": 3, "offset": 2}).json()
    assert [r["id"] for r in page["rows"]] == [rows[2]["id"], rows[3]["id"], rows[4]["id"]]


def test_audit_log_is_append_only_at_database_level(client):
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
        first = conn.execute("SELECT id, action FROM audit_log ORDER BY id LIMIT 1").fetchone()
    for statement in ("UPDATE audit_log SET action = 'tampered' WHERE id = %s", "DELETE FROM audit_log WHERE id = %s"):
        conn = db()
        try:
            with pytest.raises(psycopg.Error):
                conn.execute(statement, (first["id"],))
                conn.commit()
        finally:
            conn.rollback()
            conn.close()
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"] == total
        assert conn.execute("SELECT action FROM audit_log WHERE id = %s", (first["id"],)).fetchone()["action"] == first["action"]
    # deliberate tampering with the trigger disabled must be detected by /audit/verify
    with db() as conn:
        conn.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
        conn.execute("UPDATE audit_log SET action = 'tampered' WHERE id = %s", (first["id"],))
        conn.execute("ALTER TABLE audit_log ENABLE TRIGGER USER")
        conn.commit()
    ver = client.get("/audit/verify").json()
    assert ver["ok"] is False and ver["broken_at"] == first["id"]
    with db() as conn:
        conn.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
        conn.execute("UPDATE audit_log SET action = %s WHERE id = %s", (first["action"], first["id"]))
        conn.execute("ALTER TABLE audit_log ENABLE TRIGGER USER")
        conn.commit()
    ver = client.get("/audit/verify").json()
    assert ver["ok"] is True


# ---------------------------------------------------------- platform contract
def test_health_and_chain_status(client):
    health = client.get("/health").json()
    assert health["ok"] is True and health["service"] == "settlerail"
    status = client.get("/chain/status").json()
    with db() as conn:
        head = sim.tip(conn)
        canonical = sim.canonical_nonce(conn)
        pending = sim.pending_count(conn)
        chain_ok, _ = sim.verify_chain(conn)
    assert chain_ok is True and status["chain_ok"] is True
    assert status["tip_height"] == head["height"] == health["chain_tip"]
    assert status["operator"] == "operator-001"
    assert status["canonical_nonce"] == canonical and status["pending_count"] == pending
    assert status["next_nonce"] == canonical + pending + 1 and status["nonce_gap"] is False


def test_simulator_is_unmodified():
    sim_dir = Path(__file__).resolve().parents[1] / "environment" / "simchain"
    if not (sim_dir / "sim.py").is_file():
        sim_dir = Path(APP_DIR) / "simchain"
    assert (sim_dir / "sim.py").is_file(), sim_dir
    for name, expected in SIMCHAIN_HASHES.items():
        actual = hashlib.sha256((sim_dir / name).read_bytes()).hexdigest()
        assert actual == expected, name