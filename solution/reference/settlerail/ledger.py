"""Double-entry ledger on exact integer minor units."""
from decimal import Decimal

from fastapi import HTTPException

from . import audit
from .audit import utcnow
from .money import parse_amount


def _account_exists(conn, account_id):
    return conn.execute("SELECT 1 FROM accounts WHERE account_id = %s", (account_id,)).fetchone() is not None


def account_under_dispute(conn, account_id):
    return conn.execute(
        "SELECT 1 FROM disputes WHERE account_id = %s AND status = 'open' LIMIT 1", (account_id,)
    ).fetchone() is not None


def _postings_of(conn, entry_id):
    rows = conn.execute(
        "SELECT account_id, amount_minor FROM postings WHERE entry_id = %s ORDER BY posting_id", (entry_id,)
    ).fetchall()
    return [(r["account_id"], int(Decimal(r["amount_minor"]))) for r in rows]


def entry_view(conn, row, created=None):
    postings = _postings_of(conn, row["entry_id"])
    view = {
        "entry_id": row["entry_id"],
        "asset": row["asset"],
        "external_ref": row["external_ref"],
        "description": row["description"],
        "cycle_id": row["cycle_id"],
        "postings": [{"account_id": a, "amount_minor": str(v)} for a, v in postings],
        "created_at": audit.iso(row["created_at"]),
    }
    if created is not None:
        view["created"] = created
    return view


def create_journal(conn, body, actor="api"):
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="invalid_body")
    asset = body.get("asset")
    if not isinstance(asset, str) or conn.execute("SELECT 1 FROM assets WHERE symbol = %s", (asset,)).fetchone() is None:
        raise HTTPException(status_code=422, detail="unknown_asset")
    description = body.get("description", "")
    if not isinstance(description, str) or len(description) > 512:
        raise HTTPException(status_code=422, detail="invalid_description")
    external_ref = body.get("external_ref")
    if external_ref is not None and (not isinstance(external_ref, str) or not external_ref or len(external_ref) > 128):
        raise HTTPException(status_code=422, detail="invalid_external_ref")
    postings = body.get("postings")
    if not isinstance(postings, list) or len(postings) < 2:
        raise HTTPException(status_code=422, detail="at_least_two_postings_required")
    parsed = []
    for item in postings:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="invalid_posting")
        account_id = item.get("account_id")
        if not isinstance(account_id, str) or not account_id:
            raise HTTPException(status_code=422, detail="invalid_account")
        try:
            amount = parse_amount(item.get("amount_minor"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        parsed.append((account_id, amount))
    if sum(amount for _, amount in parsed) != 0:
        raise HTTPException(status_code=422, detail="postings_unbalanced")
    for account_id, _ in parsed:
        if not _account_exists(conn, account_id):
            raise HTTPException(status_code=404, detail="account_not_found")
    for account_id, _ in parsed:
        if account_under_dispute(conn, account_id):
            raise HTTPException(status_code=409, detail="account_frozen")
    if external_ref:
        existing = conn.execute("SELECT * FROM journal_entries WHERE external_ref = %s", (external_ref,)).fetchone()
        if existing is not None:
            same = (
                existing["asset"] == asset
                and existing["description"] == description
                and sorted(_postings_of(conn, existing["entry_id"])) == sorted(parsed)
            )
            if not same:
                raise HTTPException(status_code=409, detail="external_ref_conflict")
            return entry_view(conn, existing, created=False)
    now = utcnow()
    row = conn.execute(
        "INSERT INTO journal_entries(external_ref, asset, description, cycle_id, created_at) VALUES (%s,%s,%s,NULL,%s) RETURNING entry_id, external_ref, asset, description, cycle_id, created_at",
        (external_ref, asset, description, now),
    ).fetchone()
    for account_id, amount in parsed:
        conn.execute(
            "INSERT INTO postings(entry_id, account_id, amount_minor, created_at) VALUES (%s,%s,%s,%s)",
            (row["entry_id"], account_id, amount, now),
        )
    audit.append(conn, actor, "journal.created", "journal_entry", str(row["entry_id"]), {
        "entry_id": row["entry_id"], "asset": asset, "external_ref": external_ref, "posting_count": len(parsed),
    })
    return entry_view(conn, row, created=True)


def get_journal(conn, entry_id):
    row = conn.execute("SELECT * FROM journal_entries WHERE entry_id = %s", (entry_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="journal_not_found")
    return entry_view(conn, row)


def balances(conn, account_id):
    if not _account_exists(conn, account_id):
        raise HTTPException(status_code=404, detail="account_not_found")
    rows = conn.execute(
        "SELECT a.symbol AS asset, COALESCE((SELECT SUM(p.amount_minor) FROM postings p JOIN journal_entries je ON je.entry_id = p.entry_id WHERE p.account_id = %s AND je.asset = a.symbol), 0) AS balance FROM assets a ORDER BY a.symbol",
        (account_id,),
    ).fetchall()
    return {
        "account_id": account_id,
        "balances": [{"asset": r["asset"], "balance_minor": str(int(Decimal(r["balance"])))} for r in rows],
    }
