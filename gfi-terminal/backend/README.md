# GFI China A-Share Intelligence 后端

在 backend 目录运行。开发环境使用 Python 3.12 和 uv，依赖只装在本目录的 .venv。首次建立环境时执行以下 PowerShell 命令，已安装可跳过。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
```

## 本地配置和启动

缺少密钥时可正常启动并查看状态。需要配置时，仅在没有 .env 的情况下复制模板。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

在编辑器内填写 GFI_FINANCIAL_API_KEY 等号右侧的值，保存后重启。系统环境变量优先于 backend/.env。不要修改模板、粘贴密钥到命令行、打印环境或提交 .env。Git 忽略规则按文件名匹配，提交前仍要检查变更。

```powershell
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

- [健康检查](http://127.0.0.1:8000/api/v1/health) 只反映进程可响应。
- [系统信息](http://127.0.0.1:8000/api/v1/system/info) 返回名称、版本、运行状态和 financial_api_configured。布尔值仅表示有非空配置，不验证授权。
- [本地接口文档](http://127.0.0.1:8000/docs) 展示 FastAPI 路由。按 Ctrl+C 停止。

## 内部客户端

app/core 管理配置和日志，app/api/routes 提供状态接口。app/services/financial_api 中的 FinancialAPIClient 接受 Settings。异步方法 trading_days 可省略两个日期，或成对传入 datetime.date，按[官方交易日历](https://fuyao.aicubes.cn/docs/api-reference/calendar/)生成 start_date、end_date。仅向官方 HTTPS 地址发送 X-api-key，不跟随重定向。连接超时 5 秒，其余 HTTPX 阶段超时 10 秒。

成功保留完整 JSON 信封。FinancialAPIError.kind 区分 configuration、transport、http、business、protocol。收到响应时保留 HTTP 状态、可解析的业务码及替换密钥明文后的正文，仅供内部排错。禁止记录或向前端转发请求头、原始正文及完整异常对象。429 不自动重试。启动和两个状态接口均不触发上游访问。后续接入见[验收计划](../docs/API_INTEGRATION_PLAN.md)。

## 离线检查

```powershell
.venv/Scripts/python.exe -m compileall -q app ../tests
.venv/Scripts/python.exe -m unittest discover -s ../tests -v
uv pip check --python .venv/Scripts/python.exe
```

测试使用 HTTPX 模拟上游，不消耗同花顺账户额度。
