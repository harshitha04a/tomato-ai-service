"""Durable Redis-backed evaluation job worker."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.api.dependencies import AuthenticatedPrincipal
from app.api.evaluations import execute_evaluation
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import close_redis, get_redis
from app.models.entities import (
    APIKey,
    EvaluationDataset,
    EvaluationJob,
    EvaluationRun,
    PromptVersion,
    Team,
)

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task | None = None


async def _fail_job(job_id: uuid.UUID, message: str) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(EvaluationJob, job_id)
        if job is None:
            return
        job.status = "failed"
        job.error = message[:2000]
        job.completed_at = datetime.now(timezone.utc)
        for value in job.run_ids or []:
            run = await db.get(EvaluationRun, uuid.UUID(value))
            if run is not None and run.status in {"pending", "running"}:
                run.status = "failed"
                run.results = [{"status": "failed", "error": message[:1000]}]
                run.completed_at = job.completed_at
        await db.commit()


async def _process_job(job_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(EvaluationJob, job_id)
        if job is None or job.status in {"completed", "partial_failed", "failed"}:
            return
        job.status = "running"
        job.attempts += 1
        job.started_at = job.started_at or datetime.now(timezone.utc)
        job.error = None
        run_ids = list(job.run_ids or [])
        team_id = job.team_id
        api_key_id = job.api_key_id
        dataset_id = job.dataset_id
        await db.commit()

    for run_id_value in run_ids:
        run_id = uuid.UUID(run_id_value)
        async with AsyncSessionLocal() as db:
            run = await db.get(EvaluationRun, run_id)
            if run is None or run.status in {"completed", "failed"}:
                continue
            dataset = await db.get(EvaluationDataset, dataset_id)
            version = await db.get(PromptVersion, run.prompt_version_id)
            team = await db.get(Team, team_id)
            api_key = await db.get(APIKey, api_key_id)
            if any(value is None for value in (dataset, version, team, api_key)):
                raise RuntimeError("Evaluation job is missing a required record.")
            principal = AuthenticatedPrincipal(team=team, api_key=api_key)
            await execute_evaluation(
                dataset=dataset,
                prompt_version=version,
                model_name=run.model_name,
                principal=principal,
                db=db,
                run=run,
            )

    async with AsyncSessionLocal() as db:
        job = await db.get(EvaluationJob, job_id)
        if job is None:
            return
        statuses = []
        for value in job.run_ids or []:
            run = await db.get(EvaluationRun, uuid.UUID(value))
            statuses.append(run.status if run else "failed")
        job.status = (
            "completed"
            if statuses and all(status == "completed" for status in statuses)
            else "partial_failed"
        )
        job.completed_at = datetime.now(timezone.utc)
        await db.commit()


async def evaluation_worker() -> None:
    redis = await get_redis()
    queue_name = settings.evaluation_queue_name
    processing_name = f"{queue_name}:processing"
    dead_name = f"{queue_name}:dead"

    # This worker is deployed as a singleton. Recovering the processing list
    # therefore only requeues work abandoned by a previous process.
    abandoned = await redis.lrange(processing_name, 0, -1)
    if abandoned:
        await redis.rpush(queue_name, *abandoned)
        await redis.delete(processing_name)
        logger.warning("Recovered %s evaluation jobs", len(abandoned))

    logger.info("Evaluation worker started; queue=%s", queue_name)
    while True:
        raw = await redis.brpoplpush(queue_name, processing_name, timeout=2)
        if raw is None:
            continue
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")

        try:
            payload = json.loads(raw)
            job_id = uuid.UUID(payload["job_id"])
            await _process_job(job_id)
            await redis.lrem(processing_name, 1, raw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Evaluation job processing failed")
            try:
                payload = json.loads(raw)
                job_id = uuid.UUID(payload["job_id"])
                attempts = int(payload.get("_attempts", 0)) + 1
                if attempts < 3:
                    payload["_attempts"] = attempts
                    retry = json.dumps(payload)
                    await redis.lrem(processing_name, 1, raw)
                    await redis.rpush(queue_name, retry)
                    await asyncio.sleep(min(attempts, 3))
                else:
                    await _fail_job(job_id, f"{type(exc).__name__}: {exc}")
                    await redis.lrem(processing_name, 1, raw)
                    await redis.rpush(dead_name, raw)
            except Exception:
                logger.exception("Could not retry or dead-letter evaluation job")
                await asyncio.sleep(1)


def start_evaluation_worker() -> None:
    global _worker_task

    if not settings.evaluation_worker_enabled:
        return

    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(evaluation_worker())


async def stop_evaluation_worker() -> None:
    global _worker_task

    if _worker_task is not None:
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
        _worker_task = None


async def main() -> None:
    try:
        await evaluation_worker()
    finally:
        await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
