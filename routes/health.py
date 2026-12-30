from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from database.postgres_sql import session

router = APIRouter()


@router.get("/live")
@router.get("/health")
async def health_check():
    return {"status": "healthy"}


@router.get("/ready")
async def ready(request: Request, db=Depends(session)):
    await db.execute(text("SELECT 1 FROM financial_metrics LIMIT 0"))
    if request.app.state.cache is not None:
        try:
            await request.app.state.cache.ping()
        except Exception as exc:
            raise HTTPException(503, "Readiness dependency unavailable") from exc
    return {"status": "ready", "azure_enabled": request.app.state.cfg.enable_azure}
