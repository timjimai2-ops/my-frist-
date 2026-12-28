# 本地文件导入操作

在 gfi-terminal/backend 使用 .venv 的 Python 3.12。已安装 DuckDB 1.5.6 和 PyArrow 24.0.0。模块不导入后端密钥配置，不接收下载链接，不发送网络请求。

## 命令

以下文件路径为目录约定，需先有真实授权文件。Phase 9.3.1 起，init 和 import 必须显式指定独立工作库。init 示例用于空库演练，历史合并应先用经过验证的备份恢复出工作副本，见[安全流程](PHASE9_3_1_IMPORT_SAFETY.md)。

```powershell
.venv/Scripts/python.exe -m app.services.data_warehouse init --work-db ../data/warehouse/work.duckdb
.venv/Scripts/python.exe -m app.services.data_warehouse inspect ../data/inbox/recent/version/data.parquet
.venv/Scripts/python.exe -m app.services.data_warehouse import ../data/inbox/recent/version/manifest.json --work-db ../data/warehouse/work.duckdb
```

inspect 仅核对 Parquet 页脚的列名、物理类型、行数及文件字节数，不表示内容和来源通过校验。不要把签名地址、Cookie 或请求头写入文件名、清单或命令行。

## 人工确认的近十交易日文件

仅在操作人明确确认来源并提供事先核对的本地 SHA256 时，使用 import_confirmed_recent。此路径接收本地文件、预期摘要、记录数、证券数及交易日历。以单个事务分批写入，只允许新增主键，拒绝重复文件和冲突键。来源与校验等级分别入库。本地清单是审计记录，不作为供应商清单传给常规命令。见[首次正式导入报告](PRODUCTION_DATA_IMPORT_REPORT.md)。

## 常规清单导入条件

1. 使用可信清单。GFI 要求 dump_id、version、正整数 row_count 与 ticker_count、sha256、相对路径 file_name 或 compact_file.path。优先当前文件，相对清单目录的上一级解析。拒绝目录穿越、绝对路径、未知来源类型及已声明的失败标的。仅有 compact_file 时仍须根级散列值与该文件匹配。
2. 比对原始文件 SHA256，核对 Parquet 列及行数。每批最多 65536 行，跳过已完成行组并切过断点，行数和暂存数据同事务提交。重新运行同一命令可续导。已提交版本重复执行返回原报告，版本相同但散列改变时拒绝。
3. 发布前再次验证文件散列。校验代码、币种、日期、价格区间、数值、量额、事件和清单中的日期范围。读取到的唯一证券数必须符合清单。相同键且全行相同只保留一次，同键不同值整批阻断。
4. 通过后以单一事务发布，失败自动回滚，保留 staging 与 staged_rows。可重试错误修复后再续导。跨文件同键同值保留旧批次，同键异值阻断并记录。blocked 任务不可直接续导。不可恢复的无效版本需隔离，禁止直接改写校验值。无自动清理失败批次任务。
5. 使用 data_quality_reports.report 查看完整诊断。提交只表示文件内部通过规则，市场覆盖始终保守标记 partial。时间未知不填补。导入前务必保留可恢复备份。

## 验收

第六阶段当时有 47 项离线测试通过，其中 17 项仓库测试。测试生成的 Parquet 只写入临时目录。包括列类型与结构、清单、SHA256、去重冲突、增量覆盖、按行组续导、跨连接恢复、事务写入后回滚、DuckDB 查询、事件、公开公告参考价、日期缺口及人工确认导入保护。十年文件实际吞吐和磁盘峰值尚未验证。
