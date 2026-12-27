# A 股历史行情仓库

[DuckDB 初始化与建表 SQL](../backend/app/services/data_warehouse/duckdb_manager.py)创建本地 data/warehouse/gfi.duckdb。正式库与测试临时库隔离，Git 忽略仓库、导入目录和 Parquet。数据路径遵循 gfi-terminal 根目录。[首次正式入库](PRODUCTION_DATA_IMPORT_REPORT.md)保留 55,762 条原始日 K。

## 表与数据粒度

| 表 | 主键与字段 | 数据约束 |
| --- | --- | --- |
| stock_daily_k | thscode + date_ms；currency、interval、adjusted、open_price、high_price、low_price、close_price、volume、turnover；本地 source、ingested_at、batch_id | 每证券每日一条，原始 CNY、1d、none，成交量为股，成交额为元 |
| stock_adjustment_events | thscode + ex_date_ms；ticker、dividend_per_share、per_share_bonus、allotment_ratio、allotment_price、currency；本地 batch_id | 每股税前现金、送股比例、配股比例、配股价，保留事件而非价格 |
| stock_universe | thscode；ticker、stock_name、exchange、asset_type、updated_at | 预留给授权代码表。日 K 无名称和上市状态，不反推证券资格 |
| data_import_batches | batch_id、dump_id、version、downloaded_at、imported_at、row_count、ticker_count、checksum、import_status、staged_rows、source_verification_status、file_integrity_status、official_checksum_status、quality_status | 未知版本及下载时间为空。人工确认路径另按文件散列拦截重放 |
| data_quality_reports | report_id 对应 batch_id；dump_id、checked_at、completeness、duplicate_count、anomaly_count、status、report | 保存已提交批次的 JSON 诊断及逐代码增量覆盖。阻断性异常抛错且不写成功报告 |

按官方文档，标识符为字符串，两个日期均为上海零点 Unix 毫秒 long。价格、量、金额和比例为 number。PyArrow 验证文本、int64 与数值类型后，DuckDB 使用 VARCHAR、BIGINT 和 DOUBLE。DOUBLE 不保证十进制逐位无损，精确核对应保留校验过的原始文件。最近十日文件的实际类型见[文件验证](REAL_PARQUET_VALIDATION.md)。遇到未知列、缺列或不支持类型即停止。

## 数据生命周期

按授权由用户将本地文件放在 data/inbox 下。PyArrow 按行组切成记录批，DuckDB 在每批事务中同时写入 stage_<批次号> 和进度。最终事务完成全文件校验、合并、报告与暂存清理。失败后正式表保持上次状态，暂存表供恢复。通过正式表查询，不应把暂存表视为已验证行情。

本阶段采用单写入进程。十年回填只补空键，近期版本按键替换，事件文件同键更新。没有将全量文件缺少的旧事件视为撤销。历史修订、撤销事件、备份与多版本重建仍需明确授权和更正规则。流式读取限制 Python 内存；DuckDB 去重、索引、事务、暂存及溢写仍消耗本地资源，未做十年文件容量实测。
