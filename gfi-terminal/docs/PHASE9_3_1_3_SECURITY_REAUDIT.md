# GFI Phase 9.3.1.3 数据导入安全独立复审

2026-12-28 · v0.9.2 基线上的本地整改工作区

**不通过。继续暂停十年行情扩容，不建议进入 Phase 9.3.2。** 本次按根因归并为 1 项有条件的 P0、4 项 P1。旧问题中，数值精度在本次范围内通过，另外五项仍有未关闭的风险。实际数据丢失复现仅发生在隔离测试库。

## 证据来源与方法

阅读项目 AGENTS.md、PHASE9_3_1_IMPORT_SAFETY.md、PHASE9_3_1_1_SECURITY_AUDIT.md、PHASE9_3_1_2_REMEDIATION.md。逐项核对 backend/app/services/data_warehouse/、CLI、API 读路径、证券目录写入、建表与迁移 DDL，以及 tests/ 相关用例。未发现单独的 SQL 迁移脚本。下文模块路径均相对该仓库服务目录，代码行号对应本次工作区。

- 后端虚拟环境运行 unittest discover，**135/135 通过，0 跳过，37.326 秒**。测试进程禁用真实环境文件，外网连接被拦截，模拟 429 属测试场景。
- 额外审计脚本只在内存运行，复用 bar、dump 建立合成 Parquet。每组使用 TemporaryDirectory、真实 DuckDB 和独立文件。未改变仓库测试或断言。常规基线为 1 行旧行情、1 个显式索引和空证券名录，工作库新增 1 行并重叠 1 行，正常发布后共 2 行。结果中的 0、1、2 均为测试库记录数。
- 实测包括独立 Windows 进程、文件句柄、真实重命名、写入提交、父进程强制终止、恢复重开、链接创建、临时数据及元数据变更。模拟包括故障时点钩子、磁盘写满异常、重开异常、终端输入和日志损坏。未将注入错误等同于真实磁盘损坏或物理断电。

## 原问题、实现与测试对应

| 原问题 | 关键实现 | 现有回归测试示例 | 独立判定 |
|---|---|---|---|
| P0-01 并发丢失 | maintenance.py 43–末尾，recovery.py 233 起，duckdb_manager.py 89 起 | test_native_and_managed_writers、test_locked_by_other_process、test_changed_target | 常规写入被阻断，有替换权限的并发发布仍可丢数据。见 A |
| P1-01 结构契约 | schema_manifest.py 11–末尾，duckdb_manager.py DDL | test_schema_drift、test_no_constraints、test_dropped_index、test_version_mismatch | 核心结构检查通过，范围和契约独立性未通过。见 B |
| P1-02 暂存对账 | import_service.py 118–259、parquet_reader.py 90 起、recovery.py 98 起 | test_first_stage、test_tampered_stage、test_candidate_chunk_digest、test_sealed_inputs | 业务字段对账通过，任务和批次不能完整互证。见 C |
| P1-03 数值精度 | parquet_reader.checked_digest、validation_service.validate、import_confirmed_recent | test_operator_precision、test_decimal_and_integer、test_lossy_integer | 本轮双入口边界样本通过 |
| P1-04 修订授权 | revision.py 11–末尾、import_service.py 46–117、recovery.py 98 起 | test_human_must_confirm_digest、test_reuse_and_binding、test_archive_failure、test_expired_approval_and_source_change | 摘要绑定有效，不能独立证明人工批准或归属。见 D |
| P1-05 切换恢复 | recovery.py 177 起、maintenance.py 33–64 | test_pending_crash、test_disk_full_after_swap、test_recovery_required、test_journal_full_during_recovery | 正常日志路径通过，人为丢失或矛盾日志仍会放行。见 E |

## A · P0 有目录替换权限的并发发布者可使提交丢失

**原常规写入复现已受控。** API 的 analytics.py、analytics_utils.py、stock_search_service.py 使用只读连接。CLI 使用 connect，stock_catalog.sync_copy 使用 Writer，增量窗口只读，日线和事件发布要求 Writer。Writer 持共享租约，replace_verified 和 recover_pending 使用目录排他租约。静态跟踪确认最终目标校验、安装、重开、复核和 COMMITTED 均位于排他区间。

在原生安装前后分别启动第二个进程。争抢维护锁、托管写入均报 PermissionError，直接 duckdb.connect 写入报 IOException。持有目标读句柄时切换被拒并回退。目标在维护前已新增一条证券时，摘要不符阻断发布，记录保留。

**独立反例。** 在临时目录另建一份旧库副本，提交一条新证券并关闭。将受控调度点放在 recovery.py 269 的最后复核和 270 的安装之间。独立子进程使用未持有目录锁的底层文件替换原语，将这份已提交版本安装到测试目标。子进程退出码 0，目标名录实读为 1。外层恢复执行后返回成功并记 COMMITTED，目标名录变为 0，切换前备份也是 0。该记录无法从两者找回。

