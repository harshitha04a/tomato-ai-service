
import json
import logging
import re
import time
import uuid

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, get_current_principal
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.gateway.governance import gateway_governance
from app.gateway.guardrails import prepare_messages, redact_text
from app.gateway.resilience import resilience_manager
from app.gateway.routing import routing_engine
from app.models.entities import (
    EvaluationDataset,
    EvaluationJob,
    EvaluationRun,
    PromptTemplate,
    PromptVersion,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/evaluations",
    tags=["Evaluation Engine"],
)


# --------------------------------------------------
# REQUEST SCHEMAS
# --------------------------------------------------

class CreateDatasetRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    examples: list[dict[str, Any]] = Field(min_length=1)


class RunEvaluationRequest(BaseModel):
    prompt_version_ids: list[uuid.UUID] = Field(min_length=1)
    models: list[str] = Field(min_length=1)


# --------------------------------------------------
# SERIALIZATION
# --------------------------------------------------

def dataset_to_dict(dataset: EvaluationDataset) -> dict:
    return {
        "id": str(dataset.id),
        "name": dataset.name,
        "description": dataset.description,
        "examples": dataset.examples,
        "example_count": len(dataset.examples or []),
        "created_at": (
            dataset.created_at.isoformat()
            if dataset.created_at else None
        ),
    }


def run_to_dict(run: EvaluationRun) -> dict:
    return {
        "id": str(run.id),
        "dataset_id": str(run.dataset_id),
        "prompt_version_id": str(run.prompt_version_id),
        "model_name": run.model_name,
        "status": run.status,
        "results": run.results or [],
        "accuracy_score": (
            float(run.accuracy_score)
            if run.accuracy_score is not None else None
        ),
        "average_latency_ms": (
            float(run.average_latency_ms)
            if run.average_latency_ms is not None else None
        ),
        "total_cost_inr": (
            float(run.total_cost_inr)
            if run.total_cost_inr is not None else None
        ),
        "started_at": (
            run.started_at.isoformat()
            if run.started_at else None
        ),
        "completed_at": (
            run.completed_at.isoformat()
            if run.completed_at else None
        ),
    }


# --------------------------------------------------
# ACCURACY SCORING
# --------------------------------------------------

def normalize_text(value: str) -> list[str]:
    return re.findall(
        r"[a-z0-9]+",
        value.lower(),
    )


def token_f1_score(
    expected: str,
    actual: str,
) -> float:
    """
    Calculate token-level F1 using normalized word overlap.

    This is a deterministic baseline metric, not a semantic
    correctness judge.
    """

    expected_tokens = normalize_text(expected)
    actual_tokens = normalize_text(actual)

    if not expected_tokens and not actual_tokens:
        return 1.0

    if not expected_tokens or not actual_tokens:
        return 0.0

    expected_counts = Counter(expected_tokens)
    actual_counts = Counter(actual_tokens)

    overlap = sum(
        (expected_counts & actual_counts).values()
    )

    if overlap == 0:
        return 0.0

    precision = overlap / len(actual_tokens)
    recall = overlap / len(expected_tokens)

    return (
        2 * precision * recall
        / (precision + recall)
    )


# --------------------------------------------------
# DATABASE HELPERS
# --------------------------------------------------

async def get_team_dataset(
    dataset_id: uuid.UUID,
    team_id: uuid.UUID,
    db: AsyncSession,
) -> EvaluationDataset:

    result = await db.execute(
        select(EvaluationDataset).where(
            EvaluationDataset.id == dataset_id,
            EvaluationDataset.team_id == team_id,
        )
    )

    dataset = result.scalar_one_or_none()

    if dataset is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation dataset not found",
        )

    return dataset



async def get_team_prompt_version(
    version_id: uuid.UUID,
    team_id: uuid.UUID,
    db: AsyncSession,
) -> PromptVersion:

    # First, retrieve the prompt version by its primary key.
    result = await db.execute(
        select(PromptVersion).where(
            PromptVersion.id == version_id
        )
    )

    version = result.scalar_one_or_none()

    if version is None:
        logger.error(
            "Prompt version ID does not exist: %s",
            version_id,
        )
        raise HTTPException(
            status_code=404,
            detail="Prompt version ID does not exist",
        )

    # Then independently verify that its parent template
    # belongs to the authenticated team.
    await get_team_template(
        version.template_id,
        team_id,
        db,
    )

    return version

async def get_team_template(
    template_id: uuid.UUID,
    team_id: uuid.UUID,
    db: AsyncSession,
) -> PromptTemplate:

    result = await db.execute(
        select(PromptTemplate).where(
            PromptTemplate.id == template_id,
            PromptTemplate.team_id == team_id,
        )
    )

    template = result.scalar_one_or_none()

    if template is None:
        logger.error(
            "Prompt template ownership mismatch. "
            "Template ID: %s, authenticated team ID: %s",
            template_id,
            team_id,
        )
        raise HTTPException(
            status_code=404,
            detail="Prompt template not found for this team",
        )

    return template


