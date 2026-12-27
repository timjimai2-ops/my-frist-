# GFI 第四阶段 · A 股市场总览

## 真实验证记录

2026-12-27 北京时间，用现有 FinancialAPIClient 向同花顺发送 7 次 GET，均返回 HTTP 200、业务 code=0。没有重试，没有采集全市场行情。此次验证的是上游能力，FastAPI 路由另用离线契约测试验证。未保存密钥、请求头或整份原始响应。

| 收到响应 | 上游请求 | 观察结果 |
| --- | --- | --- |
| 16:52:56 | [代码表](https://fuyao.aicubes.cn/docs/api-reference/ticker-list/) /api/meta/tickers/list，asset_type=a-share-index，limit=10000，offset=0 | 1,431 条，四个目标的代码与名称全部匹配 |
| 16:52:58 | [指数快照](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/) /api/a-share-index/prices/snapshot，thscodes 为下表四个代码，英文逗号分隔 | total=4，4 条，数据就绪时间 16:52:55 |
| 16:53:01 | 代码表，asset_type=a-share，limit=10000，offset=0 | 5,589 条且代码唯一，均为 CNY，数据就绪时间 16:00:20.959 |
| 16:53:04 | [股票快照](https://fuyao.aicubes.cn/docs/api-reference/prices/) /api/a-share/prices/snapshot，thscodes=600519.SH,000001.SZ | 2 条，数据就绪时间 16:52:59 |
| 16:53:07 | 同路径，省略 thscodes，limit=3，offset=0 | 3 条，total=5589，数据就绪时间 16:53:01 |
| 16:53:23 | [涨停池](https://fuyao.aicubes.cn/docs/api-reference/limit-up-data/) /api/a-share/special-data/limit-up-pool | 12 月 25 日，首页 3 条，pagination.total=29，pages=10 |
| 16:53:25 | 同组 /api/a-share/special-data/limit-down-pool | 同日首页 3 条，pagination.total=90，pages=30 |

两池使用前一阶段日历已确认的 2026-12-25 上海零点 date_ms，page=1、size=3。29 和 90 只是分页元数据，未通过完整分页去重核验。没有把这两项与 12 月 27 日的快照合成同日结果。

### 四个指数的来源快照

| 名称 | 指数代码 | 最新点位 | 前收 | 涨跌 | 涨跌幅 % | turnover 原值 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 上证指数 | 000001.SH | 3557.74 | 3583.72 | -25.98 | -0.724945 | 556386300000 |
| 深证成指 | 399001.SZ | 10310.0532 | 10478.0569 | -168.0037 | -1.603386 | 670110910000 |
| 创业板指 | 399006.SZ | 2189.3339 | 2238.0433 | -48.7094 | -2.176428 | 307385210000 |
| 科创50 | 000688.SH | 1234.62 | 1263.06 | -28.44 | -2.251675 | 72665330000 |

实际指数和个股快照的 data 均见 timestamp、total、item。首条记录字段为 thscode、ticker、volume、turnover、last_price、price_change、price_change_ratio_pct、open_price、high_price、low_price、prev_price。内部 index_code、latest_price、previous_close、change、change_percent 分别取 thscode、last_price、prev_price、price_change、price_change_ratio_pct。百分数不再乘 100，名称采用上述核对过的映射。

12 月 27 日为非交易日。timestamp 是来源就绪时间，不能替代交易日或逐笔成交时间。指数与股票快照 trading_date 留空。不将指数成交额当作交易所全市场成交额，也不叠加重叠指数。

### 股票范围与采集边界

- 深市 2,908，沪市 2,320，北交所 361。代码表实际字段有 thscode、ticker、name、exchange、asset_type、currency、list_date、end_date、last_trade_date、last_delivery_date。没有直接的上市状态、板块、停牌字段。
- 仅保留 a-share、CNY、六位代码及 SH/SZ/BJ 后缀与交易所一致的记录。按完整代码大写去重，异常标记。BJ 归为北京证券交易所，沪深具体板块和上市状态待核实。代码表在内存中保留名称、交易所、更新时间，单页上限 10000，达到上限标记截断。
- 指定 thscodes 可批量请求，此时不分页。省略时按 limit、offset 分页。官方快照参数表未明确批量代码上限，本次只验证 2 个代码，不套用历史 K 线上限。账户秒限额、日额度未知，未触发限流。
- 运行服务时默认仅取股票行情首 100 条，按代码顺序的样本不代表总体。MarketService 的 page_budget 默认 1，内部允许 1 至 100 页，不能通过 HTTP 参数扩大。仅在核实额度后才应增加。按已收到条数推进 offset，检查总量变化、重复、缺页、来源时间和代码表差异。中途失败保留已收样本。无逐股日期和可靠停牌证据时，即使取完也不会自动认定完整。
- 同进程串行请求，起始时间间隔至少 1 秒，结果缓存 60 秒，代码表缓存 1 小时。传输失败和 HTTP 502/503/504 等待 1 秒重试一次。HTTP 401/403/429 或 code=2001 不立即重试，进程内暂停 60 秒；识别为日限额的 429 保守暂停 24 小时。这些是本地保护措施，重启会清空状态。多进程未共享限流。

## 服务与统计口径

按 [后端说明](../backend/README.md)启动。下表均为 GET。访问冷缓存会消耗真实额度，服务启动本身不调用上游。

| 路径 | 内容 |
| --- | --- |
| /api/v1/market/overview | 四个分项及各自状态，独立时点不混算，总时间取可用分项中最新就绪时间 |
| /api/v1/market/indices | 四个来源指数，交易日期未知时 partial |
| /api/v1/market/breadth | 有效样本涨跌分布、覆盖率和独立日期的 official_limits |
| /api/v1/market/turnover | CNY，沪、深、北及合计、较上个可比交易日变化额 |
| /api/v1/market/limit-up-down | 近 14 个自然日内日历返回的最后交易日，按两类官方股票池统计 |

统一响应含 status、source、kind、data_timestamp（Unix 毫秒）、trading_date、issues、data。HTTP 200 表示本地接口返回结果，须检查 complete、partial 或 unavailable。direct 为直供，calculated 为自算，mixed 为组合。本阶段没有代理指标。来源失败只传安全错误分类及状态码。没有交易日期或确切时间依据时用 null。

- 广度按每批有效个股快照，去重，排除已知停牌、无成交、无效价格、冲突记录及缺失或非有限涨跌幅。零成交不是停牌证明。按涨跌幅正、负、零分类。上涨和下跌比例分别为对应家数除以有效家数，涨跌比为上涨除以下跌，覆盖率为有效家数除以候选代码数。分母为零返回 null。partial 的数字只代表样本。
- 涨跌停按官方池，保留 ST 等来源口径，不按涨跌幅固定阈值猜测。每池每页 200 条，最多 3 页。核对分页、不同完整代码数、两池互斥。单侧失败时不发布该侧数量。complete 只指该交易日官方池已取齐，不保证盘中已收盘。
- 成交额按同一交易日、已核实范围内的有效个股 turnover 分交易所用 Decimal 求和，合计含北交所。变化额为当期合计减去前一可比交易日合计，没有前值则留空。当前无已核实的同口径市场汇总接口，成交额预测也不能作为实绩。股票范围、停牌状态、交易时点或金额不完整时，各市场及合计均为 null，禁止把首批样本外推。当前尚未接入前一交易日可比总额。

## 验收与后续

在 backend 中执行 `.venv/Scripts/python.exe -m unittest discover -s ../tests -v`。17 项离线测试通过，包括指数映射、去重、缺失值、停牌、涨跌计算、官方池分类、成交额、部分分页、异常、限流与五个路由的缓存复用。单元测试数据仅用于代码验证。

下一步先核实账户额度和可用的交易日期、停复牌、上市状态及交易板块数据。取得可比收盘批次后再验证完整覆盖、前日成交额和市场汇总对账。目前无数据库、前端或后台全量轮询。
