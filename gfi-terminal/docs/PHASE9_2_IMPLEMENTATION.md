# GFI Phase 9.2 · 证券基础资料库与中文搜索验收

2026-12-27 北京时间。基准 main / v0.8.0，34474368bfdd7b3197c5d6cd0dcf24f807c44522。已在本机完成正式资料同步、只读查询和前端集成。本轮未扩展行情时间范围、复权和行业业务。

## 1. 官方接口与最小请求

依据[标的列表](https://fuyao.aicubes.cn/docs/api-reference/ticker-list/)及[标的检索](https://fuyao.aicubes.cn/docs/api-reference/ticker-search/)。预先核对配置文件存在和服务配置布尔值，仅后端 Settings 与 FinancialAPIClient 处理认证。本轮资料验证使用两次 GET，无重试。

| 采集完成时间 | 接口与参数 | HTTP / 业务 code | 返回量 | data.timestamp |
| --- | --- | --- | ---: | --- |
| 21:45:42.985449 | /api/meta/tickers/list，asset_type=a-share，offset=0，limit=10000 | 200 / 0 | 5589 | 1798358420935 |
| 21:45:45.794324 | /api/meta/tickers/search，q=茅台，asset_type=a-share，limit=10 | 200 / 0 | 1 | 1798358420555 |

两个信封均含 code、message、data、request_id。data 含 timestamp 和 item，时间表示代码表就绪时间。item 单条均有 thscode、ticker、name、exchange、asset_type、currency、list_date、end_date、last_trade_date、last_delivery_date。搜索命中 600519.SH 贵州茅台，上市日 2001-08-27。未保存追踪值和认证信息。列表短页终止，未请求第二页，未实测满页翻页。搜索仅做能力验证，正式前端不调用同花顺检索。

## 2. 模型、同步和数据质量

[stock_catalog.py](../backend/app/services/data_warehouse/stock_catalog.py) 保持原 stock_universe 的 thscode 主键与六列，name 写入原 stock_name，API 映射回 name。ticker 保留前导零。交易所与代码后缀统一大写并要求一致。保存原始中文名称，空名、不可打印字符和替换符均拦截。主表扩展列如下。

| 字段 | 类型和含义 |
| --- | --- |
| currency、source | VARCHAR，CNY 与同花顺来源路径 |
| list_date、end_date、last_trade_date、last_delivery_date | 可空 DATE，按 ISO 日期转换。合约到期、最后交易及交割时间不可推断退市或停牌 |
| source_timestamp_ms | BIGINT，源快照就绪时间 |
| fetched_at、updated_at | TIMESTAMPTZ，前者记录快照获取，后者沿用原列表示资料最后一次变化 |
| batch_id、raw_record_hash | VARCHAR，关联本次批次，十个来源字段按键排序、紧凑 JSON、UTF-8 做 SHA256 |

新增 stock_identity_history，主键 (thscode,batch_id)，仅为新建和变更的记录保存 observed_at、raw_record_hash、attributes。它记录观测版本，不能视作官方更名生效史。批次号 `472d9dc28c3444d5ba8e57df9eefc867`，dump_id 为 a-share-tickers，version 使用来源时间戳。批次 checksum 为排序后的各记录散列串的 SHA256，仅用于本地重放识别。

| 交易所 | 资料 | 上市日期非空 | 原日 K 唯一代码 |
| --- | ---: | ---: | ---: |
| SH | 2320 | 2319 | 2318 |
| SZ | 2908 | 2906 | 2906 |
| BJ | 361 | 360 | 360 |
| 合计 | 5589 | 5585 | 5584 |

5589 个主键全部唯一，均有中文字符，代码、名称、交易所、币种和类型无缺失。301698.SZ、920316.BJ、603295.SH、301685.SZ 缺上市日期。三项其余日期全部为空。历史日线代码全部有资料，另外 5 个代码在当前十日窗口没有日线，包含上述四个及 603213.SH。状态为 unknown，资料与历史质量均为 partial。禁止把候选数当作有效上市数量。

**后续同步**。无自动轮询。取得授权后调用 fetch_snapshot(client)，默认预算一页，满页但预算耗尽、来源时间变化或空快照均拒绝。只保留十列和来源、抓取时间。本次脱敏输入在 Git 忽略的 data/inbox/phase92-tickers.json，仅供本地复核。先审核规模与差异，使用 backup 创建新恢复点和独立工作库，再调用 sync_copy(工作库路径, 快照, 已确认条数)。该函数拒绝正式库和正式备份目录，在工作库事务内扩列及更新。重复版本同内容无新增，旧版本、同版异值、丢失旧代码、重复主键或非法日期拦截。新版本未变行保留 updated_at。若有合法证券退出，需另行核实后设计保留策略。禁止未验证直接切换。初始空库在首次导入时迁移，未同步时资料查询返回 503。

## 3. 正式库保护与恢复

正式库 data/warehouse/gfi.duckdb。迁移前关闭检查连接，校验无待合并 WAL，独占创建 [完整备份](../data/warehouse/backups/gfi_before_phase92_20261227.duckdb)，独立只读重开并比对五表行数。备份及资料快照均只保存在本机，不能从 Git 恢复。

| 对象 | SHA256 |
| --- | --- |
| 迁移前数据库与备份 | `bbb0d25e797fc03c1cbb289cfbd792daeda741c341a9473981e6a7dd7732549d` |
| 验证后的工作库及正式库 | `555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121` |

工作副本执行事务后重开，同一真实快照重放 changed=0。核对 5589 条资料与来源字段、散列、关联批次和报告。检查旧五表原列类型、可空性和顺序。旧库与新库日 K、事件按整行双向 EXCEPT ALL，均无差异。旧批次与质量报告逐行保留。切换前停旧后端并关闭连接，复查旧库与备份哈希、WAL 后同卷 os.replace 原子替换。切换后只读重开并重复完整检查，随后重启本地服务。

| 表 | 切换前 | 切换后 |
| --- | ---: | ---: |
| stock_daily_k | 55762 | 55762 |
| stock_adjustment_events | 0 | 0 |
| stock_universe | 0 | 5589 |
| stock_identity_history | 尚无此表 | 5589 |
| data_import_batches | 1 | 2 |
| data_quality_reports | 1 | 2 |

回退时停止写入及连接，保全异常库，核验备份指纹，复制备份到独立恢复路径并重开核对。若切换后无新增写入，使用恢复副本原子替换再验证。若已有新写入，先对账，不能直接丢弃。唯一恢复备份不得作为替换操作的源文件。

## 4. FastAPI 与 Next.js

[股票路由](../backend/app/api/routes/stocks.py)调用[本地查询](../backend/app/services/market/stock_search_service.py)，仅使用参数绑定及 DuckDB 只读连接。无上游回退。

- GET /api/v1/stocks/search?keyword=茅台&exchange=SH&page=1&page_size=10。keyword 必填，最长 64，exchange 可选 SH、SZ、BJ，页号 1 至 100000，页长 1 至 50。依次匹配完整代码、六位代码、名称精确、名称字面子串，再按完整代码稳定排序。空匹配 items=[]。非法参数 422。
- GET /api/v1/stocks/600519.SH/profile。命中返回一个元素，未找到 404。资料库不可用 503，日线独立查询。
- 统一返回 items、total、page、page_size、data_source、fetched_at、completeness_status、data_quality、missing_fields。顶部 fetched_at 为本地查询时间，行内为资料采集时间。缺失字段汇总仅针对当前页。行内 listing_status、suspension_status、delisting_status 均为 unknown。当前数据不提供明确状态证据。
- [共用搜索组件](../frontend/src/components/StockSearch.tsx)用于全局栏与个股页。250 ms 防抖，保护中文输入法合成及迟到响应，展示前 8 个候选、交易所、加载、空结果和网络异常。Ctrl K 聚焦，方向键选择，Enter 确认，Escape 关闭。完整代码可直接访问。详情卡独立显示资料、缺失日期和质量。K 线及均线算法未改动。

## 5. 验收

- 既有 68 项和[新增 14 项](../tests/test_stock_catalog.py)共 82 项 Python 测试通过。隔离真实配置与上游网络。包含临时库备份还原、主键、重放、变更、冲突回滚、缺失旧股、满页预算、旧库降级、日期空值、搜索排序和参数边界。
- 正式 FastAPI 实测「贵州茅台」「茅台」「600519」「600519.SH」均匹配贵州茅台，「宁德时代」匹配 300750.SZ，「比亚迪」匹配 002594.SZ，「920000」匹配安徽凤凰。三所筛选和第二页正常，未知词返回空数组。301698.SZ 有资料而日线 404。600519.SH 日线和 MA 各 10 条，历史摘要 55762 条。
- 前端 npm run typecheck、npm run lint、npm run build 通过。[Playwright 联调](../frontend/tests/stock-search.js)在服务启动后，从 frontend 目录用 playwright-cli open about:blank --browser chrome，再用 playwright-cli run-code --filename=tests/stock-search.js。真实本地接口覆盖中文、代码、候选、点击、快捷键、键盘选择、空结果、加载、迟到响应、网络阻断及 390×844 视口。预期阻断产生浏览器网络错误，页面显示可读提示。移动端为浏览器模拟。
- 下一步按[历史扩容方案](PHASE9_HISTORICAL_DATA_PLAN.md)先完善跨文件冲突拦截、容量试验与备份恢复，再另行核准十年导出。资料变化历史仅从本次开始，缺失日期和资格仍需授权证据。
