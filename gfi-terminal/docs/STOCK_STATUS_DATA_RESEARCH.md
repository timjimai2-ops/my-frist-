# A 股证券状态核查

依据[代码表](https://fuyao.aicubes.cn/docs/api-reference/ticker-list/)、[股票基础信息](https://fuyao.aicubes.cn/docs/api-reference/stock-basics/)、[行情](https://fuyao.aicubes.cn/docs/api-reference/prices/)及[已有实测](MARKET_OVERVIEW_IMPLEMENTATION.md)。上市资格、当日是否可交易、是否出现成交分别判断。当前 listing_status=null 代表未知。

| 状态 | 当前证据 | 使用限制 |
| --- | --- | --- |
| 正常上市 | 代码表有代码和可空 list_date | 只纳入候选范围，不能确认当前正常上市。 |
| 暂停上市、退市 | 基础信息页仍标注规划中 | end_date 和 last_trade_date 是通用标的字段，未确认其 A 股退市含义，禁止据此判定。 |
| 停牌 | 快照无逐股停牌标志。[集合竞价](https://fuyao.aicubes.cn/docs/api-reference/auction/)提及停牌场景及 data_status | 尚未核实该状态是否能逐股区分全日、临时停牌，不能扩展为全市场停牌清单。缺页、零量、无报价、价格不变均不足以确认停牌。 |
| 复牌 | 没有已验证的复牌事件及生效时间 | 不能用重新出现成交推断复牌。 |
| 新股上市 | list_date 可辅助核对。[新股发行](https://fuyao.aicubes.cn/docs/api-reference/a-share-ipo/)提供上市日期线索 | 日期可能为空，发行或待上市不代表已上市。涨停池 is_new 仅为池内未开板新股口径。 |
| 退市整理期 | 现有样本无权威起止区间 | 不按简称、ST 标识或代码前缀推断。 |

## 发布前所需证据

按完整代码及目标交易日取得可回溯的上市状态和停复牌生效区间，记录来源、公告时间、有效起止及修订版本。先核实同花顺现有授权。若不能覆盖，再评估分类明确的交易所公告或授权状态数据，本阶段未接入其他来源。

先排除已核实不属于目标范围的证券，再排除有证据的整日停牌股。临时停牌或当日复牌需结合统计时点，不擅自当作全日停牌。未知项保持在候选分母，缺失和异常分别披露，阻止全市场发布。
