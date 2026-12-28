# GFI Phase 9.3.4 十年快照启用与长周期研究

**指定快照已在个人研究模式启用，服务只读。** 原始基础库和研究快照的文件摘要在启用前后均一致。未解除企业发布封锁，未发起真实金融接口请求。

- [市场总览](http://127.0.0.1:3000/)
- [贵州茅台十年周 K](http://127.0.0.1:3000/stocks?code=600519.SH&interval=1w&span=10y)
- [运行状态与历史仓库概况](http://127.0.0.1:8000/api/v1/market/history/summary)

## 1. 启用与保护

切换前未检测到占用服务端口的 GFI 实例。当前分支 main，保留上阶段未提交文件。此前没有 selection.json，基础库为原查询目标。在 data/research/backups/before-phase934.json 记录原配置不存在及 base 恢复信息。核对快照清单校验值、v3 结构契约、源文件标识、父版本、数据库 SHA256、数据库记录和质量报告，通过现有 research.select 的排他锁和确认流程写入指定 ID。再用 research.serving 校验选中路径和文件冻结，启动独立 FastAPI 与 Next.js。项目选择文件及恢复信息均受 Git 忽略。

|核验项|启用前和完成后|
|---|---|
|快照 ID|5ee31d7e02484cc6bfc5bdad5f9938ec|
|快照 SHA256|`7c0202c4ca6059fdfd7a9940d3a046b14fcb64eec10dbc5043549ac03ec75c56`|
|原库 SHA256|`555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121`|
|快照规模|10,478,899 条日 K，5,585 个代码，2,428 个日期，2016-12-27 至 2026-12-25|
|证券资料与身份历史|各 5,589 条|
|质量|validated，partial，未复权 none。导入报告重复、异常、冲突均为 0|
|原正式库|日 K 55,762，证券资料和身份历史各 5,589，复权事件 0，批次及质量报告各 2|

原库仅以只读方式核查，研究服务持有共享维护锁和文件保护句柄，查询连接 read_only。选择值不来自 HTTP 参数。没有开放切换或写入接口。首次尝试后台启动受到本机执行限制，后改用直接运行的终端进程。两个服务仅监听 127.0.0.1，需要保持对应进程运行。

## 2. 查询与计算口径

新增 backend/app/services/analytics/long_history.py，在已有 analytics 路由中提供以下只读能力。

|GET 路由|行为|
|---|---|
|/api/v1/stocks/{thscode}/candles|interval 为 1d、1w 或 1mo。合并 OHLC、量额、实际起止、有效记录数、边界标记和六条均线|
|/api/v1/market/history/trends|同一日期返回成交额、沪深北分项、广度、相邻可比数、跨缺日数和有效覆盖数量|
|/api/v1/market/history/summary|增加运行模式、选中版本、验收状态、最近日线入库时间和官方校验情况|
|/api/v1/indicators/ma|原日线接口扩展到 MA250，限制开始日期时读取最多 249 根有效预热记录|

新序列接口支持 span=1m、3m、6m、1y、3y、5y、10y、all，或用 start_date、end_date 自定义。相对区间以对应数据末日向前减自然月，左开右闭。自定义按实际周期末日双端包含，先用截止日截断日线，起始所在周或月可包含起始日前同周期的数据。参数冲突、非法代码、未知参数和超限页长拒绝。每页最多 1,000 条，页面逐页读取并核对 total，表格另按 30 根分页。请求切换后旧结果不得更新当前页面。

A 股交易日按上海零点处理。按单股先过滤无效记录，周一至周日归周，自然月归月。取第一根有效开盘、最高、最低、末根收盘，量额求和，缺少日期不补。周期首尾未达到相应工作日边界时标记 incomplete，遇节假日可能保守标记，不能据此判断停牌。末月截至 2026-12-25，已显示边界提示。

MA5、10、20、60、120、250 在后端按同一证券和同一周期的有效收盘价做算术平均，保留八位小数。先聚合及计算，再筛选显示区间和分页。样本不足返回 null。月 K 只有 121 根，无法生成 MA250。未复权行情受公司行为影响，不代表投资收益。

## 3. 前端与数据质量

沿用现有搜索、资料卡、导航、Next.js 和 ECharts。个人模式使用本地历史数据，不请求线上指数。个股支持周期、跨度、日期区间、均线开关、扩大和 Escape 还原、滚轮缩放、拖动及底部滑块。价格和成交量联动，十字光标展示 OHLC、量额和启用的均线。红涨绿跌。历史明细展示六条均线，加载、无数据及异常均有提示。

市场总览展示样本总成交额、交易所对比、历史涨跌平分布和实际有效行情数量。以上一条有效日线比较，区分相邻有记录日和跨缺口比较。2026-12-25 实测有效 5,577，相邻可比 5,572，跨缺口 4，缺前收 1。历史接口保留 5,589 候选参考字段，界面不将其用作历史实际上市总数。历史覆盖和退市证券范围未独立核实，存在幸存者偏差。官方校验 unavailable，本地哈希只能验证文件完整性。

运行面板由实际服务状态及数据库汇总生成。最近入库时间取相关批次时间，区别于交易日期和页面刷新。摘要和聚合按每次启动的只读快照实例隔离，锁内首次计算，后续在内存按区间分页。切换时清除缓存，原始日线不做降采样。普通生产入口没有启用个人模式缓存。

## 4. 实际性能与正确性

对已启用快照用本地 HTTP 顺序计时，含解析与所有分页。第一次查询前未清系统磁盘缓存。两次观测不代表长期分位值。

|查询|首次毫秒|重复毫秒|返回|
|---|---:|---:|---:|
|市场趋势十年|4486.3|36.8|2,428|
|市场趋势近一年，缓存已有|5.3|4.0|242|
|600519.SH 十年日 K 及六均线|244.5|229.4|2,428|
|同股十年周 K 及六均线|55.6|54.4|512|
|同股十年月 K 及六均线|50.4|45.6|121|

十年市场趋势复用后节省约 99% 的本次请求时间。首次仍要全历史计算，每个服务进程各有缓存。9.3.3 的日 K 单项首查 214.34 毫秒，原均线单独请求 194.78 毫秒。本次合并返回，字段和测试环境不同，不作为严格同条件加速比。原广度、成交额、覆盖率分别约 1.92、2.33、0.61 秒，只返回首 1,000 条。

独立将贵州茅台实际日线按 ISO 周和自然月分组，对全部日周月 OHLC、量额和六条均线重新计算核对。三种周期总数及逐根结果通过。另验证十年分页日期唯一，首末日期符合实际数据。

## 5. 测试与运行截图

- 原 178 项 Python 测试全部通过，93.790 秒。新增 test_long_history.py 的 13 项独立通过，3.564 秒，共 191 项。覆盖选中版本、只读、损坏后原选择保留、恢复 base、周期聚合、预热、分页、异常和质量。恢复演练在临时目录完成，未回切实际运行版本。
- TypeScript、ESLint、Next.js 16.5.3 生产构建通过。状态查询直接返回带时区对象时本机缺少 pytz，已改为读取毫秒时间戳，在浏览器按上海时间展示，未新增依赖。
- 新增独立浏览器脚本 tests/long_history_browser.cjs，使用本机已有 playwright-core 和 Chrome，运行时传入模块目录和浏览器程序路径。实测十年日周月切换、缩放与拖动、扩大和还原、MA 开关、连续切换、日期筛选、无数据 404、市场十年和质量提示。390 × 844 视口两页无整页横向溢出。仅模拟手机尺寸，未在实体手机测试触控。市场和周 K、十字光标、手机截图保存在本次交付附件目录，未纳入仓库。

## 6. v0.9.3 提交前清单

当前正式版本仍为 v0.9.2。以下为工作区 50 个候选，含此前阶段，21 个已修改和 29 个待跟踪。未执行暂存、提交、推送或创建标签。根目录个人网站四个文件无变更。git diff --check 通过。检查忽略规则、已跟踪文件及候选文本，未发现应提交范围内的真实库、备份、原件、凭据、签名地址、真实请求标识或个人用户路径。规则扫描不能识别所有可能编码。实际选择、研究清单、密钥和服务运行文件不在清单内。

- `.gitignore`
- `gfi-terminal/backend/app/api/routes/analytics.py`
- `gfi-terminal/backend/app/local_research.py`
- `gfi-terminal/backend/app/main.py`
- `gfi-terminal/backend/app/services/analytics/analytics_utils.py`
- `gfi-terminal/backend/app/services/analytics/indicator_service.py`
- `gfi-terminal/backend/app/services/analytics/long_history.py`
- `gfi-terminal/backend/app/services/data_warehouse/__main__.py`
- `gfi-terminal/backend/app/services/data_warehouse/duckdb_manager.py`
- `gfi-terminal/backend/app/services/data_warehouse/import_service.py`
- `gfi-terminal/backend/app/services/data_warehouse/maintenance.py`
- `gfi-terminal/backend/app/services/data_warehouse/parquet_reader.py`
- `gfi-terminal/backend/app/services/data_warehouse/publisher.py`
- `gfi-terminal/backend/app/services/data_warehouse/reconciliation.py`
- `gfi-terminal/backend/app/services/data_warehouse/recovery.py`
- `gfi-terminal/backend/app/services/data_warehouse/research.py`
- `gfi-terminal/backend/app/services/data_warehouse/revision.py`
- `gfi-terminal/backend/app/services/data_warehouse/schema_manifest.py`
- `gfi-terminal/backend/app/services/data_warehouse/schema_v3.json`
- `gfi-terminal/backend/app/services/data_warehouse/stock_catalog.py`
- `gfi-terminal/backend/app/services/data_warehouse/validation_service.py`
- `gfi-terminal/backend/requirements.txt`
- `gfi-terminal/docs/DATA_IMPORT_IMPLEMENTATION.md`
- `gfi-terminal/docs/PHASE9_3_1_1_SECURITY_AUDIT.md`
- `gfi-terminal/docs/PHASE9_3_1_2_REMEDIATION.md`
- `gfi-terminal/docs/PHASE9_3_1_3_SECURITY_REAUDIT.md`
- `gfi-terminal/docs/PHASE9_3_1_4_REMEDIATION.md`
- `gfi-terminal/docs/PHASE9_3_1_5_LOCAL_RESEARCH_MODE.md`
- `gfi-terminal/docs/PHASE9_3_1_IMPORT_SAFETY.md`
- `gfi-terminal/docs/PHASE9_3_2_HISTORICAL_DATA_VALIDATION.md`
- `gfi-terminal/docs/PHASE9_3_3_FULL_HISTORY_IMPORT.md`
- `gfi-terminal/docs/PHASE9_3_4_LONG_TERM_RESEARCH.md`
- `gfi-terminal/docs/PROJECT_ARCHITECTURE.md`
- `gfi-terminal/frontend/src/app/globals.css`
- `gfi-terminal/frontend/src/app/page.tsx`
- `gfi-terminal/frontend/src/app/stocks/page.tsx`
- `gfi-terminal/frontend/src/components/Chart.tsx`
- `gfi-terminal/frontend/src/components/RangePicker.tsx`
- `gfi-terminal/frontend/src/lib/api.ts`
- `gfi-terminal/frontend/src/lib/format.ts`
- `gfi-terminal/tests/approval_fixture.py`
- `gfi-terminal/tests/capacity_synthetic.py`
- `gfi-terminal/tests/long_history_browser.cjs`
- `gfi-terminal/tests/test_historical_snapshot.py`
- `gfi-terminal/tests/test_import_safety.py`
- `gfi-terminal/tests/test_long_history.py`
- `gfi-terminal/tests/test_publication.py`
- `gfi-terminal/tests/test_remediation.py`
- `gfi-terminal/tests/test_research.py`
- `gfi-terminal/tests/test_warehouse.py`

## 7. 恢复与后续

停止个人研究后端，等待锁释放，在 gfi-terminal/backend 执行下列命令，核对基础库摘要，输入 base 确认。该过程仅更新选择文件。

```powershell
.venv\Scripts\python.exe -m app.services.data_warehouse.research select base
.venv\Scripts\python.exe -m uvicorn app.local_research:app --host 127.0.0.1 --port 8000 --lifespan on
```

再次选择十年快照时停服并将 select 的参数改为完整快照 ID。需要重启前端时在 frontend 运行 `npm run start -- -H 127.0.0.1 -p 3000`。配置缺失或损坏时服务保持拒绝启动，先核验版本再选择。不要直接替换任何数据库文件。

下一阶段建议补入历史证券资格和权威交易日历以改善周期标记，独立验证公司行为与复权口径，再考虑技术分析引擎。生产模式仍须完成独立身份及 ACL、审批部署与复审。

## 8. v0.9.3 发布前补充审计

第 6 节列出开发完成时的 50 个候选文件。发布前另核对并脱敏以下四份已有文档，合计 54 个候选文件。

| 文档 | 已移除内容 |
| --- | --- |
| REAL_API_VALIDATION.md | 交易日历明细与个股行情字段的具体返回值 |
| MARKET_OVERVIEW_IMPLEMENTATION.md | 指数行情数值及涨跌停池分页统计值 |
| ANALYTICS_ENGINE_IMPLEMENTATION.md | 逐日广度和成交额、个股收盘价及均线数值 |
| FRONTEND_IMPLEMENTATION.md | 页面实测的指数、市场统计、价格及均线数值 |

### 历史数据授权待核实

上述文档在历史提交 `3447436` 和 `3f4749f` 中含有真实行情及其衍生数值。当前版本只保留技术验证结论、字段说明、统计口径和工程测试记录。历史版本仍可访问，本次未改写提交或旧标签。公开源代码的决定不代表取得金融数据再分发授权。后续应核实数据提供方的授权范围，单独评估历史版本处理方式。原始行情、数据库、快照及凭据继续仅在本地保存。
