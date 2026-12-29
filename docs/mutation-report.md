# AC3 Mutation Testing Report

- Task: SettleRail B4 blockchain settlement (pid 16932)
- Method: single non-equivalent source mutation applied to the reference implementation; full hidden grading suite re-run inside the task container against PostgreSQL 16
- Mutants defined: 20
- Mutants killed: 20
- Mutation score: 100.0%
- Machine-readable log: [docs/ac3-mutation.jsonl](ac3-mutation.jsonl)

| ID | File | Operator | Mutation | Killed | Exit | Failed tests | Examples |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M01 | netting.py | state-assignment-removal | netting no longer assigns journal entries to the cycle | yes | 1 | 5 | test_netting_assigns_entries_and_is_idempotent, test_netting_zero_net_cycle_produces_no_batch, test_dispute_freezes_account_and_holds_batches |
| M02 | netting.py | arithmetic | total debit is computed from credits and halved | yes | 1 | 16 | test_netting_matches_independent_computation, test_netting_assigns_entries_and_is_idempotent, test_submit_creates_chain_tx_with_nonce_and_commitment |
| M03 | netting.py | hash-input | positions digest drops the sign of each net position | yes | 1 | 17 | test_netting_matches_independent_computation, test_netting_assigns_entries_and_is_idempotent, test_submit_creates_chain_tx_with_nonce_and_commitment |
| M04 | ledger.py | validation-removal | unbalanced journal postings are accepted | yes | 1 | 19 | test_journal_rejects_unbalanced_and_unknown_accounts, test_journal_accepts_large_integers_exactly, test_netting_matches_independent_computation |
| M05 | money.py | validation-removal | non-canonical amount forms such as +5 or 05 are accepted | yes | 1 | 17 | test_journal_rejects_non_integer_amount_forms, test_netting_matches_independent_computation, test_netting_assigns_entries_and_is_idempotent |
| M06 | ledger.py | idempotency-removal | replaying an external_ref is treated as a conflict instead of returning the original entry | yes | 1 | 1 | test_journal_external_ref_idempotency |
| M07 | ledger.py | guard-removal | journal postings are allowed for accounts under dispute | yes | 1 | 3 | test_dispute_freezes_account_and_holds_batches, test_reconcile_repairs_local_state_from_chain, test_audit_chain_links_and_verify |
| M08 | settlement.py | nonce-reuse | every settlement transaction gets nonce 1 | yes | 1 | 13 | test_submit_is_idempotent_and_allocates_sequential_nonces, test_tentative_then_final_at_twelve_confirmations, test_observe_before_inclusion_keeps_submitted |
| M09 | settlement.py | threshold | finality threshold lowered from 12 to 11 confirmations | yes | 1 | 1 | test_tentative_then_final_at_twelve_confirmations |
| M10 | settlement.py | guard-removal | submit accepts a batch that is under dispute hold | yes | 1 | 2 | test_dispute_freezes_account_and_holds_batches, test_audit_chain_links_and_verify |
| M11 | settlement.py | state-machine | an orphaned chain transaction is treated as final instead of reverted | yes | 1 | 7 | test_reorg_reverts_tentative_batch_and_allows_resubmit, test_reorg_reincluded_tx_becomes_tentative_on_new_branch, test_reorg_reverts_final_batch_and_resubmission_recovers |
| M12 | settlement.py | integrity-check-removal | observe keeps applying state transitions while the block hash chain is broken | yes | 1 | 12 | test_parent_hash_tamper_blocks_finalization, test_repeated_observe_is_idempotent, test_reorg_reverts_tentative_batch_and_allows_resubmit |
| M13 | settlement.py | verification-removal | chain payload hash and commitment binding are no longer validated | yes | 1 | 1 | test_commitment_mismatch_blocks_finality_until_restored |
| M14 | settlement.py | repair-removal | reconcile reports a local state mismatch but no longer repairs it | yes | 1 | 4 | test_reconcile_repairs_local_state_from_chain, test_reconcile_detects_position_tampering_without_hiding_it, test_reconcile_reports_chain_integrity_without_repairing |
| M15 | settlement.py | report-stub | reconcile stops reporting imbalanced positions | yes | 1 | 2 | test_reconcile_detects_position_tampering_without_hiding_it, test_reconcile_reports_chain_integrity_without_repairing |
| M16 | audit.py | hash-chain-break | audit previous hash is pinned to GENESIS | yes | 1 | 2 | test_audit_chain_links_and_verify, test_audit_log_is_append_only_at_database_level |
| M17 | db.py | constraint-removal | append-only trigger for audit_log is not installed | yes | 1 | 1 | test_audit_log_is_append_only_at_database_level |
| M18 | audit.py | verification-stub | audit verify never flags a broken link | yes | 1 | 1 | test_audit_log_is_append_only_at_database_level |
| M19 | settlement.py | idempotency-removal | re-submitting an in-flight batch raises instead of returning the existing transaction | yes | 1 | 12 | test_submit_is_idempotent_and_allocates_sequential_nonces, test_tentative_then_final_at_twelve_confirmations, test_observe_before_inclusion_keeps_submitted |
| M20 | disputes.py | guard-removal | a second open dispute for the same account is accepted | yes | 1 | 3 | test_dispute_freezes_account_and_holds_batches, test_reconcile_repairs_local_state_from_chain, test_audit_chain_links_and_verify |

Last run summary lines:

- M01: 5 failed, 23 passed, 1 warning in 22.57s
- M02: 16 failed, 12 passed, 1 warning in 26.97s
- M03: 17 failed, 11 passed, 1 warning in 10.31s
- M04: 19 failed, 9 passed, 1 warning in 10.34s
- M05: 17 failed, 11 passed, 1 warning in 29.20s
- M06: 1 failed, 27 passed, 1 warning in 17.79s
- M07: 3 failed, 25 passed, 1 warning in 22.61s
- M08: 13 failed, 15 passed, 1 warning in 17.89s
- M09: 1 failed, 27 passed, 1 warning in 19.78s
- M10: 2 failed, 26 passed, 1 warning in 14.79s
- M11: 7 failed, 21 passed, 1 warning in 13.97s
- M12: 12 failed, 16 passed, 1 warning in 23.26s
- M13: 1 failed, 27 passed, 1 warning in 16.94s
- M14: 4 failed, 24 passed, 1 warning in 23.50s
- M15: 2 failed, 26 passed, 1 warning in 22.30s
- M16: 2 failed, 26 passed, 1 warning in 18.58s
- M17: 1 failed, 27 passed, 1 warning in 25.73s
- M18: 1 failed, 27 passed, 1 warning in 17.88s
- M19: 12 failed, 16 passed, 1 warning in 18.61s
- M20: 3 failed, 25 passed, 1 warning in 29.81s

