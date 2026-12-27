# GFI · China A-Share Intelligence

中国 A 股智能金融分析与研究终端。GFI 保留为英文简称。

本目录记录产品规划。以[同花顺 Financial-API](https://github.com/Hithink-Tech-Org/Financial-API) 为核心数据源，采集、清洗、存储并分析中国 A 股数据，用可视化与可追溯的 AI 研究解释市场状态。美股、港股和其他海外市场仅作为未来扩展，当前版本不接入。

| 业务模块 | 首要研究问题 |
| --- | --- |
| Market Overview · A 股市场总览 | 上证指数、深证成指、创业板指、科创50 与全市场涨跌分布、成交额、涨跌停家数是否一致走强？ |
| Sector Analysis · 板块研究 | 交易板块、行业、概念各自有哪些成分，表现有何差异？ |
| Industry Rotation · 行业轮动 | 同一标准下，行业成交额与涨跌排名如何变化？ |
| Technical Analysis · 技术分析 | 个股行情及 MA、EMA、MACD、RSI、KDJ、BOLL、ATR 如何变化？ |
| Capital Flow · 资金活动与流向研究 | 哪些是来源直供字段，哪些仅反映量价活动或模型估算？ |
| Financial Analysis · 财务与估值分析 | 同报告期财务表现与最新估值如何比较？ |
| AI Research · AI 智能投研 | 哪些数据支持结论，有哪些缺口和不确定性？ |
| Watchlist · 自选股与监控 | 关注标的何时触发用户设置的行情或指标条件？ |

## 阅读顺序

1. [架构、分类与计算规则](docs/PROJECT_ARCHITECTURE.md)
2. [官方接口核验与缺口](docs/DATA_SOURCE_RESEARCH.md)
3. [接入与验收计划](docs/API_INTEGRATION_PLAN.md)
4. [开发路线图](docs/DEVELOPMENT_ROADMAP.md) 与 [协作约定](AGENTS.md)

本轮仅有规划，尚未使用密钥验证账户权限或上线功能。仓库根目录的个人网站独立保留。
