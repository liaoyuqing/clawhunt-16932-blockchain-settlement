# AC5 blind model trial - setup record

- Trial id: `16932-blind-model-trial-1`
- Workspace: `E:\AI接单\Clawhunt-5\trial\16932-blind` (copy of `environment/` baseline + simulator + Dockerfile/compose/requirements, and `instruction.md` only). The hidden grading tests, reference solution, delivery records and all other trials were outside the workspace and the solver was explicitly instructed not to read `E:\AI接单\Clawhunt-5\delivery` or any other implementation.
- Solver: independent subagent `delivery-16932/trial-solver-16932` (fresh context), given only the instruction and the baseline workspace, with a ~20 minute budget.
- Model: inherited DeepSeek Harness subagent default model (same provider family as the delivery session). The harness does not expose per-subagent token counters, so tokens/tool_calls are recorded as null rather than estimated.
- Self-test environment offered to the solver: a host Python venv with the pinned dependencies and a dedicated PostgreSQL database (`trial16932`), so the solver could run `settlerail.seed`, FastAPI TestClient checks and `simchain.sim.mine/reorg` without touching Docker or other databases.
- Grading: the attempt in `attempt/settlerail` is copied over `/app/settlerail` in a fresh task container and graded with the unmodified hidden suite (`scripts/grade_attempt.py`).
- Initial workspace copy time: 2026-12-29T13:34Z. Grading log: `docs/ac5-trial/grading.log`.
