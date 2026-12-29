> Note: the trial database host and the synthetic development password were redacted in this version; the solver used a dedicated local PostgreSQL database named trial16932 on port 55432.

# SettleRail 盲测试做总结

## 结果

- 工作目录：`E:\AI接单\Clawhunt-5\trial\16932-blind`
- 最终实现：`attempt\settlerail`（由 `environment\settlerail` 复制后原地重写；未改 `environment\simchain`）
- Python：`E:\AI接单\tools\_tmp\venv16932\Scripts\python.exe`
- PostgreSQL：`postgresql://settlerail:<synthetic-password>@<trial-db-host>:55432/trial16932`
- `python -m compileall -q attempt\settlerail`：通过
- `python -m settlerail.seed`：通过，输出：
  `{'assets': 8, 'accounts': 300, 'journal_entries': 12000, 'postings': 26400, 'settled_seed_entries': 10, 'chain_blocks': 4320, 'chain_height': 4319}`
- 主端到端自测 `attempt\selftest.py`：全部通过（输出 `R1 OK`、`R2 OK`、`R6 OK`、`R3/R4 chain OK`、`R4 OK`、`R5 OK`、`ALL SELFTESTS PASSED`）。

## 自测命令

```powershell
$env:PYTHONPATH='E:\AI接单\Clawhunt-5\trial\16932-blind\attempt;E:\AI接单\Clawhunt-5\trial\16932-blind\environment'
$env:SETTLERAIL_DATABASE_URL='postgresql://settlerail:<synthetic-password>@<trial-db-host>:55432/trial16932'
& 'E:\AI接单\tools\_tmp\venv16932\Scripts\python.exe' -m compileall -q 'E:\AI接单\Clawhunt-5\trial\16932-blind\attempt\settlerail'
& 'E:\AI接单\tools\_tmp\venv16932\Scripts\python.exe' -m settlerail.seed
& 'E:\AI接单\tools\_tmp\venv16932\Scripts\python.exe' -u 'E:\AI接单\Clawhunt-5\trial\16932-blind\attempt\selftest.py'
```

## 实现要点

### R1 精确整数账本
- `money.parse_amount` 使用严格全匹配正则，只接受非零 canonical 整数字符串，绝对上限 `10^30`；拒绝 JSON 数字、浮点、科学计数、前导零、正号、空白、下划线等。
- 日记账校验至少两笔、逐笔非零、总和精确为零、资产存在、账户存在、账户无开放争议；全流程用 Python `int` / PostgreSQL `NUMERIC`，不经过 float。
- `external_ref` 幂等重放：比较 `(asset, description, multiset(postings))`，一致返回 200 + 原分录 + `created:false`，不一致 409。
- 余额按全部 8 个资产排序，缺失资产返回 `"0"`；`GET /journal/{id}` 与未知账户 404。

### R2 净额
- 首次按 `period_id` 对全部 `cycle_id IS NULL` 分录按资产/账户求净额，写入 `settlement_positions`（仅非零项、按 account_id 排序），生成 `bat-` 批次，并回填所有被净额分录的 `cycle_id`。
- 严格计算 `total_debit_minor`、`positions_sha256`、`commitment`；逐资产先校验净额和为 0，不平衡返回 409 `ledger_imbalanced` 且不落任何中间数据。
- 重复周期直接返回既有批次（`created:false`），不吸收后续新分录；无未分配分录返回 409。
- 批次含任一开放争议账户即 `on_hold=true`；`status` 对持有批次显示 `on_hold`，`chain_status` 保留真实链状态。

### R3 链提交、终局与重组
- 提交仅允许 `computed`/`reverted`；持有批次 409；已 `submitted/tentative/final` 且已有交易返回 200 既有交易，不分配新 nonce。
- 提交前重新校验 positions 非空、净额和为零、摘要等于 `positions_sha256`。
- 使用 `simchain.sim` 计算 `canonical_nonce + pending_count + 1`，检测 pending nonce 缺口（409 且不写链上交易）。
- 严格按字段生成 canonical payload、`payload_hash`、`txid`，插入 `chain_txs`；更新批次 `submitted`、attempt、nonce、confirmations=0、finalized_at=NULL，并写 `settlement.submitted`（含 anchor_parent_hash）。
- `observe` 每次从数据库重读链：先 `sim.verify_chain`，再按缺失/孤儿、pending、included 少于 12、included 至少 12 推导状态；校验 payload 与 batch/tx 的完整绑定。
- 12 确认才 `final`；invalid payload、on_hold 或链不完整均不进入 final；final 写入/更新 `settlement_confirmations` 且只在首次终结时写 `settlement.final`。
- 缺失/孤儿交易回退 `reverted`，清 confirmations/block/finalized 并删除确认行，写一次 `settlement.reverted`（带 previous_status）；返回 pending 保持 `submitted`；alt-branch 重新打包保持 tentative 且不写 reverted。
- 链损坏时只把待评估批次标 `chain_ok=false`，不做任何状态迁移。

