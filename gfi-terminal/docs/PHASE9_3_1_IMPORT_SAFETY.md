# Phase 9.3.1 · 历史行情导入安全

2026-12-27。基线采用用户提供的 v0.9.2，按要求未执行 Git 操作。仅针对离线本地文件和独立工作库，未下载十年行情，未对正式库做迁移或切换。

## 风险与边界

原 import_service.publish 对十年行情使用 OR IGNORE，会隐藏同键不同值。十日增量和事件使用 OR REPLACE，可能丢失旧值、原始来源和批次。两条路径都已移除。stock_catalog 中的 OR REPLACE 只作用于证券主数据，未改动。原 incremental_sync.check_window 仍负责最近窗口、缺口、日期及覆盖率，不决定覆盖权限。

duckdb_manager.connect 现在要求传入工作库路径。命令行 init、import 需要 --work-db。拒绝正式库、指向正式库的路径或硬链接、正式备份目录及 .bak、.wal。导入也检查当前连接。inspect 仍仅查文件。正式库只允许作为本阶段备份的只读来源。原 import_confirmed_recent 仍用于人工确认的小文件，单事务且拒绝已有键和重复文件，无续传。大文件走 import_dump。

## 输入与合并

清单仍由 parquet_reader.resolve 检查本地路径、类型、版本、行数、Schema 和 SHA256。仅支持现有同花顺导出格式，未声明 source 时沿用 Financial-API 约定。清单显式声明其他来源时拒绝。哈希只证明内容一致，无法认证供应商。

日线使用 (thscode, date_ms)，事件使用 (thscode, ex_date_ms)。validation_service 核对币种、周期、复权、价格区间、量额、事件和清单计数。整数、十进制数转 DOUBLE 再转回原类型发生变化时拒绝。源内全行相同计入 duplicate_count 并去重，源内同键不同值一律阻断并归档各版本。

跨文件用 IS DISTINCT FROM 逐列比较 OHLC、量、额、币种、周期、复权及日线来源。事件逐字段比较，来源通过批次回溯。相同键同值保留最初批次和时间。结果区分 identical_count、inserted_count、conflict_count、replaced_count 和实际 written_count。文件合格仍标 partial，不推断缺失原因。

| 策略 | 新键 | 已有同值 | 已有异值 |
| --- | --- | --- | --- |
| reject_conflicts（默认） | 新增 | 保留 | 整批拒绝 |
| insert_only | 新增 | 整批拒绝 | 整批拒绝 |
| verify_existing | 整批拒绝 | 只核验 | 整批拒绝 |
| explicit_replace | 新增 | 保留 | 仅凭显式策略和非空 approval 审核编号修订 |

整批拒绝时所有业务写入均为零。审核编号限 1 至 100 个字母、数字、下划线、点或连字符。授权针对本次整个文件，须人工核对每个差异。CLI 不提供覆盖参数。该编号为操作人提供的审计依据，尚未接入身份认证或审批系统。

## 事务与恢复点

- 工作库新增 import_jobs、import_chunks、import_conflicts。import_id 复用 data_import_batches.batch_id。任务含 source_file_hash、file_size、policy、approval、processed_rows、committed_rows、current_batch、last_position、conflict_count、failure_reason 和 status。
- PyArrow 按行组流式读取，batch_size 范围 1 至 65,536，默认 65,536。每批暂存、行偏移、批号及统计同事务提交。elapsed_ms 计读取及暂存处理，不含最终提交刷盘和发布。rows_read、rows_staged 是批内行数，conflicts 是当批相对旧库的冲突行数。源内冲突跨批汇总，任务最终按冲突键计数。committed_rows 仅指已发布的业务写入量。
- 进程中断后使用同一工作库、清单和策略重跑。核对散列、字节数、版本、证券数、审批和偏移，跳过已完成行组，切片续读。发布前再次验哈希。恢复任务通过 EXCEPT ALL 和总行数核对整个暂存集与源文件。已提交的同一任务直接返回原报告。旧版无任务元数据的同版本导入拒绝自动续传。
- 发布事务内先比较，再仅插入缺失键。显式修订先归档包含旧来源与批次的完整行，逐键匹配旧值后移除获批行，再写新值，核对所有源键及写入数。质量报告、任务状态和暂存表清理同事务完成。异常回滚，另记 failed 和失败原因。进程被强杀时可能保留 staging，从最后已提交批次恢复。
- 冲突拒绝保留 blocked、差异字段、键、旧行、新行及决策，保留 staging 供复核，不产生成功报告。核查后从原备份建立另一工作副本，按批准策略重新导入。不要改写失败任务或伪造新的文件版本。

