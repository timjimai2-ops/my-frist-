# Phase 9.1 · 同花顺 A 股数据源核验

2026-12-27，基线 v0.8.0。只读公开资料和仓库历史记录。本次同花顺业务、签发及文件下载请求均为 0。本文的「已确认」指有既往本账户或本地实物证据，「文档确认」指公开契约，「待实测」指账户、时点或实际响应尚不能确认。三者不可互换。

## 证券资料与搜索

[股票基础信息](https://fuyao.aicubes.cn/docs/api-reference/stock-basics/)仍在规划。现阶段使用 [标的列表](https://fuyao.aicubes.cn/docs/api-reference/ticker-list/) 和 [标的检索](https://fuyao.aicubes.cn/docs/api-reference/ticker-search/)。以下业务路径均相对于同花顺站点，使用 GET。REST 鉴权头 X-api-key 由服务端处理。成功要求 HTTP 成功、整数 code=0、data 结构及业务校验通过，另有 message 和 request_id。不要持久化完整响应、鉴权头和追踪标识。

| 能力 | 参数、返回及频率 | 证据与边界 |
| --- | --- | --- |
| /api/meta/tickers/list | asset_type=a-share，offset 从 0 起，limit 默认 1000、上限 10000。data.timestamp 为代码表加载就绪毫秒时间，data.item 为数组 | [第四阶段实测](MARKET_OVERVIEW_IMPLEMENTATION.md)一页 5589 个唯一代码，沪 2320、深 2908、北 361。CNY，非当日有效上市数。快照，发布频率待实测 |
| /api/meta/tickers/search | 必填 q 支持完整代码、纯代码及中英文名子串。可选 exchange、asset_type、limit，默认 10、最多 50。返回同类 timestamp 和 item，未列 offset | 文档确认，账户待实测。结果受条数限制，不用来构造主表。中文名称优先在本地检索 |
| 当前补充资料 | 交易市场、行业、概念分开。用交易所后缀识别交易所，保留来源分类 | 未确认沪深板块、实际上市资格或停牌状态的完整历史。证券代码存在只能证明有候选记录 |

列表的以下十列均见历史实测记录，含义按现行契约。日期字段允许空，格式 YYYY-MM-DD。实际非空率和历史覆盖率待取得授权快照后统计。

| 字段 | 处理 |
| --- | --- |
| thscode、ticker | 大写完整代码作匹配键，纯代码保持字符串及前导零，须与前六位相同 |
| name | 中文展示名可用，保留原字形，搜索归一化另做。重名不合并，不能回填成历史名称 |
| exchange、asset_type、currency | 仅接纳 SH/SZ/BJ 与后缀相符的 a-share、CNY。剔除 a-share-index、基金等 |
| list_date | 上市日期，需校验日期及身份对应。不能证明当前在市 |
| end_date | 通用合约到期日。不可映射成 A 股退市日 |
| last_trade_date、last_delivery_date | 分别为最后交易日、最后交割日。均不能作为停牌、退市或复牌判据 |

未发现列表给出明确上市状态、停复牌、退市整理期或退市生效日。独立状态证据缺失时返回 unknown。后续如取得公告或授权历史状态，分别记录证券身份、业务生效日、公告可知时间、来源及观测时间。

[现有客户端](../backend/app/services/financial_api/client.py)支持 stock_list(offset)，[归一化服务](../backend/app/services/market/stock_universe_service.py)仅保留部分字段并按完整代码去重。新同步应在投影前保存十列。以原始页长推进 offset，短页终止，整页需再取下一页。总预算不足、重复页、快照时间漂移或同码不同值时停止发布，保留上批。完整同值重复计数后去重，不能以过滤后条数判断末页。

## 历史导出与权限

交叉核对 [Market Dumps](https://fuyao.aicubes.cn/docs/api-reference/market-dumps/)、[官方仓库导出指南](https://github.com/Hithink-Tech-Org/Financial-API/blob/main/docs/api/market-dumps.md)、[官方汇编](https://fuyao.aicubes.cn/llms-full.txt) 与 [第六阶段调查](MARKET_DUMPS_RESEARCH.md)。

| GET 签发端点 | dump_id 与口径 | 官方约数 | 本账户已确认与待实测 |
| --- | --- | ---: | --- |
| /api/dump/market-dumps/daily-k/download-url | a_share_daily_k_1d_none_10y，FULL，滚动约十年 | 945 万行 | 十年签发、下载、实际首尾和大小均待实测 |
| /api/dump/market-dumps/daily-k-10d/download-url | a_share_daily_k_1d_none_10d，RECENT_TRADING_DAYS，近十交易日 | 25 万行 | 用户经网页取得过文件，已验 55,762 行、1,049,461 字节。REST 签发权限待实测 |
| /api/dump/market-dumps/adjustment-factors/download-url | a_share_adjustment_factors_event_none_all，FULL，全历史事件 | 5.2 万行 | 签发、覆盖、文件和字段取值均待实测 |

网页按钮使用本人登录会话。此前记录的按钮路径为上表去掉 /api 前缀；本次未调用。官方 GitHub 另示范 REST 密钥方式，返回 data.presigned_url 及过期时间 data.presigned_url_expires_at。签发和对象下载分两步，短期地址通常约五分钟有效。只允许操作人在获授权后使用，禁止复制会话、记录或保存签名地址。普通行情成功无法推导导出权限。未见固定字节大小、文件大小限制、版本发布时间保证、额外计费或再分发授权承诺。

两种日线共用 Parquet 列。thscode、currency、interval、adjusted 为字符串，固定口径 CNY、1d、none。date_ms 为上海零点 Unix 毫秒。open_price、high_price、low_price、close_price 为原始价格，volume 为股，turnover 为元。十日实物为 int64 时间及六列 double，十年文件物理类型仍需检查。事件八列及 REST 差异见[复权研究](PHASE9_ADJUSTMENT_RESEARCH.md)。十日约数与实物相差明显，不能用约数判断缺失。既往文件无可验证官方清单，不能假设另外两种有清单。

## 同花顺板块

[指定板块页](https://fuyao.aicubes.cn/docs/api-reference/ths-index-membership/)指向[指数综合文档](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/)。以下为文档确认，权限、时效均待实测。此前的 1431 条 a-share-index 列表及四指数快照只验证了另两种接口。

| GET 路径 | 参数和结果 |
| --- | --- |
| /api/a-share-index/catalog/ths-index-list | 单一 tag，默认 cn_concept 概念，另有 industry 行业、region 地域、tszs 特色。单类全量无分页，data.timestamp 和 item 中的 thscode、name。保留请求 tag |
| /api/a-share-index/constituents/ths-stock-list | thscode 为单一板块或标准指数。当前成分，返回 timestamp 及 item 中的 thscode、ticker、name |
| /api/a-share-index/constituents/ths-index-list-by-stock | 参数名为单数 thscode，英文逗号分隔 1 至 100 只，按去重前计。可省略 type 取四类，指定时仅一个且区分大小写。data.item 按个股分组，index_list 含 thscode、name、type，无分页 |

反查空组不证明代码存在，3002 表示关系未就绪，刷新失败可能沿用旧数据。抓取时间、来源时间与生效日期分开存。以上未列历史成分区间、权重变更或生效日查询。指数历史价格也不能复原成分。不得将今天的关系套用到过去十年。同花顺行业独立登记，不能改称申万或中信。

## 调用预算与最少验证

[官方频控说明](https://fuyao.aicubes.cn/llms.txt)和[既有额度记录](API_QUOTA_AND_LIMITS.md)确认秒限、日限机制，HTTP 429 与 code 4001。rate_limited 停并退避，daily_limited 当日停止。401、403、2001 不重试。仅临时网络或 502/503/504 在授权预算内可退避一次。当前 MarketService 串行、间隔至少一秒、日限保护约 24 小时为本地策略。客户端单独调用不自动享受此保护。具体 QPS、每日限额、剩余量、分接口配额、扣费权重及重置时间均待账户确认。

后续每项单独授权，优先查看账户权益和既有本地材料，成本为零次业务请求。首次只需一次代码表请求，沿用已验证参数；本地搜索无需上游请求。可选验证远程中文检索一次。板块先查 industry 目录一次、取一个有效指数成分一次、用一个返回股票反查一次。四类全目录需四次，按 5589 个候选全量反查理论至少 56 次，不纳入试验。十年和事件各自至多一次签发验证，成功即停止，另行决定文件获取。复权比对另见专项方案。只记录脱敏状态、字段、数量、时间与限制，禁止对未知配额试探上限。
