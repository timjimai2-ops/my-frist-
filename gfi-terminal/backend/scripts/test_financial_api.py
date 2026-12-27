"""Run manually to validate two live requests. Never log upstream bodies."""
import asyncio
import io
import json
import logging
import re
import sys
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings
from app.services.financial_api.client import FinancialAPIClient
from app.services.financial_api.exceptions import FinancialAPIError

SH = timezone(timedelta(hours=8))
STOCK = "600519.SH"


class FileSettings(Settings):
    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings,
                                   dotenv_settings, file_secret_settings):
        return (dotenv_settings,)


def now():
    return datetime.now(SH)


def validate(payload, calendar, start, end):
    data = payload["data"]
    for label, obj in (("响应", payload), ("data", data)):
        print(label, "字段", sorted(k for k in obj if re.fullmatch(r"[a-z_]{1,40}", k)))
    rows = data["item"]
    if not isinstance(rows, list):
        raise ValueError
    fields = sorted({k for row in rows for k in row if re.fullmatch(r"[a-z_]{1,40}", k)})
    print("item字段", fields, "记录数", len(rows))
    stamp = data.get("timestamp")
    if isinstance(stamp, int):
        print("数据时间", datetime.fromtimestamp(stamp / 1000, SH).isoformat())
    else:
        print("数据时间缺失")
    if calendar:
        dates = [row["date"] for row in rows]
        for value in dates:
            if not re.fullmatch(r"[0-9]{8}", value):
                raise ValueError
            if not start <= datetime.strptime(value, "%Y%m%d").date() <= end:
                raise ValueError
        print("日期格式 yyyyMMdd 校验通过", dates)
        return bool(dates) and dates == sorted(set(dates))
    if len(rows) != 1 or rows[0].get("thscode") != STOCK:
        return False
    print(STOCK, "来源快照，不代表实时行情")
    for name in ("last_price", "price_change_ratio_pct", "volume", "turnover"):
        value = rows[0].get(name)
        print(name, value if type(value) in (int, float) else "缺失或非数值")
    return type(stamp) is int and all(
        type(rows[0].get(k)) in (int, float)
        for k in ("last_price", "price_change_ratio_pct", "volume")
    )


def metadata(payload):
    message = payload.get("message")
    # Free-form errors may echo authentication details.
    if message not in (None, "", "OK", "ok", "success", "Success", "成功", "请求成功"):
        message = "已隐藏非标准消息"
    rid = payload.get("request_id")
    print("message", message, "request_id",
          rid if isinstance(rid, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", rid) else "缺失或已隐藏")


async def main():
    logging.disable(logging.CRITICAL)
    settings = FileSettings()
    if not settings.configured:
        print("停止：backend/.env 未配置 GFI_FINANCIAL_API_KEY，未发送请求。")
        return 2
    client = FinancialAPIClient(settings)
    output = io.StringIO()
    with redirect_stdout(output):
        result = await check_endpoints(client)
    print(client.redact(output.getvalue()), end="")
    return result


async def check_endpoints(client):
    end = now().date()
    start = end - timedelta(days=13)
    print("配置已加载，待验证鉴权。交易日历区间", start, end)
    for calendar in (True, False):
        print("请求", "交易日历" if calendar else STOCK, now().isoformat())
        try:
            if calendar:
                payload = await client.trading_days(start, end)
            else:
                payload = await client.stock_snapshot(STOCK)
        except FinancialAPIError as error:
            print("失败", now().isoformat(), error.kind, "HTTP", error.status, "code", error.code)
            try:
                envelope = json.loads(error.body or "{}")
                if isinstance(envelope, dict):
                    metadata(envelope)
            except ValueError:
                pass
            return 1
        print("收到响应", now().isoformat(), "HTTP", client.last_status, "code", payload["code"])
        metadata(payload)
        try:
            valid = validate(payload, calendar, start, end)
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            valid = False
        print("验证成功" if valid else "业务成功，但数据校验失败")
        if not valid:
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except Exception as exc:
        print("验证中止", type(exc).__name__, "错误详情已隐藏")
        sys.exit(1)
