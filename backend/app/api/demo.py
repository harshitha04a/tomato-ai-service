"""Restricted self-service recruiter demo provisioning."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import secrets

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import Depends

from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import generate_api_key, hash_api_key
from app.models.entities import APIKey, Team

router = APIRouter(prefix="/api/demo", tags=["Recruiter Demo"])

@router.post("/workspace")
async def create_demo_workspace(request: Request, db: AsyncSession = Depends(get_db)):
    """Create a short-lived, low-quota isolated demo team and return its key once."""
    if not settings.demo_workspace_enabled:
        raise HTTPException(status_code=404, detail="Demo workspace is not enabled")
    client_ip = request.client.host if request.client else "unknown"
    # Redis-backed IP throttle: maximum three workspace creations per hour.
    redis = await get_redis()
    bucket = f"tomato:demo:provision:{client_ip}"
    count = await redis.incr(bucket)
    if count == 1:
        await redis.expire(bucket, 3600)
    if count > settings.demo_workspace_ip_hourly_limit:
        raise HTTPException(status_code=429, detail="Demo workspace creation limit reached. Try again later.")
    raw_key = generate_api_key()
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.demo_workspace_ttl_hours)
    suffix = secrets.token_hex(5)
    team = Team(
        name=f"recruiter-demo-{suffix}",
        rpm_limit=settings.demo_workspace_rpm,
        budget_inr=Decimal(str(settings.demo_workspace_budget_inr)),
        token_budget=settings.demo_workspace_token_budget,
        blocked_topics=settings.demo_workspace_blocked_topics,
        routing_strategy=settings.default_routing_strategy,
    )
    db.add(team)
    await db.flush()
    db.add(APIKey(
        team_id=team.id,
        name="recruiter-demo-key",
        key_prefix=raw_key[:16],
        key_hash=hash_api_key(raw_key),
        rpm_limit=settings.demo_workspace_rpm,
        expires_at=expires,
    ))
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {
        "api_key": raw_key,
        "team_id": str(team.id),
        "team_name": team.name,
        "expires_at": expires.isoformat(),
        "limits": {
            "requests_per_minute": settings.demo_workspace_rpm,
            "budget_inr": settings.demo_workspace_budget_inr,
            "token_budget": settings.demo_workspace_token_budget,
        },
    }
