# GFI 第七阶段 · 本地历史行情分析引擎

## 数据和边界

2026-12-27 使用 [DuckDB 正式库](../data/warehouse/gfi.duckdb)只读核验。stock_daily_k 共 55,762 条，5,584 个代码，10 个交易日，来源 Financial-API，批次 `5da45b05ea7b40648a133eb1b455dfec`。见[正式入库报告](PRODUCTION_DATA_IMPORT_REPORT.md)。当时的文件由操作人确认来源，仅做本地哈希验证。历史接口不联网，不调用实时行情、下载或写入服务。所有成功结果均为 **partial**。

[路由](../backend/app/api/routes/analytics.py)已注册到 FastAPI。服务位于 [analytics](../backend/app/services/analytics/)，analytics_utils.py 统一处理参数、只读连接、范围、分页、时间、来源和质量。其余五个文件分别封装以下计算。

| GET 路径 | 服务 | 内容 |
| --- | --- | --- |
| /api/v1/stocks/{thscode}/daily-k | stock_history_service.py | 有效原始日 K、量额、币种、周期及批次 |
| /api/v1/market/history/breadth | market_breadth_service.py | 样本涨跌、可比数量和跨缺日数量 |
| /api/v1/market/history/turnover | market_turnover_service.py | 当日样本成交额、分交易所以及相邻日同股比较 |
| /api/v1/market/history/coverage | market_coverage_service.py | 原始条数、有效数、历史候选差额及状态未知数 |
| /api/v1/indicators/ma | indicator_service.py | 必填查询参数 thscode，返回未复权收盘、MA5 和 MA10 |

## 调用与复核

股票代码为六位数字加 .SH、.SZ 或 .BJ。共同可选参数 start_date、end_date 使用 YYYY-MM-DD，上海日期两端均包含。先应用日期范围，再取 recent 指定的最近 N 条有效日线或最近 N 个样本日期（1–10000），最后按日期升序分页。page 从 1 开始，page_size 默认 100，范围 1–1000。没有结果或页码越界返回 404，非法参数 422，DuckDB 不可用 503。

```text
GET /api/v1/stocks/600519.SH/daily-k?recent=5&page=1&page_size=5
GET /api/v1/indicators/ma?thscode=600519.SH&start_date=2026-12-25
GET /api/v1/market/history/breadth?start_date=2026-12-15&end_date=2026-12-25
GET /api/v1/market/history/turnover?recent=2
GET /api/v1/market/history/coverage?page=1&page_size=10
```

响应字段 source、batch_ids 记录基础查询涉及的来源及批次，可能包含计算前值所需历史。kind 为 direct 或 calculated。fetched_at 为本次读取完成时间（UTC+8），不代替 trading_date。start_date、end_date、total 对应分页前的结果范围。page、page_size、items、quality_status、warnings 说明本页及解释限制。

## 统计口径

- 每日以 thscode + date_ms 主键计一次。要求代码后缀合法、上海零点、CNY、1d、none，价格有限且满足 0 < 最低价 ≤ 开盘和收盘 ≤ 最高价，成交量与成交额有限且为正。零成交和缺行均不推断为停牌。原表不补值。日期来自有记录的交易日，整日完全缺失需另用日历发现。
- 广度按证券、日期取上一条有效未复权收盘，忽略无效记录。同股今日收盘与前值相比大于、小于、等于分别计涨、跌、平。没有前值的股票计入 missing_previous，剔出可比数。gap_comparisons 记录比较跨过中间样本日的数量。上涨及下跌比例以 comparable_count 为分母；涨跌比为上涨数除以下跌数。无前值时家数和比例为空，除数为零时对应比值为空。未复权的机械价格变化会影响广度。
- 成交额按后缀识别交易所，取有效记录的 CNY turnover，按分以 DECIMAL 汇总后输出 JSON 数值。sample_total 为当天全部有效股票之和，SH、SZ、BJ 为分市场小计。若某市场无记录则为空。相邻两个样本日取共同有效代码，change = comparable_total − previous_comparable_total，change_percent = 100 × change / previous_comparable_total。首日、无交集或缺少分母时对应变化为空。不能直接用两日不同样本合计之差替代同股比较。
- 参考分母 5,589 来自[第四阶段历史候选表](MARKET_OVERVIEW_IMPLEMENTATION.md)。record_count 为当日原始行数，valid_count 为有效数。coverage = valid_count / 5589，candidate_gap = 5589 − valid_count，coverage_change 为相邻样本日覆盖率之差，comparable_coverage 为可比数 / 5589。除 change_percent 外各比例按小数返回。候选差额为数量差，不代表已确认缺失的上市股票。当前无历史上市或停牌证据，unknown_listing_count 与 unknown_suspension_count 分别等于当日有记录代码数，二者不能相加。无记录候选的身份、状态均无法核实。
- MA(n) 为同股按日升序最近 n 条有效收盘之和除以 n，含当日，结果保留至多八位小数。本阶段按有效记录跨缺日，不插零。计算先于显示区间截取和分页。少于 5 或 10 条分别返回 null。当前仅有十天，完整样本只有最后一天可给出 MA10，缺日股票可能全程没有 MA10。未复权结果受分红、送股、配股影响。

## 正式库查询结果

只读查询覆盖十个样本交易日，独立复算与接口结果一致。

- 逐日核对有效记录、可比样本、涨跌平分类、跨缺日比较和候选覆盖率。首日缺前收盘价，涨跌统计留空。后续交易日中缺少有效前值的股票也未计入涨跌分母。
- 样本成交额按人民币元汇总。核对了沪、深、北各市场合计以及相邻样本日共同有效证券的变化额和变化率。
- 沪、深、北三只样本股票的收盘价与本地日线一致。按有效收盘价分别复算 MA5 和 MA10，结果与接口一致。

## 性能及验证

DuckDB 使用 read_only=True，绕开会建表和迁移的写入连接。代码、日期、数量和分页均用参数绑定。复用现有联合主键，不建表或索引。个股先筛代码及日期；MA 最多补取前 9 条有效记录；覆盖和成交额只多取上一样本日。广度为找到跨缺日前值，需要保留截至结束日的历史。若日后扩展到十年，应先分析分区排序、执行计划及前值查询代价。

67 项自动化测试通过，其中新增 20 项。另在禁用密钥加载、禁止外网连接的进程中通过 FastAPI ASGI 请求正式库，使用 Python 独立逐股复算全部十日的广度、覆盖、分市场金额、同股变化及三只股票的 MA，检查通过。一次本机进程内查询中，广度约 108 ms、成交额约 99 ms、覆盖约 37 ms，结果仅代表当前数据规模。测试中的合成数据只在临时库内使用。

下一步优先核实历史证券资格和公司行为数据，再扩展行情窗口并验证复权规则。当前结果不能作完整市场统计。
