# SettleRail B4 milestones and checkpoints (AC4)

Horizon: **H0-H72** (72 hours) anchored at `2026-12-28T20:00:00+00:00`, ending
`2026-12-31T20:00:00+00:00`, just before the assignment deadline. Six milestones
M0 -> M5, each with a hard dependency on the previous one and a runnable
checkpoint. Planned wait durations account for image builds, PostgreSQL health
waits and long sequential test runs. Token budgets are planning envelopes
(per-milestone) and are validated by `docs/check_trace.py`; per-subagent token
counters are not exposed by the harness, so actual token values are recorded as
null where unknown instead of being fabricated.

| Milestone | Hours | Scope | Depends on | Planned tokens | Planned wait (s) | AC |
| --- | --- | --- | --- | ---: | ---: | --- |
| M0 | H0-H8 | Task skeleton, Dockerfile + compose, deterministic dataset (8 assets / 300 accounts / 12000 journals / 4320 blocks), baseline service, hidden test fixture | - | 40000 | 600 | AC1 |
| M1 | H8-H20 | R1 exact integer ledger: canonical amount strings, 422/404/409 boundaries, external_ref idempotency, exact per-asset balances | M0 | 60000 | 900 | AC1, AC2 |
| M2 | H20-H32 | R2 netting: one-time entry binding, non-zero positions, positions digest + commitment, idempotent cycles, zero-net assets produce no batch | M1 | 60000 | 900 | AC2 |
| M3 | H32-H48 | R3 chain settlement: nonce allocation, payload/txid binding, 12-confirmation finality, parent/hash verification, reorg revert/re-inclusion, commitment checks | M2 | 90000 | 1200 | AC2 |
| M4 | H48-H58 | R4/R5 disputes and reconciliation: freezes, batch holds, release recovery, chain reconciliation repairs, tamper reporting without hiding | M3 | 60000 | 900 | AC2 |
| M5 | H58-H72 | R6 audit hash chain + trigger, empty-submission control, 20-mutant mutation testing, blind model trial + anti-cheat audit, provenance, final package | M4 | 90000 | 1800 | AC2-AC6 |

Planned totals: 400000 tokens, 6300 seconds of build/wait time.

## Dependency graph

```mermaid
graph TD
  M0["M0 H0-H8: environment + deterministic dataset"] --> M1["M1 H8-H20: R1 integer ledger"]
  M1 --> M2["M2 H20-H32: R2 netting"]
  M2 --> M3["M3 H32-H48: R3 chain settlement + reorg"]
  M3 --> M4["M4 H48-H58: R4/R5 dispute freeze + reconcile"]
  M4 --> M5["M5 H58-H72: R6 audit + mutation + trial + packaging"]
  M0 -. simulator + dataset contract .-> M3
  M1 -. posting/balance fixtures .-> M3
  M2 -. batch/commitment fixtures .-> M4
  M3 -. chain state .-> M5
```

The machine-readable graph is `docs/dependency.mmd` (Mermaid) and
`docs/dependency.svg` (rendered). The validator proves acyclicity by requiring
every dependency to finish before its dependent milestone starts.

## Checkpoints (commands and expected results)

For each milestone the commands run inside the task container against the app
image, except M0/M5 packaging commands which also run on the host.

| Milestone | Checkpoint command | Expected | Evidence |
| --- | --- | --- | --- |
| M0 | `python -m settlerail.seed` | summary assets=8, accounts=300, journal_entries=12000, postings=26400, chain_blocks=4320 | `environment/settlerail/seed.py`, `environment/simchain/sim.py` |
| M0 | `python -m pytest /tests/test_outputs.py -q -k 'seed_dataset or seed_ledger'` | 2 passed | `tests/test_outputs.py` |
| M1 | `python -m pytest /tests/test_outputs.py -q -k 'journal or balances'` | 12 passed | `solution/reference/settlerail/money.py`, `ledger.py` |
| M2 | `python -m pytest /tests/test_outputs.py -q -k 'netting'` | 3 passed | `solution/reference/settlerail/netting.py`, `docs/evidence/ac2-reference.log` |
| M3 | `python -m pytest /tests/test_outputs.py -q -k 'submit or tentative or observe_before or parent_hash or repeated_observe or reorg or commitment'` | 10 passed | `solution/reference/settlerail/settlement.py`, `docs/evidence/ac2-reference.log` |
| M4 | `python -m pytest /tests/test_outputs.py -q -k 'dispute or reconcile'` | 4 passed | `solution/reference/settlerail/disputes.py`, `docs/evidence/ac2-reference.log` |
| M5 | `python scripts/run_mutations.py` | 20/20 killed | `docs/ac3-mutation.jsonl`, `docs/mutation-report.md`, `docs/evidence/ac3-mutation-run.log` |
| M5 | `python docs/audit_trial.py --trial-dir docs/ac5-trial --baseline environment/settlerail --tests-dir tests --patch docs/ac5-trial/patch.diff --grading-log docs/ac5-trial/grading.log --hashes docs/ac5-trial/tests-sha256.json --out docs/ac5-audit.txt` | verdict PASS | `docs/ac5-audit.txt`, `docs/ac5-audit.json` |
| M5 | `python docs/check_trace.py` | ok true, 6 plans, horizon 72 | `docs/evidence/ac4-check-trace.log` |

## Actual timeline records

`docs/timeline.jsonl` contains the six `plan` rows (hour windows, timestamps,
dependencies, token budget, wait seconds, checkpoint commands, expected values,
AC list, evidence paths) plus `actual` rows written during delivery (seed smoke,
host reference run, Docker oracle runs, mutation run, blind trial). Actual rows
carry real wall-clock timestamps and elapsed seconds; token values are null when
the harness does not expose them. `python docs/check_trace.py` validates both.
