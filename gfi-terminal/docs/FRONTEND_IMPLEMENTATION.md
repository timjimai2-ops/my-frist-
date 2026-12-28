# GFI 第八阶段 · A 股研究终端前端

2026-12-27 在本机 Windows 验收。打开 [市场总览](http://localhost:3000/) 或 [600519.SH 日 K](http://localhost:3000/stocks?code=600519.SH)。首页上方是指数快照，历史图表和个股页面来自本地未复权日线。两者的时间范围独立。

## 启动

在两个 PowerShell 窗口中分别从仓库根目录开始，依次运行以下命令。现有后端虚拟环境和前端依赖均已安装。已启动时无需重复执行。

**窗口一 · FastAPI**

```powershell
Set-Location '.\gfi-terminal\backend'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

**窗口二 · Next.js**

```powershell
Set-Location '.\gfi-terminal\frontend'
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8000'
npm run dev -- --hostname localhost --port 3000
```

新工作区在前端目录先执行 `npm ci`，后端环境见 [backend/README.md](../backend/README.md)。用 Ctrl+C 分别停止服务。后端若未启动，先检查 [健康接口](http://127.0.0.1:8000/api/v1/health)，恢复服务后点击页面的刷新按钮。仅指数需要后端访问上游。前端公开变量仅配置 FastAPI 根地址，不包含认证信息。

## 工程与页面

前端独立放在 `frontend/`，使用 npm 锁文件。本机版本为 Node.js 26.13.1、npm 11.20.0、Next.js 16.5.3、React 和 React DOM 19.3.1、TypeScript 5.9.3、Tailwind CSS 4.3.5、Apache ECharts 6.1.0、echarts-for-react 3.1.0、Lucide React 0.577.0。

| 文件或目录 | 职责 |
| --- | --- |
| `src/app/layout.tsx`、`globals.css` | App Router 布局、深色样式、响应式断点、横向滚动的日线明细表 |
| `src/components/Shell.tsx` | 八模块导航、个股快捷入口、侧栏折叠、手机菜单、北京时间、Ctrl K 搜索、数据说明 |
| `src/app/page.tsx` | 首页。支持 5 或 10 个交易日图表、四个成交额口径、质量面板和手动刷新。`/market` 跳转至首页 |
| `src/app/stocks/page.tsx` | `/stocks?code=600519.SH`。按六位代码及 SH、SZ、BJ 后缀查询，支持沪深京快捷入口、OHLC、量额、均线和逐日明细 |
| `src/app/[module]/page.tsx`、`src/lib/modules.ts` | `/sectors`、`/rotation`、`/technical`、`/capital-flow`、`/financial`、`/ai-research`、`/watchlist` 共用说明页，逐项标明开发中或等待接入 |
| `src/components/Common.tsx`、`Chart.tsx` | 复用加载、错误、质量和刷新控件。客户端按需加载 ECharts 核心、图形和 Canvas 渲染器 |
| `src/lib/api.ts`、`format.ts` | 统一响应类型、请求、数字和北京时间格式。涨红、跌绿、平盘和缺值用中性色，部分覆盖用黄色 |

## 数据路径与统计口径

浏览器仅通过 FastAPI 获取数据。以下均为 `GET /api/v1` 下的相对路径。FastAPI 在 `app/main.py` 仅为 `http://localhost:3000` 和 `http://127.0.0.1:3000` 放行跨域 GET。请求不携带浏览器凭据。

| 接口 | 使用方式 |
| --- | --- |
| `/market/indices` | 读取四个指数的点位、涨跌额、百分数和就绪时间。缺少指数时保留该卡片并提示无快照 |
| `/market/history/breadth?recent=10` | 最新可比样本的涨跌分布环图、比率及按日堆叠柱图。首日缺前收盘价，保留 null 和日期空位 |
| `/market/history/turnover?recent=10` | 合计、沪市、深市和北交所的样本折线。人民币元除以一亿显示为亿元。变动百分比直接取后端相邻交易日共同有效股票的结果 |
| `/market/history/coverage?recent=1` | 最新日有效记录数、历史候选代码数和对应覆盖率 |
| `/market/history/summary` | 新增只读接口。原五个历史接口无法提供全库唯一股票数。按原始日线表查询总行数、去重股票数、日期范围、来源和复权方式。空库返回 404，库不可用返回 503 |
| `/stocks/{thscode}/daily-k?recent=10` | 同一组原始日 K 用于卡片、蜡烛、成交量柱和明细。蜡烛颜色比较当日开收，成交量图以万股表示，明细以股和元表示 |
| `/indicators/ma?thscode={thscode}&recent=10` | 按交易日期对齐 MA5、MA10。预热不足时保留空值，图上不补零。十条有效日线仅有一个 MA10 点 |

已检查 `/market/overview` 的组合响应及不可用分支。该接口会触发额外的上游样本采集，首页只请求独立指数接口和四个本地历史接口。历史统计复用后端原有算法。前端合并相同的在途请求，不轮询，超时为 15 秒。错误按板块展示，处理 HTTP 错误、业务不可用、空数组、超时和网络中断。指数暂不可用时历史分析仍可使用。

指数卡的就绪时间来自 `data_timestamp`。后端获取时间取各自的 `fetched_at`，页面刷新时间来自浏览器收到响应的时间。历史数据日期取 `trading_date`。这次指数交易日期为空，无法据此判断实时交易时间。未复权价格可能受公司行为影响，缺失记录原因尚未确认。

## 实测结果

- 四个指数快照均能在卡片中按界面精度展示。已区分快照就绪时间与尚未核实的交易日期。
- 本地 DuckDB 共有 55,762 条日线，覆盖 5,584 只股票，区间为 2026-12-14 至 2026-12-25。质量为 **partial**，复权标记为 **none**。开发前后正式数据库文件 SHA256 一致。
- 候选覆盖率、涨跌平家数及涨跌比与后端结果一致。历史候选范围不能代替当日实际上市范围。
- 样本成交额合计和沪深北分项按亿元显示。相邻交易日的变化率使用共同有效样本。
- 沪深北个股日线展示通过。已核对贵州茅台收盘价、MA5、MA10 的页面显示与接口结果一致。

| 验收项 | 结果 |
| --- | --- |
| `npm run typecheck`、`npm run lint`、`npm run build` | 全部通过。开发服务 3000 和 FastAPI 8000 已联通 |
| Python 单元测试 | 68 项通过，含新增的仓库摘要测试。自动化测试隔离上游访问 |
| Chrome + Playwright 桌面联调 | 四张指数卡、环图、历史柱图和成交额曲线正常。切换 5/10 日、切换交易所和折叠侧栏后，首页累计请求仍为 5 个 |
| 个股联调 | 全局搜索、沪深京代码切换、K 线悬停、量柱、均线、明细及预热空值通过 |
| 异常与恢复 | 999999.SH 返回真实 404 并显示空状态。非法代码在前端拦截。浏览器阻断 API 后两页均显示断连提示，解除后个股页刷新恢复 |
| 导航、布局和跨域 | 七个待接入页面均能切换。检查 320 至 1440 像素的手机、平板和桌面视口，无整页横向溢出。两个允许来源均通过，外部测试来源未获跨域许可 |

浏览器联调在本机 Chrome 上完成，移动端使用视口模拟。尚未做实体手机及其他浏览器验收。前端浏览器检查为本次联调，未作为常驻测试依赖加入工程。

## 下一步

先提供本地股票代码与名称的查询接口，再开放名称搜索。补充历史日线及证券资格、停复牌资料，复核覆盖率和均线预热长度。指数交易日期获得可靠依据后再增加交易状态提示。板块、行业及资金模块需先核实分类、授权和字段口径。
