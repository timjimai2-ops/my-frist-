class FinancialAPIError(Exception):
    """Only the safe summary is suitable for logs. Keep body internal."""

    def __init__(self, kind: str, *, status: int | None = None,
                 code: int | None = None, body: str | None = None):
        self.kind = kind
        self.status = status
        self.code = code
        self.body = body
        if kind == "configuration":
            super().__init__("Set GFI_FINANCIAL_API_KEY before using the Financial API")
        else:
            super().__init__(f"Financial API {kind} error (HTTP {status}, code {code})")
