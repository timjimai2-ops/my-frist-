# GFI 第六阶段第三部分 · 首次正式入库

2026-12-27 17:32:49.193424（北京时间）提交日 K 批次。导入状态为 `committed`，质量状态为 `partial`。正式库已关闭并以只读方式重新打开，逐行核对全部 11 个原始字段，双向差异均为 0。

## 批次与来源

| 项目 | 实际值 |
| --- | --- |
| 本地文件 | `a_share_daily_k_1d_none_10d_20261227.parquet`，1,049,461 字节。原文件位于本机下载目录，复现时可放在仓库相对目录 `gfi-terminal/data/inbox/` |
| 来源 | 用户确认从同花顺官方 Market Dumps 页面下载 |
| batch_id | `5da45b05ea7b40648a133eb1b455dfec` |
| dump_id | `a_share_daily_k_1d_none_10d`，按已核验的文件类型归类 |
| version、downloaded_at | 均为 NULL。文件名日期和文件修改时间不足以证明官方版本或准确下载时间 |
| 来源认证 | `operator_confirmed` |
| 文件完整性 | `local_hash_verified` |
| 官方校验 | `unavailable`，未提供可验证的官方清单或散列值 |
| 文件 SHA256 | `c90a67e79dc327a1e5998e15b41e853ec8daecfb2a98d3b38cfda5e671d3b6a8` |
| Schema SHA256 | `6c5ad109652b87ec4ebb7105af6c8906cd40af4f8b2c8ec26091d3605a24bd5a` |

文件指纹在导入前、事务内及重开后与[上一阶段本地记录](REAL_PARQUET_VALIDATION.md)和操作人提供值一致。它只证明文件内容与已核对的本地文件一致，不能证明官方真实性。Schema 指纹基于 PyArrow 去除元数据后序列化的 Arrow Schema。批次和质量表共同保留审计信息。

## 本地文件和恢复点

- [正式数据库](../data/warehouse/gfi.duckdb)
- [导入前新备份](../data/warehouse/backups/gfi_preproduction_20261227_173057_848386.duckdb)
- [本地导入清单](../data/warehouse/manifests/5da45b05ea7b40648a133eb1b455dfec.json)

导入前没有未合并 WAL。旧备份保留。新备份独占创建，大小 274,432 字节，只读重开验证五表均为空。备份与导入前正式库 SHA256 均为 `cd554bc118080ec8e1a48b97e3013c0e677ecf8c2995614bd6a7ddc59b224d5d`。恢复时需关闭连接、保存当前库、核对备份散列，再从备份副本恢复。备份是本批次之前的空库。

## 导入与核验

| 正式表 | 导入前 | 重开后 |
| --- | ---: | ---: |
| stock_daily_k | 0 | 55,762 |
| stock_adjustment_events | 0 | 0 |
| stock_universe | 0 | 0 |
| data_import_batches | 0 | 1 |
| data_quality_reports | 0 | 1 |

在同卷工作副本中为批次表增加 imported_at、source_verification_status、file_integrity_status、official_checksum_status 和 quality_status 五个可空列。保留原列与约束。PyArrow 每批至多 4,096 行，按列名写入事务内临时表，全量验证后以严格 INSERT 同事务提交行情、批次与质量报告。再次尝试同一文件已被拒绝。工作副本重开通过后才原子替换正式库，保留独立恢复副本直到正式库复核结束。

DuckDB 独立读取源 Parquet，与正式表按 thscode、currency、interval、adjusted、date_ms、open_price、high_price、low_price、close_price、volume、turnover 做双向 EXCEPT ALL。提交后、工作副本重开后和正式库重开后三轮均为 0 差异。全部数据属于上述批次，55,762 个不同代码日期键，重复 0，行级异常 0，均为 1d、CNY、none。47 项离线测试通过，包括哈希不匹配、重复导入、键冲突及写入后故障回滚。故障注入仅在测试库执行。

## 覆盖及未解决的问题

实际日期为 2026 年 12 月 14、15、16、17、18、21、22、23、24、25 日，共 10 日。5,584 个不同代码中 5,564 个覆盖全部十天，20 个覆盖不足。按文件内代码计算，55,762 / 55,840 ≈ 99.86%，差 78 个代码日期组合。逐代码缺日见质量报告 JSON 的 coverage 和[缺日明细](REAL_PARQUET_VALIDATION.md)。

没有补零、插值或推断停牌、退市。文件代码数比此前候选数少 5，尚缺同日有效证券清单及状态证据。该覆盖率仅适用于文件内理论格子。可查询已存在的未复权日线，仍不能声明完整的全市场统计、连续十年历史或已验证的复权序列。
