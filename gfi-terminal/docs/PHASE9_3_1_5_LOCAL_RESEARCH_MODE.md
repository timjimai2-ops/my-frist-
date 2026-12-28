# GFI Phase 9.3.1.5 个人研究模式与版本化仓库

**结论**　具备在 Windows 上用合规日 K 文件建立独立研究快照并开展小规模验证的条件。生产发布继续封锁。本次未运行实际目录初始化、未选择实际快照、未下载或导入十年文件。

## 运行入口与边界

|入口|数据库及行为|
|---|---|
|现有 `app.main:app`|继续使用 `data/warehouse/gfi.duckdb`，不解析个人选择。原生产维护锁、审批、备份、发布状态机和写入限制保留|
|新增 `app.local_research:app`|独立离线 FastAPI 服务。只接受已验证的本地选择。禁止业务写入，禁用金融接口凭据。复用前端所需路由、跨域配置和原有只读查询服务。在线行情不在离线验证范围内|
|新增 `app.services.data_warehouse.research`|离线构建和选择，未提供前端路径参数、发布或覆盖命令|

个人文件放在 `data/research/`，与正式目录并列，以隔开生产日志、发布根及 ACL。根目录 .gitignore 已忽略该树。duckdb_manager 拒绝把研究快照和备份当工作库。publisher 对研究目录和来自研究目录的候选库增加拒绝检查。个人代码只复用备份、复制、结构及新旧数据校验部分，不调用生产安装、切换或恢复。

## 文件与状态

- `staging/<id>/work/candidate.duckdb` 保存独立工作库、导入作业和续传进度。每个新任务使用随机 32 位十六进制 ID。默认父版本为 base，可显式指定已验收快照。
- `backups/` 保存构建前父库的独立备份和元数据，核对 SHA256、大小、行数、结构和重开结果。
- `snapshots/<id>.duckdb` 以排他新建方式保存已对账的工作库副本。设置文件只读，再次打开，核对摘要、契约、统计和唯一键。文件存在不代表通过。
- `manifests/<id>.json` 保存 snapshot_id、相对 database_path、database_sha256、schema_version、UTC created_at、父版本和摘要、输入文件哈希、清单哈希、批次及备份标识、row_count、stock_count、上海日期 start_date 和 end_date、quality_status、quality_report 及 validation_status。质量报告同时保存在各库的数据质量表。stock_count 按日线不同证券代码计数。
- `selection.json` 仅记录版本标识及摘要，附带校验值。通过同目录临时文件写入、刷新、原子改名保存。没有配置或配置不一致时个人服务启动失败，禁止扫描目录猜测最新版本。

任务从 building 进入 validating，所有检查通过才写 validated。校验或导入异常时尝试记录 rejected，磁盘故障可能使清单停留在上个状态。除 validated 外一律不得选用。中断后仅允许用原父版本和相同文件及清单恢复 building 或 validating。每次重核备份和任务身份，重用原导入器的批次进度。被拒绝的任务、损坏副本或缺失可信记录须排查后另建任务，不自动修复或删除。原始输入及父库需保留。

## 质量约束

仅接收现有 resolve 支持的 DAILY 和 RECENT 未复权日 K 清单。按原导入器使用 PyArrow 分批读取、精度保护、任务审计、事务和 reject_conflicts。重开工作库后检查独立 v3 结构契约，基于父库备份和原文件执行逐批、逐行、主键并集、冲突及批次报告对账。个人模式没有修订授权入口。逐版本只接受一个新任务，重复导入已完成批次不能增加重复日线。重叠行若完全相同可保留原值，冲突立即拒绝。

validated 仅代表这个快照的技术验收。市场覆盖仍为 partial。未证明交易日历完整、证券上市资格或供应商来源真实性。未复权数据不作复权展示。

## 离线操作顺序

以下命令供后续经用户确认后在 `gfi-terminal/backend` 运行。示例占位符应替换为真实清单路径或版本号。现有默认服务不需要执行这些命令。

1. 停止服务。首次使用个人入口时显式登记 base，按提示输入 base。基线摘要已固定为本次核验值。正式库若变化，应先重新审计，禁止直接更新摘要放行。
2. 用已核实的来源清单独立构建，查看返回 ID 对应的清单和质量报告。构建不改变当前选择。
3. 停服后执行 select 并核对摘要，键入完整目标 ID。恢复旧版本时再次选择旧 ID 或 base。启动个人服务时使用必需的 lifespan。运行中共享维护锁阻止选择操作，Windows 文件句柄禁止写入和改名。跳过 lifespan 时请求返回 503。
4. 配置损坏时停服，独立核实目标，重新执行 select。不得通过编辑 JSON 把候选状态改为 validated。

```powershell
.venv\Scripts\python.exe -m app.services.data_warehouse.research select base
.venv\Scripts\python.exe -m app.services.data_warehouse.research build "<manifest.json>"
.venv\Scripts\python.exe -m app.services.data_warehouse.research select <snapshot_id>
.venv\Scripts\python.exe -m uvicorn app.local_research:app --lifespan on --host 127.0.0.1
```

链式扩容使用 build 的 `--parent <旧版本ID>`。中断后从 manifests 查找对应未完成任务，以相同参数加 `--resume <任务ID>`。无自动清理，容量预算须覆盖父库、备份、工作库、快照、源文件、WAL 和临时空间。尚未测量十年文件峰值容量与耗时。

## 验证记录

|检查|结果|
|---|---|
|原有测试独立运行|162/162 通过，78.482 秒|
|新增 tests/test_research.py 独立运行|15/15 通过，15.122 秒|
|总计|177 项通过|
|Python 编译|app 56、scripts 1、tests 11 个文件通过|

实测包括版本创建、跨版本追加与恢复、冲突拒绝、周末拒绝、损坏和缺失配置、未验收状态、确认失败、只读查询、运行中切换拒绝、个人路径发布拒绝、快照复制损坏、验收后篡改、HTTP 写入及数据库路径拒绝。独立子进程抵达验证检查点后由父进程强制终止，再用同一任务恢复成功。磁盘故障通过注入改名异常模拟，未测试真实物理断电。

真实数据兼容演练只对临时恢复副本执行。取一条原有日线作为重叠输入，新快照通过验证，保留 55,762 条日线和 5,584 个实际行情代码，质量 partial。通过临时选择运行 ASGI，股票搜索、600519.SH 详情与日 K、历史摘要、广度、成交额、覆盖率、MA 共 8 个接口均为 HTTP 200。已清理临时目录。未执行浏览器端端到端测试，未修改前端。

## 正式数据库保护

开发前后只读核验 SHA256 均为 `555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121`。证券与日期组合均为 55,762 个，日线行哈希异或均为 2916351310660246382。

|表|开发前|开发后|
|---|---:|---:|
|stock_daily_k|55,762|55,762|
|stock_universe|5,589|5,589|
|stock_identity_history|5,589|5,589|
|stock_adjustment_events|0|0|
|data_import_batches|2|2|
|data_quality_reports|2|2|

## 未关闭的风险

同权限进程可改写本地清单、程序或文件属性。摘要只能帮助识别变化。临时环境验证不证明真实生产令牌隔离。正式目录 ACL、独立发布身份、可信安装、公钥部署、审批密钥保管和首次登记仍待独立验证。不修改系统账户或实际生产权限，不开放生产发布。研究快照不能作为绕过生产复审的渠道。