async def execute_evaluation(
    *,
    dataset: EvaluationDataset,
    prompt_version: PromptVersion,
    model_name: str,
    principal: AuthenticatedPrincipal,
    db: AsyncSession,
    run: EvaluationRun | None = None,
) -> EvaluationRun:

    if run is None:
        run = EvaluationRun(
            dataset_id=dataset.id,
            prompt_version_id=prompt_version.id,
            model_name=model_name,
            results=[],
        )
        db.add(run)

    run.status = "running"
    run.results = []
    run.started_at = datetime.now(timezone.utc)
    run.completed_at = None
    await db.commit()
    await db.refresh(run)

    examples = dataset.examples or []

    results = []
    latencies = []
    total_cost = Decimal("0")
    total_accuracy = 0.0
    successful_examples = 0

    model_config = prompt_version.model_config or {}

    temperature = model_config.get("temperature", 0.2)
    max_tokens = model_config.get("max_tokens", 500)

    try:
        for index, example in enumerate(examples):

            if not isinstance(example, dict):
                raise ValueError(
                    f"Dataset example {index + 1} must be an object"
                )

            variables = example.get("variables", {})
            expected_output = example.get("expected_output")

            if not isinstance(variables, dict):
                raise ValueError(
                    f"Example {index + 1} has invalid variables"
                )

            if not isinstance(expected_output, str):
                raise ValueError(
                    f"Example {index + 1} must contain "
                    "a string expected_output"
                )

            try:
                rendered_prompt = prompt_version.prompt_text.format_map(
                    variables
                )
            except (KeyError, ValueError, IndexError) as exc:
                raise ValueError(
                    f"Could not render prompt for example "
                    f"{index + 1}: {exc}"
                ) from exc

            messages = prepare_messages(
                messages=[
                    {
                        "role": "system",
                        "content": rendered_prompt,
                    },
                    {
                        "role": "user",
                        "content": (
                            "Answer the customer request using the "
                            "provided information."
                        ),
                    },
                ],
                blocked_topics=principal.team.blocked_topics,
                redact_pii=True,
            )

            # Apply the same team governance before each
            # provider request.
            await gateway_governance.enforce_rate_limits(
                principal.team,
                principal.api_key,
            )

            decisions = routing_engine.select_candidates(
                requested_model=model_name,
                strategy=(
                    principal.team.routing_strategy
                    if model_name == "auto"
                    else None
                ),
            )

            if not decisions:
                raise ValueError(
                    f"No provider available for model '{model_name}'"
                )

            estimate_prompt = max(
                1,
                (len(json.dumps(messages, ensure_ascii=False)) + 3) // 4,
            )
            estimate_costs = [
                gateway_governance.calculate_cost_inr(
                    decision.provider,
                    estimate_prompt,
                    max_tokens,
                )
                for decision in decisions
            ]
            reservation_id = f"eval:{run.id}:{index + 1}"
            await gateway_governance.enforce_budgets(
                db,
                principal.team,
                estimated_tokens=estimate_prompt + max_tokens,
                estimated_cost_inr=max(estimate_costs, default=0),
                reservation_id=reservation_id,
            )

            last_error = None
            output = None
            selected_provider = None
            selected_model = None
            usage = None
            latency_ms = 0

            for decision in decisions:

                provider = decision.provider

                payload = {
                    "model": decision.selected_model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "stream": False,
                }

                started = time.perf_counter()

                try:
                    response = await resilience_manager.execute(
                        provider_name=provider.name,
                        operation=lambda: provider.chat_completion(payload),
                    )

                    if not isinstance(response, dict):
                        raise ValueError(
                            "Provider returned an invalid response"
                        )

                    output = (
                        response.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content")
                    )

                    if not isinstance(output, str):
                        raise ValueError(
                            "Provider returned no text completion"
                        )

                    usage = response.get("usage")
                    selected_provider = provider
                    selected_model = decision.selected_model

                    latency_ms = int(
                        (time.perf_counter() - started) * 1000
                    )

                    break

                except Exception as exc:
                    last_error = exc

                    logger.warning(
                        "Evaluation provider %s failed: %s",
                        provider.name,
                        redact_text(str(exc)),
                    )

            if output is None or selected_provider is None:
                await gateway_governance.release_budget_reservation(
                    principal.team.id,
                    reservation_id,
                )
                raise RuntimeError(
                    f"All providers failed for example {index + 1}: "
                    f"{last_error}"
                )

            accuracy = token_f1_score(
                expected_output,
                output,
            )

            example_cost = Decimal("0")

            if isinstance(usage, dict):
                prompt_tokens = int(
                    usage.get("prompt_tokens", 0)
                )
                completion_tokens = int(
                    usage.get("completion_tokens", 0)
                )
                total_tokens = int(
                    usage.get(
                        "total_tokens",
                        prompt_tokens + completion_tokens,
                    )
                )

                normalized_usage = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                }

                example_cost = Decimal(
                    str(
                        gateway_governance.calculate_cost_inr(
                            selected_provider,
                            prompt_tokens,
                            completion_tokens,
                        )
                    )
                )

                await gateway_governance.record_usage(
                    db,
                    team=principal.team,
                    api_key=principal.api_key,
                    provider=selected_provider,
                    model=selected_model,
                    usage=normalized_usage,
                    latency_ms=latency_ms,
                    request_id=(
                        f"eval_{run.id}_{index + 1}"
                    ),
                )

            await gateway_governance.release_budget_reservation(
                principal.team.id,
                reservation_id,
            )

            total_cost += example_cost
            total_accuracy += accuracy
            successful_examples += 1
            latencies.append(latency_ms)

            results.append({
                "example_index": index,
                "status": "completed",
                "model": selected_model,
                "input_variables": variables,
                "expected_output": expected_output,
                "actual_output": output,
                "accuracy_score": round(accuracy, 4),
                "latency_ms": latency_ms,
                "prompt_tokens": (
                    usage.get("prompt_tokens")
                    if isinstance(usage, dict) else None
                ),
                "completion_tokens": (
                    usage.get("completion_tokens")
                    if isinstance(usage, dict) else None
                ),
                "cost_inr": float(example_cost),
            })

        run.results = results
        run.accuracy_score = (
            total_accuracy / successful_examples
            if successful_examples else 0.0
        )
        run.average_latency_ms = (
            sum(latencies) / len(latencies)
            if latencies else 0.0
        )
        run.total_cost_inr = total_cost
        run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(run)

        return run

    except Exception as exc:
        logger.error(
            "Evaluation run %s failed. Exception type: %s. Error: %s",
            run.id,
            type(exc).__name__,
            redact_text(str(exc)),
        )

        run.status = "failed"
        run.results = results + [{
            "status": "failed",
            "error": f"{type(exc).__name__}: {str(exc)}",
        }]
        run.total_cost_inr = total_cost
        run.completed_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(run)

        return run
