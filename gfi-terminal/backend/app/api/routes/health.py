from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/system/info")
def system_info(request: Request) -> dict[str, str | bool]:
    app = request.app
    return {
        "name": app.title,
        "version": app.version,
        "status": "ok",
        "financial_api_configured": app.state.settings.configured,
    }
