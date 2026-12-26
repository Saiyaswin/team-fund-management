from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.config import Settings
from app.db.engine import build_engine
from app.modules.identity.web import install


class Health(BaseModel):
    status: Literal["ok", "unavailable"]


def create_app(settings: Settings | None = None, *, engine_factory=None, ready_check=None) -> FastAPI:
    settings = settings or Settings()
    if settings.db_enabled:
        settings.require_target("web")

    @asynccontextmanager
    async def lifespan(api):
        engine = engine_factory() if engine_factory else (build_engine(settings) if settings.db_enabled else None)
        api.state.engine = engine
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    local = settings.app_env in ("development", "test")
    api = FastAPI(title="TeamFund API", version="0.1.0", lifespan=lifespan,
                  openapi_url="/openapi.json" if local else None, redoc_url=None)

    @api.get("/health", tags=["Operations"], summary="Check API liveness")
    def health() -> Health:
        """Returns OK without opening a database connection."""
        return Health(status="ok")

    @api.get("/ready", tags=["Operations"], summary="Check database readiness",
             responses={503: {"model": Health, "description": "Database unavailable"}})
    def ready(request: Request) -> Health:
        engine = request.app.state.engine
        if engine is not None:
            try:
                with engine.connect() as conn:
                    if ready_check:
                        ready_check(conn)
                    if conn.exec_driver_sql("SELECT 1").scalar_one() == 1:
                        return Health(status="ok")
            except Exception:
                # Never expose driver errors or connection details on a public probe.
                pass
        return JSONResponse({"status": "unavailable"}, status_code=503)

    if local:
        install(api, enabled=settings.db_enabled)
    return api
