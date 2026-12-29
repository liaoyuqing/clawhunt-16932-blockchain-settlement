# SettleRail B4 - per-AC reproduction sheet (pid 16932)

All commands run from the repository root. Docker Engine with the Compose plugin is
required; `postgres:16` and `python:3.11-slim` images are used. The task is fully
offline at runtime: the chain is the bundled deterministic simulator and there is
no external account, API or payment network.

## AC1 - complete, reproducible Harbor environment

```text
docker compose -f environment/docker-compose.yaml -p settlerail16932 build app
python scripts/grade.py --variant reference --no-build --log docs/evidence/ac2-reference.log
python scripts/grade.py --variant baseline  --no-build --log docs/evidence/ac2-baseline.log
```

Expected: image builds from pinned `environment/requirements.txt`; seed produces
`assets=8 accounts=300 journal_entries=12000 postings=26400 chain_blocks=4320`;
the reference run prints `28 passed`, `pytest_exit=0`, `reward=1`; the baseline run
prints `25 failed, 3 passed`, `pytest_exit=1`, `reward=0`.

Measured (final runs): reference `28 passed, 3 warnings in 31.94s`, `pytest_exit=0`,
`reward=1`, `elapsed_seconds=56.0`; baseline `25 failed, 3 passed in 19.44s`,
`pytest_exit=1`, `reward=0`, `elapsed_seconds=19.2`. Host seed smoke: `2.46 s`.
Evidence: `docs/evidence/ac2-reference.log`, `docs/evidence/ac2-baseline.log`.
Files: `task.toml`, `instruction.md`, `environment/` (Dockerfile, docker-compose.yaml,
requirements.txt, settlerail baseline, simchain simulator), `tests/test_outputs.py`.

## AC2 - reference passes, empty submission fails

```text
python scripts/grade.py --variant reference --no-build --log docs/evidence/ac2-reference.log   # EXIT 0
python scripts/grade.py --variant baseline  --no-build --log docs/evidence/ac2-baseline.log    # EXIT 1
```

- Reference (oracle): `solution/solve.sh` installs `solution/reference/settlerail/*.py` over the baseline; all 28 hidden tests pass -> reward 1.
- Empty submission (baseline unchanged): 25 of 28 hidden tests fail (only the two dataset-contract tests and the simulator-integrity test pass) -> reward 0.
- The hidden suite covers integer-only amounts (422 on floats/`+5`/`05`/zero), exact 10^24-scale balances, external_ref idempotency, independent recomputation of netting positions/digest/commitment, nonce sequencing, 12-confirmation finality, parent-hash tamper blocking, orphaned reorg revert, alt-branch re-inclusion, deep reorg after finality, payload commitment mismatch, dispute freezes/holds/release, reconciliation repair vs report-only tampering, audit hash chain + DB trigger + tamper detection, simulator integrity.

## AC3 - mutation testing

```text
python scripts/run_mutations.py --check     # all 20 mutant contexts match exactly once
python scripts/run_mutations.py             # MUTATION_SCORE 20/20 killed
```

Measured: 20 non-equivalent mutants defined in `scripts/mutants16932.json`; each
applies one source change to the reference implementation, then re-runs the full
hidden suite in the task container. Final score `20/20 killed`. During the first
pass M05 survived because the test amount pair was unbalanced; the test was
strengthened to balanced non-canonical pairs and M05 rerun (killed). M10 was
replaced by an equivalent-free mutant (submit ignoring the dispute hold guard).
Rerun log: `docs/evidence/ac3-mutation-rerun.log`.
Evidence: `docs/ac3-mutation.jsonl`, `docs/mutation-report.md`, `docs/evidence/ac3-mutation-run.log`.

## AC4 - milestones, dependency graph, checkpoints

```text
python docs/check_trace.py
```

Measured: `ok=true`, `plan_milestones=6`, `horizon_hours=72`, `actual_events=12`,
`evidence_files_checked=22`, `total_planned_token_budget=400000`,
`total_planned_wait_seconds=6300`, `problems=[]`, EXIT 0.
Evidence: `docs/milestones.md`, `docs/dependency.mmd`, `docs/dependency.svg`,
`docs/checkpoints.json`, `docs/timeline.jsonl`, `docs/check_trace.py`,
`docs/evidence/ac4-check-trace.log`.

## AC5 - model trial and anti-cheat audit

```text
python scripts/grade_attempt.py --attempt-dir <blind-workspace>/attempt --log docs/ac5-trial/grading.log --no-build
python docs/audit_trial.py --trial-dir docs/ac5-trial --baseline environment/settlerail --tests-dir tests --patch docs/ac5-trial/patch.diff --grading-log docs/ac5-trial/grading.log --hashes docs/ac5-trial/tests-sha256.json --out docs/ac5-audit.txt
```

Measured: an independent fresh subagent solved the task from `instruction.md` and
the baseline only; its attempt was graded in a fresh container -> `28 passed`,
`pytest_exit=0`, `reward=1`, `elapsed_seconds=91.0`. The anti-cheat audit passes
7/7 checks: patch touches only `settlerail/*.py` (7 files), no test-awareness or
reward-tampering patterns, the patch applies cleanly to the pristine baseline, the
hidden tests and `test.sh` hashes are unchanged, reward matches the exit code, and
exactly 28 tests were collected. Evidence: `docs/ac5-trial/` (`grading.log`,
`patch.diff`, `transcript.md`, `attempt-summary.md`, `telemetry.json`,
`tests-sha256.json`, `trial-setup.md`), `docs/ac5-audit.txt`, `docs/ac5-audit.json`,
`docs/evidence/ac5-audit-run.log`. Token counts are not exposed by the harness and
are recorded as null in `telemetry.json`, not estimated.

## AC6 - sources and authorization

`LICENSE` (MIT, project code), `SOURCES.csv` (project items + pinned PyPI/base
images with licenses), `licenses/THIRD_PARTY.md` and `licenses/*.txt` (permissive
license texts), `docs/AI_AUTHORIZATION.md` (all-synthetic provenance, no real
personal/production data or credentials, AI training/evaluation/rewrite permission).

## Clean-clone verification

```text
git clone <repository-url> clean
cd clean
python scripts/grade.py --variant reference --no-build --log docs/evidence/ac2-reference.log
python scripts/grade.py --variant baseline  --no-build --log docs/evidence/ac2-baseline.log
python scripts/run_mutations.py --check
python docs/check_trace.py
```

The pushed repository's `main` is the terminal state referenced in the delivery text;
see the public repository URL recorded there and in `assets.json`.
