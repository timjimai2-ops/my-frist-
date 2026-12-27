# Phase 9.1 · 正式 DuckDB 审计与兼容设计

2026-12-27，main 与 v0.8.0 均为 34474368bfdd7b3197c5d6cd0dcf24f807c44522。本页前两节为实测，后续均为提案，未执行任何迁移。

## 取证方法与实际规模

使用 backend/.venv 内 DuckDB 1.5.6 和 PyArrow 24.0.0。直接以 duckdb.connect(path, read_only=True) 读取 data/warehouse/gfi.duckdb，没有使用会建目录、建表、ALTER 的 [connect](../backend/app/services/data_warehouse/duckdb_manager.py)。文件 6,828,032 字节，审计前后 SHA256 为 `BBB0D25E797FC03C1CBB289CFBD792DAEDA741C341A9473981E6A7DD7732549D`。这是数据库文件指纹，与原 Parquet 的哈希用途不同。

| 市场 | 日线 | 唯一代码 | 交易日数 | 重复代码日期键 |
| --- | ---: | ---: | ---: | ---: |
| SH | 23,132 | 2,318 | 10 | 0 |
| SZ | 29,034 | 2,906 | 10 | 0 |
| BJ | 3,596 | 360 | 10 | 0 |
| 总计 | 55,762 | 5,584 | 10 | 0 |

均为 Financial-API、CNY、1d、none。上海日期 2026-12-14 至 25 日。实际覆盖 1、2、3、5、6、7、8、9、10 日的代码数分别为 4、1、1、1、1、2、2、8、5564。共 20 个不满十日，理论缺口 78。报告 completeness=0.9986031518624642，分母 5584×10。数据库没有完整证券资格证据。批次 committed，staged_rows=55762，version 与 downloaded_at 为空，operator_confirmed、local_hash_verified、unavailable 分别对应来源、本地完整性和官方校验。质量 partial，报告重复和异常均为 0。[原始批次证据](PRODUCTION_DATA_IMPORT_REPORT.md)。

复核 SQL 仅供只读连接执行。行数使用各实际表 COUNT(*)，不把目录估计行数作为结论。

```sql
SELECT table_name, sql, index_count FROM duckdb_tables() WHERE NOT internal;
SELECT table_name, constraint_type, constraint_column_names FROM duckdb_constraints();
SELECT table_name, index_name, sql FROM duckdb_indexes();
SELECT right(thscode,2), count(*), count(DISTINCT thscode), count(DISTINCT date_ms),
       count(*) - count(DISTINCT (thscode,date_ms))
FROM stock_daily_k GROUP BY 1;
```

## 五张实表

下表按物理列序列出。V 为 VARCHAR，I 为 BIGINT，D 为 DOUBLE，T 为 TIMESTAMPTZ，问号表示可空。五表均无外键，除注明的联合唯一约束外无其他独立 UNIQUE。duckdb_indexes() 为空，duckdb_tables().index_count 合计 6，与主键及唯一约束数对应。无残留 stage 表。

| 表、行数、索引数 | 实际列 | 主键及其他约束 |
| --- | --- | --- |
| stock_daily_k · 55762 · 1 | thscode V, currency V, interval V, adjusted V, date_ms I, open_price D, high_price D, low_price D, close_price D, volume D, turnover D, source V, ingested_at T, batch_id V | PK(thscode,date_ms)，CHECK 分别固定 CNY、1d、none。OHLC 合法性在服务层验证 |
| stock_adjustment_events · 0 · 1 | thscode V, ticker V, ex_date_ms I, dividend_per_share D?, per_share_bonus D?, allotment_ratio D?, allotment_price D?, currency V, batch_id V | PK(thscode,ex_date_ms)，CHECK CNY。事件数值列允许 NULL，导入器要求完整 |
| stock_universe · 0 · 1 | thscode V, ticker V?, stock_name V?, exchange V?, asset_type V?, updated_at T? | PK(thscode) |
| data_import_batches · 1 · 2 | batch_id V, dump_id V?, version V?, downloaded_at T?, row_count I?, ticker_count I?, checksum V?, import_status V?, staged_rows I? DEFAULT 0, imported_at T?, source_verification_status V?, file_integrity_status V?, official_checksum_status V?, quality_status V? | PK(batch_id)，UNIQUE(dump_id,version)，空版本仍须独立防重 |
| data_quality_reports · 1 · 1 | report_id V, dump_id V?, checked_at T?, completeness D?, duplicate_count I?, anomaly_count I?, status V?, report JSON? | PK(report_id)，当前发布逻辑使用批次号 |

## 十一项兼容决策

优先保留原表。新增对象按功能启用。下列引用先作为逻辑外键，在发布事务内用反连接检查孤儿并记录数量。主键本身承担唯一性，无其他唯一要求时不重复建索引。日线不能强制引用当前名录，历史退市或改码标的可能不在其中。

