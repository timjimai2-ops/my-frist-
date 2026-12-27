# GFI 同花顺数据源核验

第六阶段核对[Market Dumps](MARKET_DUMPS_RESEARCH.md)。十年与近十交易日日 K 都是未复权，复权文件是公司行为事件。公开文档列有浏览器与 API 两种入口，未验证本账户权限。

第四阶段于 2026-12-27 实测代码表（a-share 和 a-share-index）、四指数快照、个股批量和分页快照、涨跌停池首页，均为 HTTP 200 且业务 code=0。股票快照未提供逐股交易日期、停牌标记，代码表未提供交易板块与上市状态。详见[验证记录](MARKET_OVERVIEW_IMPLEMENTATION.md)。

依据[官方仓库](https://github.com/Hithink-Tech-Org/Financial-API)和[REST 总览](https://fuyao.aicubes.cn/docs/api-reference/overview/)。本轮只查公开说明，未读取密钥、请求金融数据或验证账户权益。下表登记首版拟用接口及所需字段子集，链接指向字段原表。

所有路径均为 https://fuyao.aicubes.cn 下的 GET。权限列的 Key 表示文档要求 X-api-key，具体账户可用性、秒限额、日限额及使用许可待核验。频率指数据粒度或快照性质，不能据此承诺刷新速度。时间戳按毫秒解析，展示时区 Asia/Shanghai。

| 官方文档与路径 | 主要响应字段 | 粒度与范围 | 权限 |
| --- | --- | --- | --- |
| [代码表](https://fuyao.aicubes.cn/docs/api-reference/ticker-list/) `/api/meta/tickers/list` | timestamp、item[].thscode、ticker、name、exchange、asset_type、currency、list_date | 当前分页快照，限定 a-share 或 a-share-index | Key |
| [交易日](https://fuyao.aicubes.cn/docs/api-reference/calendar/) `/api/a-share/calendar/trading-days` | timestamp、item[].date、date_ms | 日，单次至多十个自然年 | Key |
| [个股快照](https://fuyao.aicubes.cn/docs/api-reference/prices/) `/api/a-share/prices/snapshot` | timestamp、total、item[].thscode、ticker、last_price、prev_price、price_change、price_change_ratio_pct、open_price、high_price、low_price、volume、turnover | 最新，省略 thscodes 可全市场分页 | Key |
| [个股历史](https://fuyao.aicubes.cn/docs/api-reference/prices/) `/api/a-share/prices/historical` | timestamp、item[].date_ms、open_price、high_price、low_price、close_price、volume、turnover | 单股 1d，单次跨度至多十年，可选复权 | Key |
| [指数快照](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) `/api/a-share-index/prices/snapshot` | 同个股快照结构，重点取 thscode、last_price 和 price_change_ratio_pct | 最新，必须指定 thscodes | Key |
| [指数历史](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) `/api/a-share-index/prices/historical` | 同个股历史结构，adjust 为 null | 单指数 1d，近五个自然年 | Key |
| [板块目录](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) `/api/a-share-index/catalog/ths-index-list` | timestamp、item[].thscode、name | 按 tag 取当前清单，选行业或概念 | Key |
| [成分股](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) `/api/a-share-index/constituents/ths-stock-list` | timestamp、item[].thscode、ticker、name | 单指数当前成分 | Key |
| [个股反查](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) `/api/a-share-index/constituents/ths-index-list-by-stock` | item[].thscode、index_list[].thscode、name、type | 当前归属，可多板块 | Key |
| [涨停池](https://fuyao.aicubes.cn/docs/api-reference/limit-up-data/) `/api/a-share/special-data/limit-up-pool` | timestamp、pagination、item[].thscode、name、last_price、price_change_ratio_pct、limit_up_time | 按交易日分页 | Key |
| [跌停池](https://fuyao.aicubes.cn/docs/api-reference/limit-up-data/) `/api/a-share/special-data/limit-down-pool` | timestamp、pagination、item[].thscode、name、last_price、price_change_ratio_pct、first_limit_time、last_limit_time | 按交易日分页 | Key |
| [财务指标](https://fuyao.aicubes.cn/docs/api-reference/financial-indicators/) `/api/a-share/financials/indicators` | thscode、report、abilities[].ability、indicators[].index_id 与 value（字符串或 null） | 单股指定报告期，成长、盈利、偿债、营运、现金流 | Key |
| [估值](https://fuyao.aicubes.cn/docs/api-reference/valuations/) `/api/a-share/valuations/snapshot` | timestamp、total、item[].thscode、pe_ttm、pe_mrq、pb_mrq、ps_ttm、pcf_ttm | 多股最新快照 | Key |

个股 volume 单位为股，turnover 为原币金额，price_change_ratio_pct 为百分数值，展示时不再乘 100。指数单位单独核验。快照 timestamp 是批次时间，不能证明逐股同步。股票名称从代码表关联。

## 待扩展与补源条件

- [个股主力资金](https://fuyao.aicubes.cn/docs/api-reference/capital-flow/)的快照、历史和分时，以及[指数主力资金](https://fuyao.aicubes.cn/docs/api-reference/index-capital-flow/)的分时和分钟序列，文档注明仅供同花顺 AI 客户端。当前不接入。若必须提供直供资金指标，需另获正式开放授权或选择有许可的来源。
- [股票基础信息](https://fuyao.aicubes.cn/docs/api-reference/stock-basics/)和[指数概况](https://fuyao.aicubes.cn/docs/api-reference/index-overview/)仍在规划。五类市场板块映射、停牌及历史上市状态、申万与中信行业版本、历史成分与权重均需另核。缺失时考虑交易所或分类发布方授权数据。
- 最新估值无法直接支持历史估值研究。历史估值、财报真实披露及修订时点若无法从同花顺授权范围补齐，再评估其他合规来源。四个目标指数的逐项覆盖、北交所样本完整度及实际时延均须实测。
- 涨跌分布、成交额汇总、行业排名、轮动和技术指标按[计算约定](PROJECT_ARCHITECTURE.md)生成，不能宣称是 API 直接返回的统计结果。