```sql
SELECT import_id, status, current_batch, last_position, committed_rows,
       conflict_count, failure_reason FROM import_jobs;
SELECT * FROM import_chunks ORDER BY import_id, batch_no;
SELECT import_id, thscode, day_ms, fields, decision FROM import_conflicts;
```

## 备份、试切换和回退

1. 停止写入，关闭数据库连接，确认无残留 WAL。调用 recovery.backup_database(source, directory)，独占新建随机名 .duckdb.bak 和同名 .json 元数据。记录 UTC 时间、大小、SHA256 和各表计数。复制后刷盘、只读重开并再次验证源文件。
2. 调用 restore_copy(backup, destination) 恢复到不存在的临时路径，核对散列、大小、所有表行数。保留独立备份和元数据。用 connect(work) 打开另一工作副本，执行 import_dump，关闭连接。
3. 演练时使用与原备份一致的独立测试目标。replace_verified(target, work, backup, manifest) 每次只接收一个新批次。要求同目录不同文件。只读重开，核验完整旧行、合法修订、每个源键、并集计数、批次及原有其他表。切换前再次核验工作库、备份和目标。用 os.replace 原子替换，禁止先删除目标。
4. 替换调用失败时旧库仍在。替换后重新打开并复核，如失败且文件仍为已验证新版本，保存异常副本，用备份另建恢复文件，再原子恢复并重开。若存在新写入、异常 WAL、备份损坏或文件锁，停止自动恢复，隔离现场并人工对账。维护窗口须保证独占，路径及散列检查不能消除最后校验到重命名之间的并发竞争。

## 实测

使用后端虚拟环境、本地临时目录和模拟上游。关闭真实配置文件加载，限制外部网络，保留 Windows asyncio 所需的本机回环。首次完全禁用 socket 时回环初始化失败，调整测试隔离配置后完整重跑。

- 旧逻辑在临时库复现默认覆盖。原 82 个用例全部保留，其中 test_increment 改用显式批准来验证原有修订结果。新增 23 项，包括默认拒绝、同值重放、不同来源、量额与 OHLC、精度、事件、回滚、子进程强制退出、同长度暂存内容变化、文件哈希和策略变化、备份损坏、目标变化、原子替换及切换后恢复。最终 unittest discover 105/105 通过，17.057 秒。compileall 使用临时缓存，应用 49、脚本 1、测试 7 个文件通过。
- 独立空库合成测试使用 4,096 个测试代码、48 个日期，共 196,608 行。三批各读写暂存 65,536 行，冲突均为零，分批耗时约 132.93、50.24、51.81 毫秒。一次 import_dump 共 0.918 秒，发布 196,608 行。仅验证流式路径，未测十年文件的吞吐、内存、磁盘峰值及大规模重叠。
- 正式库 data/warehouse/gfi.duckdb 只读核验。开发前后与临时恢复文件 SHA256 均为 `555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121`。真实文件备份并恢复到独立临时路径，重开成功。在恢复副本上初始化新表后日线和名录数量仍相同。演练使用的临时副本和临时备份已随测试目录清理，未建立长期生产备份。

| 表 | 开发前 | 临时恢复重开 | 开发后 |
| --- | ---: | ---: | ---: |
| stock_daily_k | 55,762 | 55,762 | 55,762 |
| stock_universe | 5,589 | 5,589 | 5,589 |
| stock_identity_history | 5,589 | 5,589 | 5,589 |
| stock_adjustment_events | 0 | 0 | 0 |
| data_import_batches | 2 | 2 | 2 |
| data_quality_reports | 2 | 2 | 2 |

## 未解决事项

正式库替换仍由路径保护禁止。未来上线需另行批准，先做长期备份、恢复演练、磁盘余量与维护窗口核验。大规模 DISTINCT、连接及断点复查可能占用较多 DuckDB 临时空间。未模拟整机断电、磁盘耗尽或并发写入竞态。十年文件的真实重叠范围、证券资格、交易日历完整性和来源真实性仍需独立核实。
