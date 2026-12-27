# 第六阶段 · 同花顺全市场导出核查

依据[全市场数据导出页](https://fuyao.aicubes.cn/docs/api-reference/market-dumps/)、该页公开下载按钮实现、[REST 总览](https://fuyao.aicubes.cn/docs/api-reference/overview/)。核查日期 2026-12-27。用户本人登录后反馈网页能显示可复制的预签名链接。按本次指定核验入口归于最近十交易日，未独立读取弹窗内容。登录、签发、成功下载、文件可入库是不同状态。

## 获取链接

主机为 fuyao.aicubes.cn。以下都是 GET，返回短期 S3 预签名地址，非永久文件路径。

| 数据 | 浏览器登录态 Cookie | 文档列出的 API Key 路径 | 本账户权限 |
| --- | --- | --- | --- |
| 约十年日 K | /dump/market-dumps/daily-k/download-url | /api/dump/market-dumps/daily-k/download-url | 未验证 |
| 最近十交易日日 K | /dump/market-dumps/daily-k-10d/download-url | /api/dump/market-dumps/daily-k-10d/download-url | 用户确认网页可签发，未验证下载 |
| 全历史复权事件 | /dump/market-dumps/adjustment-factors/download-url | /api/dump/market-dumps/adjustment-factors/download-url | 未验证 |

按钮以浏览器自动携带的登录态发起请求。链接通常约 5 分钟有效，过期需重新获取。仅由用户在浏览器内登录并授权。禁止复制 Cookie、持久化或记录签名地址。API Key 路径的存在不能证明普通行情账户有导出权限。本阶段未调用 API Key 端点。未见按账户列出的文件大小、行数、下载次数、配额扣减、再分发或独立许可条款，需确认实际权益。

## 文件与清单

| dump_id | data_type | mode | 键 |
| --- | --- | --- | --- |
| a_share_daily_k_1d_none_10y | daily_k | FULL | thscode、date_ms |
| a_share_daily_k_1d_none_10d | daily_k | RECENT_TRADING_DAYS | thscode、date_ms |
| a_share_adjustment_factors_event_none_all | adjustment_factors | FULL | thscode、ex_date_ms |

均为 Parquet。两种日 K 均为 1d、none、CNY。列定义和单位见[仓库设计](DATA_WAREHOUSE_ARCHITECTURE.md)。窗口描述不能代替实际起止日期、证券数或记录数。按曾观察的 5589 个候选代码乘 10 得到 55890 个理论格子，仅用于容量估计，不是文件实际行数。

官网示例可直接读取单个 Parquet，亦可处理版本目录下的 manifest.json。脚本涉及 dump_id、version、mode、coverage_start_date、coverage_end_date、start_date、end_date、adjusted、row_count、ticker_count、failed_tickers、file_name、sha256 和可选 compact_file.path。示例从清单所在目录的上一级解析相对路径。示例未承诺下载按钮同时提供清单，也未给出每种文件的必填字段或实际字节数。

按可信清单给出的 SHA256 对所选 Parquet 的原始文件字节流计算并比对，校验值必须对应同一文件。不能把自己算出的散列当作供应商校验值。缺清单时只做结构检查，联系供应商取得同版校验信息。详见[导入说明](DATA_IMPORT_IMPLEMENTATION.md)。