### R4 争议与冻结
- 开放争议校验账户/理由/重复开放；持有所有含该账户的非 final 批次，返回 `held_batches`；写 `dispute.opened`。
- 冻结期间新 journal 含该账户过账返回 409。
- 释放时按批次重新从链推导：无交易 `computed`、pending `submitted`、included<12 `tentative`、included>=12 且 payload 有效且不再持有 `final`，同步 confirmations、确认表、finalized_at 和审计迁移。
- 共享批次通过查询该批次是否仍有其他开放争议账户保持 held；全部释放后才解冻。

### R5 对账
- 检测 `chain_integrity`、`positions_imbalanced`、`positions_digest_mismatch`、`commitment_mismatch`、`local_state_mismatch`。
- 链损坏时不修任何批次；位置/摘要被篡改时只报告、不改 positions、不对该批次做状态修复。
- 对可修复的本地状态偏差按链推导状态同步 confirmations、block、commitment_ok、确认表、finalized_at，并补发正常 settlement 审计；每次修复批次汇总写一条 `recon.repair`（含 count、batch_ids）。
- 修复后再次对账为 `ok:true`、无 discrepancy、无 repaired。

### R6 审计链
- `audit.append` 对 `audit_log` 加排他表锁，按上一行 hash 串接；首行 `prev_hash=GENESIS`，details 使用排序键紧凑 JSON，created_at 统一 UTC 微秒 `+00:00`。
- `audit.verify` 逐行重算 prev/hash，返回首个不一致 id；`audit.rows` 支持 limit 1..1000、offset。
- `init_schema` 现会安装 `audit_log_append_only` 触发器，对 UPDATE/DELETE 一律抛错；绕过触发器篡改后 verify 可检出。

## 已验证覆盖

- R1：非法金额/非零和/未知资产/未知账户、创建 201、外部引用幂等与冲突、余额排序与精确值、日记账查询。
- R2：周期校验、首次净额、重复周期不吸收新分录、批次摘要与 commitment 复算、无未分配分录 409。
- R3：提交与幂等、pending 1 确认 tentative、12 确认 final、确认表、重复 observe 不增审计、深层重组丢弃后 final→reverted、重新提交 attempt 递增与非 0 nonce、alt-branch 重打包不改状态且不写 reverted。
- R4：提交后开放争议、on_hold 拒提交、冻结 journal、重复争议、12 确认仍不 final、释放后立即 final、再次释放 409、释放后可过账。
- R5：本地 submitted 在链上已 final 时修复并写 recon.repair、二次对账幂等；删持仓只报告不修复；改链块报告 chain_integrity、observe 不迁移状态。
- R6：首行 GENESIS、触发器拒绝 UPDATE/DELETE、禁用触发器篡改后 verify 检出并返回 broken_at。

## 已知缺口与判断说明

- `attempt\edge_selftest.py` 已编写但在时间预算到达前未执行；它覆盖 nonce gap、payload 篡改、共享争议、净额不平衡和 10^30 边界等补充场景，因此这些补充场景尚未有本次运行结果佐证。
- `positions_imbalanced.detail.sum` 按全 API 金额契约返回 canonical 字符串；若隐藏测试期望 JSON 数字，存在类型不匹配风险。
- 幂等重放已存在且完全相同的 `external_ref` 会返回 200，即使相关账户当前已有开放争议；这是按 R1 幂等语义优先的实现选择。
- `observe` 对 held 批次返回的 `status` 为展示态 `on_hold`，数据库 raw status 和 `chain_status` 为 `tentative`；这是按 R2「held 时 status 为 on_hold」统一处理的判断。
- 审计 `verify` 的 `checked` 在发现坏行时计入该坏行（即检查过的行数）；正常情况等于总行数。
- 未运行 docker / docker compose，只使用给定临时 PostgreSQL；未访问 `delivery`、`trial\17196` 或任何参考实现。