freeze 的共享模式允许 DELETE 以便重命名。句柄跟随文件对象，无法独占目录中的文件名。maintenance.install 自身没有租约或受保护目标断言。当前正常调用点位于锁内，但同权限的另一个进程可独立替换。该反例要求文件替换权限，普通 SQL 写入没有穿过冻结句柄。未在正式路径测试。

另在真实回退失败产生 RECOVERY_REQUIRED 后，应用维护和托管写入被阻止，非托管 DuckDB 进程在原租约释放后仍能提交证券记录。后续恢复识别摘要变化并保持封锁，没有覆盖新记录。

**放行条件**

专用发布身份独占目录的创建、删除和重命名权限，其他服务和作业只获得所需权限。收口底层安装入口，在维护窗口停写、排空连接、禁止外部发布、重启前检查未结事务。以真实部署身份实测竞争发布者被拒绝。当前仅验证本机共享目录，未证明生产 ACL、服务停写和重启顺序可强制执行。不能用再算一次哈希替代排他控制。

## B · P1 结构契约范围不足且缓存可变

每次只改变工作副本中的一个条件再调用 replace_verified。缺表、缺字段、字段类型变化、去除主键、去除独立 UNIQUE、删除显式索引、删除 CHECK、版本行缺失、新增 main 视图均被拒绝，旧库仍为 1 行。额外 Schema 及其中的表、main 中额外的序列、宏分别被接受并发布为 2 行。

snapshot 显式筛选 main，仅枚举列、约束和索引。contract 使用同一份运行时 DDL，并缓存可变字典。仅在一次性审计进程中改变返回的缓存列表，使 ticker 预期类型变为 INTEGER，再提交同样变化的候选库，切换成功。未改源码，已清空该进程缓存。此例需进程内对象修改能力。建议版本化、只读、独立审核契约，对未声明的 Schema 和对象类型默认拒绝，并把索引要求与基线实际状态分别校验。

## C · P1 业务对账与进度、报告校验不一致

独立矩阵共 14 类变更 × 3 个时点。首次导入在暂存完成后注入，续传先模拟发布异常再改变持久化数据，最终阶段在关闭工作库前改候选库并实际尝试切换。

| 修改项 | 首次 | 恢复 | 最终切换 |
|---|---|---|---|
| 开、高、低、收分别改动，量、额分别改动 | 拒绝 | 拒绝 | 拒绝 |
| 代码、日期、删行、增行 | 拒绝 | 拒绝 | 拒绝 |
| 交换批号，或同名不同内容 Parquet | 拒绝 | 拒绝 | 拒绝 |
| processed_rows 改 0 且 current_batch 改 75 | 接受 | 接受 | 接受 |
| last_position 改 0 | 接受 | 拒绝 | 拒绝 |

另将候选批次 staged_rows、row_count、ticker_count 改为 0、999、123，或单独将新质量报告改为空对象，两组均进入 COMMITTED。实际业务数据仍为 2 行，未观察到价格错误或重复发布，但错误批次及空报告已随库发布。建议在恢复、提交和切换三处复用同一校验，强制批号连续，读取和写入总和、最后位置、当前批号、原始行数、证券数、唯一键数、冲突数、变更行数及质量报告互相一致。

## 数值精度专项

同一批两行样本分走常规清单与人工确认入口。成交量 2^53−1、2^53、2^53+2、Decimal 0.125 和整数 0 均接受，读回值精确。2^53+1、2^63−1、Decimal 0.100000000000000000、NULL、NaN、正负无穷、39 位十进制整数均在两个入口被拒。10^400 构造为 Arrow float64 时即报 ArrowInvalid，未进入 DuckDB。没有发现使用容差掩盖的整数舍入。已在上游转为浮点而失去的精度无法从文件中还原。

## D · P1 审批绑定不能证明人工身份，归属可变更

无效编号、非交互输入、同库重复使用编号、变更源或目标摘要、修改冲突字段或旧行、过期记录均拒绝。给临时归档表添加唯一性冲突后实际触发 ConstraintException，旧价仍为 10，授权行数为 0。相同文件内容、目标和冲突集的校验有效。

使用测试替身模拟终端及自动回答，由真实 authorize、confirm 和 verify 完成流程，无人确认时工作库测试价格仍能从 10 变为 11。此项模拟有进程内控制权，未证明普通无终端 CLI 可以修订。另在已授权的临时工作库仅修改 operator_name 与 reason 为其他非空值，verify 及最终切换均通过。审批编号唯一性限当前数据库，尚无跨副本的一次性消费凭证。

TTY 检测和回显摘要证明协议被完成，不能证明操作者身份。审批依赖本机登录环境与同一可写数据库，任意本地 JSON 也不能作为可信审批。建议隔离审批和执行身份，用独立受控的审批服务或签名记录绑定操作人、原因、有效期、批次、三个摘要和唯一消费标识，并在部署侧独立验证消费。未落实前禁用正式显式修订。

## E · P1 恢复日志缺失或终态矛盾时默认放行

