
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import hash_api_key
from app.models.entities import APIKey, Team


bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Identity associated with an authenticated API request."""

    team: Team
    api_key: APIKey


async def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedPrincipal:
    """Authenticate an API key and return its team and key record."""

    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    raw_key = credentials.credentials.strip()

    if not raw_key:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    key_hash = hash_api_key(raw_key)
    now = datetime.now(timezone.utc)

    query = (
        select(Team, APIKey)
        .join(APIKey, APIKey.team_id == Team.id)
        .where(
            APIKey.key_hash == key_hash,
            APIKey.is_active.is_(True),
            Team.is_active.is_(True),
            or_(
                APIKey.expires_at.is_(None),
                APIKey.expires_at > now,
            ),
        )
    )

    result = await db.execute(query)
    row = result.one_or_none()

    if row is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    team, api_key = row

    return AuthenticatedPrincipal(
        team=team,
        api_key=api_key,
    )


async def get_current_team(
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
) -> Team:
    """Compatibility dependency for endpoints requiring only a team."""

    return principal.team
