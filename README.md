# SettleRail B4 - Blockchain Settlement Cross-Module Evolution (Harbor task)

A reproducible Harbor-style evaluation task in the blockchain-settlement domain. The agent starts from a realistic but incomplete multi-asset netting and settlement service (FastAPI + PostgreSQL 16, deterministic settlement-chain simulator, 8 assets / 300 accounts / 12000 journal entries / 4320 blocks) and must implement exact integer accounting, netting with commitments, nonce-managed chain submission, 12-confirmation finality, reorg safety, dispute freezes, chain reconciliation and a tamper-evident audit chain.

- Difficulty: hard, category: backend, synthetic data only (see `docs/AI_AUTHORIZATION.md`)
- Reward: 1 when all 28 hidden grading tests pass, 0 otherwise
- License: MIT (see `LICENSE`, `SOURCES.csv`, `licenses/`)

## Repository layout (Harbor task format)

| Path | Purpose |
| --- | --- |
| `task.toml`, `instruction.md` | Harbor task metadata and the agent-facing contract (R1-R6, API shapes, dataset contract) |
| `environment/Dockerfile`, `docker-compose.yaml`, `requirements.txt` | PostgreSQL 16 + pinned Python dependencies + app image |
| `environment/settlerail/` | Baseline service (runnable, intentionally incomplete) |
| `environment/simchain/sim.py` | Verifier-owned deterministic settlement-chain simulator (mines blocks, handles nonces, mines alternative branches on reorg) |
| `solution/solve.sh`, `solution/reference/settlerail/` | Reference solution installed over the baseline |
| `tests/test_outputs.py` | Hidden grading suite (28 tests; FastAPI TestClient + direct PostgreSQL inspection) |
| `tests/test.sh` | Verifier wrapper: pytest exit code 0 -> reward 1, else reward 0 |
| `scripts/grade.py`, `scripts/grade_attempt.py` | Local oracle runner (same flow in Docker) and trial-attempt grader |
| `scripts/run_mutations.py`, `scripts/mutants16932.json` | 20 non-equivalent mutants + report generation (AC3) |
| `docs/milestones.md`, `docs/dependency.mmd`, `docs/dependency.svg`, `docs/checkpoints.json`, `docs/timeline.jsonl`, `docs/check_trace.py` | Milestones, dependency graph, checkpoints, timeline and validator (AC4) |
| `docs/ac5-trial/`, `docs/audit_trial.py`, `docs/ac5-audit.txt` | Blind model trial artifacts (patch, transcript, grading, telemetry) and anti-cheat audit (AC5) |
| `docs/mutation-report.md`, `docs/ac3-mutation.jsonl` | Mutation results (AC3) |
| `docs/evidence/` | Real command logs for the oracle runs, mutation run, timeline check and audit |

## Requirements

- Docker Engine with the Compose plugin; local images or pull access for `postgres:16` and `python:3.11-slim` during the first build.
- No cloud account, external API or real payment network is used. The chain is the bundled deterministic simulator; credentials in `docker-compose.yaml` are synthetic development values that only work inside this compose project.
- Python 3.10+ on the host for the helper scripts (`scripts/`, `docs/`); the task itself runs in Docker.

## Quick start (local oracle)

```text
# 1. build the task image (first time only; installs pinned deps)
docker compose -f environment/docker-compose.yaml -p settlerail16932 build app

# 2. grade the reference solution (applies solution/solve.sh, then runs hidden tests)
python scripts/grade.py --variant reference --no-build --log docs/evidence/ac2-reference.log
#    expected: 28 passed, pytest_exit=0, reward=1, runner exit 0

# 3. grade the empty submission (baseline as shipped)
python scripts/grade.py --variant baseline --no-build --log docs/evidence/ac2-baseline.log
#    expected: 25 failed, 3 passed, pytest_exit=1, reward=0, runner exit 1

# 4. syntax check
python -m compileall -q environment/settlerail solution/reference/settlerail tests scripts docs

# 5. mutation testing (20 mutants; about 10 minutes)
python scripts/run_mutations.py
#    expected: MUTATION_SCORE 20/20 killed, exit 0

# 6. milestone timeline validation
python docs/check_trace.py
#    expected: ok true, exit 0
```

