# GFI 第三阶段 · 同花顺真实接入验证

2026-12-27 从 backend/.env 重新加载配置后，鉴权通过。通过 FinancialAPIClient 按顺序向 https://fuyao.aicubes.cn 发送两次真实 GET 请求，每个接口一次，无重试。以下时间均为北京时间（UTC+8）。此前 16:35 的预检因配置为空停止，未发送请求。

## 实测结果

| 接口 | 请求时间 | 收到响应 | HTTP | code | message | data.timestamp 转换结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 交易日历 | 16:46:20.375 | 16:46:22.901 | 200 | 0 | success | 2026-12-27 16:46:19.889 |
| 贵州茅台快照 | 16:46:22.905 | 16:46:23.984 | 200 | 0 | success | 2026-12-27 16:46:20 |

两项响应顶层均有 `code`、`message`、`request_id`、`data`。最后一次成功收到数据的时间为 2026-12-27 16:46:23.984。

## 交易日历

[接口文档](https://fuyao.aicubes.cn/docs/api-reference/calendar/) · `GET /api/a-share/calendar/trading-days?start_date=20261214&end_date=20261227`

- request_id 为 `[REDACTED]`。
- data 包含 item、timestamp。item 记录含 date、date_ms。
- 10 个日期均符合 yyyyMMdd，位于查询闭区间内，升序且无重复。

```text
20261214 20261215 20261216 20261217 20261218
20261221 20261222 20261223 20261224 20261225
```

## 贵州茅台快照

[接口文档](https://fuyao.aicubes.cn/docs/api-reference/prices/) · `GET /api/a-share/prices/snapshot?thscodes=600519.SH`

- request_id 为 `[REDACTED]`。
- data 包含 item、timestamp、total。item 只有一条，thscode 与请求一致。

| 已核对字段 | 来源值 |
| --- | --- |
| thscode | 600519.SH |
| last_price | 1531.49 元 |
| price_change_ratio_pct | +0.310463% |
| volume | 2,068,055 股 |
| turnover | 3,166,580,600 元 |

item 还包含 ticker、open_price、high_price、low_price、prev_price、price_change，合计 11 个字段。

查询日 12 月 27 日不在返回的交易日清单内。timestamp 表示快照数据就绪时间，记录中没有逐笔成交时间。不能据此认定为当日实时成交，也未核实该价格是否等于 12 月 25 日收盘价。

## 权限、检查与下一步

本次账户可查询上述区间的交易日历和指定单股快照。未遇到鉴权、权限或限流错误。其他接口、历史范围、批量上限、秒限额及日配额尚未实测。五项离线自动化测试与 Python 编译检查均通过，离线结果未用作行情数据。

下一阶段建议在交易时段核验快照更新频率，另用获授权的不复权日线对照最近交易日收盘价。界面分别标注快照就绪时间和交易日期。

在 backend 目录手动执行下列命令会重新消耗接口额度。日历失败或数据校验未通过时，脚本停止后续请求。

```powershell
.venv/Scripts/python.exe -X utf8 scripts/test_financial_api.py
```
