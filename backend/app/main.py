
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_database
from app.core.redis import close_redis, get_redis
from app.api.evaluations import router as evaluations_router
from app.api.agents import router as agents_router
from app.api.eval import router as eval_router
from app.api.prompts import router as prompts_router
from app.gateway.routes import router as gateway_router
from app.providers.registry import provider_registry

from app.api.traces import router as traces_router
from app.api.demo import router as demo_router
from app.api.workspace import router as workspace_router
from app.api.admin import router as admin_router
from app.api.mcp import router as mcp_router
from app.workers.trace_worker import (
    start_trace_worker,
    stop_trace_worker,
)
from app.workers.eval_worker import (
    start_evaluation_worker,
    stop_evaluation_worker,
)
app = FastAPI(
    title=settings.app_name,
    description=(
        "An AI-first LLM gateway with intelligent routing "
        "and governance."
    ),
    version=settings.app_version,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(gateway_router)
app.include_router(eval_router)
app.include_router(prompts_router)
app.include_router(evaluations_router)
app.include_router(traces_router)
app.include_router(agents_router)
app.include_router(demo_router)
app.include_router(workspace_router)
app.include_router(admin_router)
app.include_router(mcp_router)


@app.middleware("http")
async def stamp_request_start(request: Request, call_next):
    request.state.gateway_received_at = time.perf_counter()
    return await call_next(request)


@app.get("/", tags=["Platform"])
async def root():
    return {
        "name": "Tomato AI Platform",
        "version": settings.app_version,
        "status": "running",
    }


@app.get("/health", tags=["Health"])
async def health():
    """Readiness check for the API, PostgreSQL, and Redis dependencies."""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        redis = await get_redis()
        await redis.ping()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "unhealthy",
                "service": "tomato-api",
                "reason": type(exc).__name__,
            },
        ) from exc

    return {
        "status": "healthy",
        "service": "tomato-api",
        "dependencies": {
            "postgres": "healthy",
            "redis": "healthy",
        },
    }


@app.get("/api/eval/providers", tags=["Evaluation"])
async def get_providers():
    return {
        "providers": provider_registry.list_providers()
    }
@app.on_event("startup")
async def start_background_workers():
    if settings.trace_worker_enabled:
        start_trace_worker()
    if settings.evaluation_worker_enabled:
        start_evaluation_worker()


@app.on_event("shutdown")
async def stop_background_workers():
    await stop_trace_worker()
    await stop_evaluation_worker()
    await close_redis()
    await close_database()