"""FastAPI application for SettleRail."""
from contextlib import contextmanager

from fastapi import Body, FastAPI, Query
from fastapi.responses import JSONResponse

from . import audit, disputes, ledger, netting, settlement
from .db import connect
import simchain.sim as sim


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_app() -> FastAPI:
    app = FastAPI(title="SettleRail", version="1.0.0")

    @app.get("/health")
    def health():
        with session() as conn:
            head = sim.tip(conn)
            return {"ok": True, "service": "settlerail", "chain_tip": head["height"] if head else None}

    @app.get("/assets")
    def assets():
        with session() as conn:
            rows = conn.execute("SELECT symbol, name, scale, kind FROM assets ORDER BY symbol").fetchall()
            return {"assets": [dict(r) for r in rows]}

    @app.get("/accounts/{account_id}/balances")
    def account_balances(account_id: str):
        with session() as conn:
            return ledger.balances(conn, account_id)

    @app.post("/journal")
    def post_journal(body: dict = Body(...)):
        with session() as conn:
            view = ledger.create_journal(conn, body)
            return JSONResponse(status_code=201 if view.get("created") else 200, content=view)

    @app.get("/journal/{entry_id}")
    def get_journal(entry_id: int):
        with session() as conn:
            return ledger.get_journal(conn, entry_id)

    @app.post("/netting/cycles")
    def netting_cycles(body: dict = Body(...)):
        with session() as conn:
            period_id = body.get("period_id") if isinstance(body, dict) else None
            return netting.run(conn, period_id)

    @app.get("/settlements/{batch_id}")
    def settlement_detail(batch_id: str):
        with session() as conn:
            return settlement.batch_view(conn, settlement.get_batch(conn, batch_id))

    @app.post("/settlements/observe")
    def settlement_observe():
        with session() as conn:
            return settlement.observe(conn)

    @app.post("/settlements/reconcile")
    def settlement_reconcile():
        with session() as conn:
            return settlement.reconcile(conn)

    @app.post("/settlements/{batch_id}/submit")
    def settlement_submit(batch_id: str):
        with session() as conn:
            result = settlement.submit(conn, batch_id)
            return JSONResponse(status_code=201 if result["created"] else 200, content=result)

    @app.post("/disputes")
    def dispute_open(body: dict = Body(...)):
        with session() as conn:
            return JSONResponse(status_code=201, content=disputes.open_dispute(conn, body))

    @app.post("/disputes/{dispute_id}/release")
    def dispute_release(dispute_id: str):
        with session() as conn:
            return disputes.release_dispute(conn, dispute_id)

    @app.get("/audit/logs")
    def audit_logs(limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
        with session() as conn:
            return audit.rows(conn, limit, offset)

    @app.get("/audit/verify")
    def audit_verify():
        with session() as conn:
            return audit.verify(conn)

    @app.get("/chain/status")
    def chain_status():
        with session() as conn:
            chain_ok, broken_at = sim.verify_chain(conn)
            head = sim.tip(conn)
            operator = settlement.operator_id()
            return {
                "tip_height": head["height"], "tip_hash": head["hash"],
                "chain_ok": chain_ok, "broken_at": broken_at,
                "operator": operator,
                "canonical_nonce": sim.canonical_nonce(conn, operator),
                "pending_count": sim.pending_count(conn, operator),
                "next_nonce": sim.next_nonce(conn, operator),
                "nonce_gap": sim.has_nonce_gap(conn, operator),
            }

    return app


app = create_app()