# --------------------------------------------------
# DATASET ENDPOINTS
# --------------------------------------------------

@router.post(
    "/datasets",
    status_code=status.HTTP_201_CREATED,
)
async def create_dataset(
    payload: CreateDatasetRequest,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    for index, example in enumerate(payload.examples):
        if not isinstance(example, dict):
            raise HTTPException(
                status_code=400,
                detail=f"Example {index + 1} must be an object",
            )

        if not isinstance(example.get("variables", {}), dict):
            raise HTTPException(
                status_code=400,
                detail=f"Example {index + 1} has invalid variables",
            )

        if not isinstance(example.get("expected_output"), str):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Example {index + 1} must contain "
                    "a string expected_output"
                ),
            )

    dataset = EvaluationDataset(
        team_id=principal.team.id,
        name=payload.name,
        description=payload.description,
        examples=payload.examples,
    )

    db.add(dataset)
    await db.commit()
    await db.refresh(dataset)

    return {"dataset": dataset_to_dict(dataset)}


@router.get("/datasets")
async def list_datasets(
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    result = await db.execute(
        select(EvaluationDataset)
        .where(
            EvaluationDataset.team_id == principal.team.id
        )
        .order_by(EvaluationDataset.created_at.desc())
    )

    datasets = result.scalars().all()

    return {
        "datasets": [
            dataset_to_dict(dataset)
            for dataset in datasets
        ],
        "count": len(datasets),
    }


@router.get("/datasets/{dataset_id}")
async def get_dataset(
    dataset_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    dataset = await get_team_dataset(
        dataset_id,
        principal.team.id,
        db,
    )

    return {"dataset": dataset_to_dict(dataset)}


# --------------------------------------------------
# RUN EVALUATIONS
# --------------------------------------------------

@router.post("/datasets/{dataset_id}/run")
async def run_evaluations(
    dataset_id: uuid.UUID,
    payload: RunEvaluationRequest,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    dataset = await get_team_dataset(
        dataset_id,
        principal.team.id,
        db,
    )

    # Validate all requested versions before starting.
    versions = []

    for version_id in payload.prompt_version_ids:
        version = await get_team_prompt_version(
            version_id,
            principal.team.id,
            db,
        )
        versions.append(version)

    if len(set(payload.models)) != len(payload.models):
        raise HTTPException(
            status_code=400,
            detail="Duplicate model names are not allowed",
        )

    created_runs: list[EvaluationRun] = []

    for version in versions:
        for model_name in payload.models:
            run = EvaluationRun(
                dataset_id=dataset.id,
                prompt_version_id=version.id,
                model_name=model_name,
                status="pending",
                results=[],
            )
            db.add(run)
            created_runs.append(run)

    job = EvaluationJob(
        team_id=principal.team.id,
        api_key_id=principal.api_key.id,
        dataset_id=dataset.id,
        run_ids=[],
        status="pending",
    )
    db.add(job)
    await db.flush()
    job.run_ids = [str(run.id) for run in created_runs]
    await db.commit()

    try:
        redis = await get_redis()
        await redis.rpush(
            settings.evaluation_queue_name,
            json.dumps({"job_id": str(job.id)}),
        )
    except Exception as exc:
        job.status = "failed"
        job.error = "Could not enqueue evaluation job."
        job.completed_at = datetime.now(timezone.utc)
        for run in created_runs:
            run.status = "failed"
            run.results = [{
                "status": "failed",
                "error": job.error,
            }]
            run.completed_at = job.completed_at
        await db.commit()
        logger.exception("Could not enqueue evaluation job %s", job.id)
        raise HTTPException(
            status_code=503,
            detail={
                "error": "evaluation_queue_unavailable",
                "message": "Evaluation job could not be queued.",
            },
        ) from exc

    return {
        "dataset_id": str(dataset.id),
        "job_id": str(job.id),
        "status": job.status,
        "runs_created": len(created_runs),
        "runs": [run_to_dict(run) for run in created_runs],
    }


# --------------------------------------------------
# RESULTS AND COMPARISON
# --------------------------------------------------

@router.get("/jobs/{job_id}")
async def get_evaluation_job(
    job_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(EvaluationJob).where(
            EvaluationJob.id == job_id,
            EvaluationJob.team_id == principal.team.id,
        )
    )
    job = result.scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Evaluation job not found")

    run_ids = [uuid.UUID(value) for value in (job.run_ids or [])]
    runs_result = await db.execute(
        select(EvaluationRun).where(EvaluationRun.id.in_(run_ids))
    )
    runs = runs_result.scalars().all() if run_ids else []
    return {
        "job": {
            "id": str(job.id),
            "dataset_id": str(job.dataset_id),
            "status": job.status,
            "attempts": job.attempts,
            "error": job.error,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        },
        "runs": [run_to_dict(run) for run in runs],
    }


@router.get("/runs")
async def list_evaluation_runs(
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    result = await db.execute(
        select(EvaluationRun)
        .join(
            EvaluationDataset,
            EvaluationDataset.id == EvaluationRun.dataset_id,
        )
        .where(
            EvaluationDataset.team_id == principal.team.id
        )
        .order_by(EvaluationRun.created_at.desc())
    )

    runs = result.scalars().all()

    return {
        "runs": [run_to_dict(run) for run in runs],
        "count": len(runs),
    }


@router.get("/runs/{run_id}")
async def get_evaluation_run(
    run_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    result = await db.execute(
        select(EvaluationRun)
        .join(
            EvaluationDataset,
            EvaluationDataset.id == EvaluationRun.dataset_id,
        )
        .where(
            EvaluationRun.id == run_id,
            EvaluationDataset.team_id == principal.team.id,
        )
    )

    run = result.scalar_one_or_none()

    if run is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation run not found",
        )

    return {"run": run_to_dict(run)}


@router.get("/datasets/{dataset_id}/compare")
async def compare_evaluation_runs(
    dataset_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        get_current_principal
    ),
    db: AsyncSession = Depends(get_db),
):

    dataset = await get_team_dataset(
        dataset_id,
        principal.team.id,
        db,
    )

    result = await db.execute(
        select(EvaluationRun)
        .where(
            EvaluationRun.dataset_id == dataset.id,
            EvaluationRun.status == "completed",
        )
        .order_by(
            EvaluationRun.accuracy_score.desc(),
            EvaluationRun.average_latency_ms.asc(),
        )
    )

    runs = result.scalars().all()

    comparison = [
        {
            "run_id": str(run.id),
            "prompt_version_id": str(run.prompt_version_id),
            "model": run.model_name,
            "accuracy_score": (
                float(run.accuracy_score)
                if run.accuracy_score is not None else None
            ),
            "average_latency_ms": (
                float(run.average_latency_ms)
                if run.average_latency_ms is not None else None
            ),
            "total_cost_inr": (
                float(run.total_cost_inr)
                if run.total_cost_inr is not None else None
            ),
        }
        for run in runs
    ]

    return {
        "dataset_id": str(dataset.id),
        "comparison": comparison,
        "best_accuracy": comparison[0] if comparison else None,
    }