| 对象及动作 | 键、引用与唯一性 | 来源、更新时间及历史策略 |
| --- | --- | --- |
| stock_universe 现有，扩列 | 保持 thscode 主键，新增 batch_id 引用批次。ticker 和名称均不设唯一 | ticker list 完整快照后更新。增加 currency、四个 DATE 日期列、source_timestamp_ms、fetched_at、last_seen_at、batch_id。updated_at 表示本地变更。缺席仅记观测缺口 |
| stock_identity_history 新建 | PK(thscode,batch_id)，引用批次。无重叠的已核实业务区间由服务检查 | 代码表首见或属性改变才写版本。保留原十列、observed_at、可空 valid_from、valid_to、evidence_source。观测时间不推定业务生效日，历史更名或代码复用必须另有证据 |
| stock_daily_k 现有，原样保留 | PK(thscode,date_ms)，batch_id 引用导入批次 | 全量首次补缺，收盘后十日滚动。保留 ingested_at 与原值。修订须有旧版文件、差异清单及批准批次，历史重现依靠不可变来源版本 |
| stock_adjustment_events 现有，保留 | PK(thscode,ex_date_ms)，batch_id 引用批次 | 导出文件更新后核对。相同日不同事件先隔离，原文件按版本归档。若真实存在独立多事件且有可靠事件编号，再迁移主键 |
| stock_adjustment_factors 暂不建 | 验证后先用派生视图。需缓存时 PK(thscode,ex_date_ms,calc_version)，引用事件键、行情及事件批次 | 每事件一个等比系数，calc_version 绑定算法、源版本和输入哈希。输入变化重算受影响证券。查询时按锚点累乘，避免存两套复权日线 |
| industry_catalog 新逻辑视图 | 共享板块目录中过滤 industry，继承目录唯一键，引用批次 | 按授权更新目录。保留 provider、分类标准、层级和版本。不能把同花顺行业当作申万或中信 |
| concept_catalog 新逻辑视图 | 同目录过滤 cn_concept，继承目录键，不按名称去重 | 目录刷新按批新增版本。更名保留旧版本，地域与特色用各自类型 |
| stock_industry_membership 新逻辑视图 | 共享关系过滤 industry，继承关系键，引用目录版本和批次 | 当前成分或反查完整成功后记录观测。未经确认不限制每股只能有一个行业 |
| stock_concept_membership 新逻辑视图 | 同关系过滤 cn_concept，允许多对多，继承关系键 | 每次成功观测记批次。空列表、查询失败和已确认退出分别处理 |
| data_import_batches 现有，复用 | 原 PK/UNIQUE。新文件另按 dump_id 与内容散列检查重放。版本同而哈希不同阻断 | 每次导入建立批次，分块同步进度。新来源建议加 source_timestamp_ms、schema_hash、file_size、parent_batch_id 自引用。禁止用下载时间伪造官方版本 |
| data_quality_reports 现有，复用 | 保留 report_id=批次号的一对一发布约定，逻辑引用批次 | 每批成功写一份 JSON，含规则版本、分母、异常分类和差异。失败诊断写入隔离工作区，不能写作成功报告 |

共享物理结构仅在板块功能启动时引入。sector_catalog 的键为 (provider,standard,kind,sector_code,catalog_batch_id)，列包括名称、层级及来源时间。sector_membership 的键为 (observation_batch_id,provider,standard,kind,sector_code,thscode)，另存 catalog_batch_id 引用完整目录键、observed_at、可空有效区间和证据类型。目录按批存版本，关系仅按去重边存一次。按批报告登记成功查询范围与空组，避免将未查询当作退出。正查和反查用于对账，不复制为两份关系。业务区间使用左闭右开，仅在端点含义核实后转换。历史查询还需约束当时可获得时间，禁止将最新关系向过去扩展。

## 迁移顺序与验收

1. 先按[历史方案](PHASE9_HISTORICAL_DATA_PLAN.md)冻结写入、备份和验证工作副本。Git 标签不包含数据。保存原五表 schema、完整批次、质量报告及行数基线。
2. [导入器](../backend/app/services/data_warehouse/import_service.py)发布日线和事件依赖 SELECT * 的列序，质量报告依赖整行位置，测试亦存在位置 INSERT。变更表结构前先改为显式列映射，完成旧库和新库兼容测试。禁止仅追加列就直接复用位置写入。
3. 第一批迁移只扩展证券资料并建变更历史。新列先可空，禁止用今天的时间、名称或状态填补过去。旧库重复迁移应无变化。逐列比对迁移前后五表原字段，两个方向 EXCEPT ALL 均为空才通过。
4. 代码表必须整批通过才能切换，历史日线无名录匹配仍可按代码读取。按数据来源单独统计缺配、同名、多码和身份冲突。后续再启用事件计算和共享板块对象，暂不引入其他存储系统。
5. 每轮跨连接重开验证主键、批次、报告、沪深京样本和旧 API。校验失败只保留诊断并回退工作副本，禁止在正式库试错。