maintenance.state 在找不到日志时返回 None。gate 仅拒绝存在且未结束的记录，recover_pending 遇到无记录或终态立即返回。独立复现先让子进程真正安装新库并写完 NEW_DATABASE_INSTALLED，再由父进程强制结束。分别将临时日志移离约定路径，或只把 state 改成 COMMITTED 而保留未完成历史。两组恢复均返回成功，托管连接均实际提交了新证券记录，重开计数为 1。目标没有经过原流程的重开验收。

语法错误的日志抛 JSONDecodeError 并阻止写入，目标文件名不匹配抛 ValueError 并保持封锁，未统一标记 RECOVERY_REQUIRED。损坏预制旧库且目标已经换新时，恢复进入 RECOVERY_REQUIRED，托管写入被阻止。已有不可变备份仍可作为人工处置依据，未观察到程序擅自选择损坏旧库。

建议用独立持久化的库身份、切换代次和已验收标记区分首次安装与日志丢失。启动时验证状态转换历史、当前文件身份和最终验收证据。缺失、矛盾或解析失败时，先隔离并阻止读写服务启用，人工确认可信版本后再恢复。正常业务写入后的新版本不能简单按切换时摘要强制回滚。

### 生命周期故障矩阵

每一阶段都由父进程等待子进程记录该状态的信号，再强制终止子进程。另在状态写入前分别注入四类错误，共 28 个组合。磁盘为 ENOSPC 异常，重命名为日志原子发布调用拒绝，重开为 DuckDB 打开异常，摘要为真实文件与故意错误的预期 SHA256 比较。各项是独立执行，注入点位于状态边界。

| 状态 | 写完日志后杀进程，再恢复 | 该状态写入前分别注入四类故障 |
|---|---|---|
| PREPARED | 回退，1 行 | 四组均保留原库，无新日志 |
| BACKUP_VERIFIED | 回退，1 行 | 四组均回退 |
| OLD_DATABASE_PRESERVED | 回退，1 行 | 四组均回退 |
| SWAP_STARTED | 回退，1 行 | 四组均回退 |
| NEW_DATABASE_INSTALLED | 回退，1 行 | 四组均回退 |
| NEW_DATABASE_VERIFIED | 回退，1 行 | 四组均回退 |
| COMMITTED | 保留新库，2 行 | 四组均回退 |

- 28 组故障结束时目标 SHA256 均与旧备份一致。另对实际目标重命名做读句柄占用测试，并让回退重命名失败以确认 RECOVERY_REQUIRED。没有把日志重命名异常等同于数据文件交换中途断电。
- 另在子进程内部硬退出，覆盖回退开始、回退完成及重复恢复。恢复中再次终止后，重复执行得到同一可信版本。两次子进程没有返回预设退出码，出现 Windows 0xC0000005，未确定原因，未计作成功。随后独立使用父进程终止方式跑完表中全部七个状态，均确认到达指定状态。
- 对七个状态分别复制当时实际文件与日志进行 6 类离线回放，包含正常、损坏已存在的预制恢复文件、日志缺失、终态矛盾、无效 JSON 和目标指纹变化。尚未创建恢复文件的前两态不适用旧文件损坏。未提交阶段发现未知目标摘要会进入 RECOVERY_REQUIRED。COMMITTED 时改变目标摘要后恢复函数直接返回，没有独立复验。日志在已安装但未验收阶段丢失或被误标终态的风险见上。

## Windows 路径与未验范围

临时模拟正式路径验证了普通文件符号链接、硬链接、目录联接、相对路径、含 .. 的路径、大小写差异。真实符号链接带 Reparse Point 属性，目录联接经系统确认。系统返回的短路径形式也被拒绝，未确认该文件系统一定分配了不同的 8.3 名称。未穷尽 NTFS 重解析类型、并发目录改名及远程卷语义。路径试验没有指向生产文件。

未验证物理断电、磁盘控制器缓存损失、真实卷耗尽、文件系统硬件故障、十年文件资源峰值、生产身份权限及维护窗口编排。没有获取真实金融数据或读取凭据。Windows 本机实验不能替代生产部署验收。

## 正式数据库完整性

仅用 duckdb.connect(..., read_only=True) 检查 data/warehouse/gfi.duckdb。审计前、审计后及关闭后复算的 SHA256 相同，并与给定基线匹配。

`555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121`

| 表 | 审计前 | 审计后 |
|---|---:|---:|
| stock_daily_k | 55,762 | 55,762 |
| stock_universe | 5,589 | 5,589 |
| stock_identity_history | 5,589 | 5,589 |
| stock_adjustment_events | 0 | 0 |
| data_import_batches | 2 | 2 |
| data_quality_reports | 2 | 2 |

日线唯一业务键数 55,762，时间戳范围 1797177600000 至 1798128000000，全行 bit_xor(hash(k)) 前后均为 2916351310660246382。

**放行要求**

关闭 A 至 E，固化独立反例，复测故障、恢复和实际部署权限。在证据齐全前保持扩容暂停。此次仅新增本报告，未修改业务代码和测试，未执行 Git 操作。
