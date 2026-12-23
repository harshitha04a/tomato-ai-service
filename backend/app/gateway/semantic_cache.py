import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis
from app.models.entities import SemanticCache


logger = logging.getLogger(__name__)
settings = get_settings()


class SemanticCacheService:

    def __init__(self):
        self._model = None
        self._model_lock = asyncio.Lock()

    async def _get_model(self):
        if self._model is not None:
            return self._model

        async with self._model_lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = await asyncio.to_thread(
                    SentenceTransformer,
                    settings.embedding_model,
                    device="cpu",
                )

        return self._model

    async def _embed(self, text: str) -> list[float]:
        model = await self._get_model()

        vector = await asyncio.to_thread(
            model.encode,
            text,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        embedding = vector.tolist()

        if len(embedding) != settings.embedding_dimensions:
            raise ValueError(
                "Embedding dimensions do not match the database vector size."
            )

        return embedding

    async def _increment_metric(
        self,
        team_id: str,
        metric: str,
    ) -> None:
        try:
            redis = await get_redis()
            key = f"tomato:semantic_cache:{metric}:{team_id}"

            await redis.incr(key)
            await redis.expire(key, 60 * 60 * 24 * 30)

        except Exception:
            logger.warning(
                "Could not update semantic cache metric: %s",
                metric,
                exc_info=True,
            )

    async def _cleanup_expired(self, db: AsyncSession) -> None:
        """Run at most hourly per process cluster using a Redis lease."""
        try:
            redis = await get_redis()
            acquired = await redis.set(
                "tomato:semantic_cache:cleanup_lease",
                "1",
                ex=3600,
                nx=True,
            )
            if acquired:
                await db.execute(
                    delete(SemanticCache).where(
                        SemanticCache.expires_at <= datetime.now(timezone.utc)
                    )
                )
        except Exception:
            # A failed DELETE can leave the SQLAlchemy transaction aborted.
            try:
                await db.rollback()
            except Exception:
                pass
            # Cache cleanup is best-effort and must never block inference.
            logger.debug("Semantic cache cleanup skipped.", exc_info=True)

    async def get(
        self,
        db: AsyncSession,
        *,
        team_id,
        model_name: str,
        query_text: str,
    ) -> dict[str, Any] | None:

        if not settings.semantic_cache_enabled:
            return None

        try:
            embedding = await self._embed(query_text)
            now = datetime.now(timezone.utc)

            distance = SemanticCache.query_embedding.cosine_distance(
                embedding
            )

            statement = (
                select(SemanticCache, distance.label("distance"))
                .where(
                    SemanticCache.team_id == team_id,
                    SemanticCache.model_name == model_name,
                    SemanticCache.expires_at > now,
                )
                .order_by(distance)
                .limit(1)
            )

            result = await db.execute(statement)
            row = result.first()

            if row is not None:
                entry, cosine_distance = row
                similarity = 1.0 - float(cosine_distance)

                if similarity >= settings.semantic_cache_similarity_threshold:
                    await self._increment_metric(
                        str(team_id),
                        "hits",
                    )
                    return entry.cached_response

            await self._increment_metric(str(team_id), "misses")
            return None

        except Exception:
            logger.warning(
                "Semantic cache lookup failed; bypassing cache.",
                exc_info=True,
            )

            try:
                await db.rollback()
            except Exception:
                pass

            return None

    async def set(
        self,
        db: AsyncSession,
        *,
        team_id,
        model_name: str,
        query_text: str,
        response: dict[str, Any],
    ) -> None:

        if not settings.semantic_cache_enabled:
            return

        try:
            embedding = await self._embed(query_text)

            await self._cleanup_expired(db)

            entry = SemanticCache(
                team_id=team_id,
                query_text=query_text,
                query_embedding=embedding,
                cached_response=response,
                model_name=model_name,
                expires_at=(
                    datetime.now(timezone.utc)
                    + timedelta(
                        seconds=settings.semantic_cache_ttl_seconds
                    )
                ),
            )

            db.add(entry)
            await db.commit()

        except Exception:
            logger.warning(
                "Semantic cache write failed; continuing without cache.",
                exc_info=True,
            )

            try:
                await db.rollback()
            except Exception:
                pass

    async def stats(self, team_id) -> dict[str, int]:
        try:
            redis = await get_redis()

            hits = int(
                await redis.get(
                    f"tomato:semantic_cache:hits:{team_id}"
                ) or 0
            )
            misses = int(
                await redis.get(
                    f"tomato:semantic_cache:misses:{team_id}"
                ) or 0
            )

            total = hits + misses

            return {
                "hits": hits,
                "misses": misses,
                "requests": total,
                "hit_rate_percent": (
                    round(hits / total * 100, 2)
                    if total
                    else 0
                ),
            }

        except Exception:
            logger.warning(
                "Could not read semantic cache metrics.",
                exc_info=True,
            )

            return {
                "hits": 0,
                "misses": 0,
                "requests": 0,
                "hit_rate_percent": 0,
            }


semantic_cache = SemanticCacheService()