`scripts/grade.py` maps the pytest exit code to the reward, prints `pytest_exit` / `reward` / `elapsed_seconds`, writes the full transcript to `--log`, and tears down the compose project afterwards. Inside the app container the verifier entry point is `tests/test.sh` (writes `/logs/verifier/reward.txt`).

## End-to-end flow for the solver

1. `docker compose -f environment/docker-compose.yaml up --build -d` starts `db` and `app`; the entrypoint runs `python -m settlerail.seed` then serves the API.
2. The agent edits `settlerail/` in place according to `instruction.md` (controls R1-R6) and must not modify `simchain/`.
3. The verifier mounts `tests/` and runs `pytest /tests/test_outputs.py`. The suite resets the schema with `settlerail.seed.reset_and_seed()` (8 assets / 300 accounts / 12000 journals / 4320 blocks) and drives the chain with `simchain.sim.mine()` and `simchain.sim.reorg()` between HTTP calls.
4. Reference solution: `solution/solve.sh` copies `solution/reference/settlerail/*.py` over `/app/settlerail/`; the same flow produces reward 1.

## Acceptance criteria map

| AC | Requirement | Artifact / evidence |
| --- | --- | --- |
| AC1 | Complete, reproducible Harbor environment | `task.toml`, `instruction.md`, `environment/` (Dockerfile, compose, seed, simulator, baseline), `tests/test_outputs.py`; deterministic 8/300/12000/4320 dataset; two independent container runs in `docs/evidence/ac2-reference.log` and `docs/evidence/ac2-baseline.log` |
| AC2 | Reference passes, empty submission fails | `docs/evidence/ac2-reference.log` (28 passed, EXIT 0, reward 1) and `docs/evidence/ac2-baseline.log` (25 failed / 3 passed, EXIT 1, reward 0); `scripts/grade.py` |
| AC3 | Mutation testing with results | `scripts/run_mutations.py`, `scripts/mutants16932.json`, `docs/ac3-mutation.jsonl`, `docs/mutation-report.md`, `docs/evidence/ac3-mutation-run.log` (20/20 killed) |
| AC4 | Milestones, dependency graph, checkpoints | `docs/milestones.md`, `docs/dependency.mmd`, `docs/dependency.svg`, `docs/checkpoints.json`, `docs/timeline.jsonl`, `docs/check_trace.py`, `docs/evidence/ac4-check-trace.log` |
| AC5 | Model trial + anti-cheat audit | `docs/ac5-trial/` (attempt patch, transcript, grading log, telemetry), `scripts/grade_attempt.py`, `docs/audit_trial.py`, `docs/ac5-audit.txt` |
| AC6 | Sources and authorization | `LICENSE`, `SOURCES.csv`, `licenses/THIRD_PARTY.md`, `licenses/*.txt`, `docs/AI_AUTHORIZATION.md` |

## Measured results (final run, from logs)

| Check | Command | Result |
| --- | --- | --- |
| Reference oracle | `python scripts/grade.py --variant reference --no-build` | 28 passed, pytest_exit=0, reward=1 |
| Empty submission | `python scripts/grade.py --variant baseline --no-build` | 25 failed, 3 passed, pytest_exit=1, reward=0 |
| Mutation score | `python scripts/run_mutations.py` | 20/20 killed |
| Timeline check | `python docs/check_trace.py` | ok=true, six milestones M0-M5 over H0-H72 |
| Trial grading | `python scripts/grade_attempt.py --attempt-dir ...` | see `docs/ac5-trial/grading.log` |
| Anti-cheat audit | `python docs/audit_trial.py ...` | verdict PASS, see `docs/ac5-audit.txt` |
| Syntax | `python -m compileall -q environment/settlerail solution/reference/settlerail tests scripts docs` | exit 0 |

See `docs/REPRODUCE.md` for a compact per-AC reproduction sheet.
