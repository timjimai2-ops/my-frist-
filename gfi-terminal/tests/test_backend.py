import os
import unittest
from datetime import date
from unittest.mock import patch

import httpx

from app.core.config import Settings
from app.main import create_app
from app.services.financial_api.client import FinancialAPIClient
from app.services.financial_api.exceptions import FinancialAPIError


class BackendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.marker = "test-only-sentinel"
        self.settings = Settings(_env_file=None, financial_api_key=self.marker)

    async def test_status(self):
        for key, configured in [("", False), ("  ", False), (self.marker, True)]:
            with patch.dict(os.environ, GFI_FINANCIAL_API_KEY=key):
                app = create_app(Settings(_env_file=None))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                health = await client.get("/api/v1/health")
                self.assertEqual(health.json(), {"status": "ok"})
                info = await client.get("/api/v1/system/info")
                self.assertEqual(info.status_code, 200)
                self.assertEqual(info.json(), {
                    "name": "GFI China A-Share Intelligence",
                    "version": app.version,
                    "status": "ok",
                    "financial_api_configured": configured,
                })
                self.assertNotIn(self.marker, info.text + health.text + repr(self.settings))

    async def test_missing_key(self):
        client = FinancialAPIClient(Settings(_env_file=None, financial_api_key=""))
        with self.assertRaisesRegex(FinancialAPIError, "GFI_FINANCIAL_API_KEY"):
            await client.trading_days()

    async def test_calendar(self):
        def respond(request):
            self.assertEqual(request.url.host, "fuyao.aicubes.cn")
            self.assertEqual(request.url.path, "/api/a-share/calendar/trading-days")
            self.assertEqual(dict(request.url.params), {
                "start_date": "20260101", "end_date": "20260102"
            })
            self.assertEqual(request.headers["X-api-key"], self.marker)
            return httpx.Response(200, json={"code": 0, "data": {"item": []}})

        client = FinancialAPIClient(self.settings, transport=httpx.MockTransport(respond))
        result = await client.trading_days(date(2026, 1, 1), date(2026, 1, 2))
        self.assertEqual(result["data"]["item"], [])
        with self.assertRaises(ValueError):
            await client.trading_days(date.today())
        with self.assertRaises(ValueError):
            await client._get("https://example.invalid/api/", {})

    async def test_snapshot_contract(self):
        def respond(request):
            self.assertEqual(request.url.path, "/api/a-share/prices/snapshot")
            self.assertEqual(dict(request.url.params), {"thscodes": "600519.SH"})
            return httpx.Response(200, json={"code": 0, "data": {"item": []}})

        client = FinancialAPIClient(self.settings, transport=httpx.MockTransport(respond))
        result = await client.stock_snapshot("600519.SH")
        self.assertNotIn(self.marker, client.redact("request_id " + self.marker))
        self.assertEqual(result["code"], 0)
        self.assertEqual(client.last_status, 200)

    async def test_errors_and_redaction(self):
        for status, body, kind in [
            (429, self.marker, "http"),
            (302, "", "http"),
            (200, '{"code":2001,"message":"' + self.marker + '"}', "business"),
            (200, "not-json", "protocol"),
            (200, "{}", "protocol"),
            (0, "", "transport"),
        ]:
            def respond(request):
                if not status:
                    raise httpx.ReadTimeout(self.marker)
                return httpx.Response(status, text=body)

            client = FinancialAPIClient(self.settings, transport=httpx.MockTransport(respond))
            with self.assertLogs("gfi", level="WARNING") as logs:
                with self.assertRaises(FinancialAPIError) as caught:
                    await client.trading_days()
            error = caught.exception
            self.assertEqual(error.kind, kind)
            self.assertNotIn(self.marker, repr(vars(error)) + str(error) + str(logs.output))
            if status:
                self.assertEqual(error.status, status)
                self.assertEqual(error.body, body.replace(self.marker, "[REDACTED]"))
            if kind == "business":
                self.assertEqual(error.code, 2001)
