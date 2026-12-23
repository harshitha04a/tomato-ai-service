
from string import Formatter
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.database import get_db
from app.models.entities import PromptTemplate, PromptVersion


router = APIRouter(prefix="/api/prompts", tags=["Prompt Registry"])


# ---------- Request schemas ----------

class CreateTemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    variables: list[str] = Field(default_factory=list)


class CreateVersionRequest(BaseModel):
    prompt_text: str = Field(min_length=1)
    model_config_data: dict[str, Any] = Field(default_factory=dict)


class RenderPromptRequest(BaseModel):
    version: int | None = Field(default=None, ge=1)
    variables: dict[str, Any] = Field(default_factory=dict)


# ---------- Helpers ----------

def template_to_dict(template: PromptTemplate) -> dict:
    return {
        "id": str(template.id),
        "name": template.name,
        "description": template.description,
        "variables": template.variables or [],
        "is_active": template.is_active,
        "created_at": template.created_at.isoformat()
        if template.created_at else None,
    }


def version_to_dict(version: PromptVersion) -> dict:
    return {
        "id": str(version.id),
        "template_id": str(version.template_id),
        "version": version.version,
        "prompt_text": version.prompt_text,
        "model_config": version.model_config or {},
        "is_promoted": version.is_promoted,
        "created_at": version.created_at.isoformat()
        if version.created_at else None,
    }


async def get_team_template(
    template_id: UUID,
    team_id: UUID,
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
        raise HTTPException(
            status_code=404,
            detail="Prompt template not found",
        )

    return template


# ---------- Template endpoints ----------

@router.post("/templates", status_code=status.HTTP_201_CREATED)
async def create_template(
    payload: CreateTemplateRequest,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    team_id = principal.team.id

    existing = await db.execute(
        select(PromptTemplate).where(
            PromptTemplate.team_id == team_id,
            PromptTemplate.name == payload.name,
        )
    )

    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="A prompt template with this name already exists",
        )

    template = PromptTemplate(
        team_id=team_id,
        name=payload.name,
        description=payload.description,
        variables=payload.variables,
        is_active=True,
    )

    db.add(template)
    await db.commit()
    await db.refresh(template)

    return {"template": template_to_dict(template)}


@router.get("/templates")
async def list_templates(
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(PromptTemplate)
        .where(PromptTemplate.team_id == principal.team.id)
        .order_by(PromptTemplate.created_at.desc())
    )

    templates = result.scalars().all()

    return {
        "templates": [template_to_dict(item) for item in templates],
        "count": len(templates),
    }


@router.get("/templates/{template_id}")
async def get_template(
    template_id: UUID,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    template = await get_team_template(
        template_id, principal.team.id, db
    )

    result = await db.execute(
        select(PromptVersion)
        .where(PromptVersion.template_id == template.id)
        .order_by(PromptVersion.version.desc())
    )

    versions = result.scalars().all()

    return {
        "template": template_to_dict(template),
        "versions": [version_to_dict(item) for item in versions],
    }


# ---------- Version endpoints ----------

@router.post(
    "/templates/{template_id}/versions",
    status_code=status.HTTP_201_CREATED,
)
async def create_prompt_version(
    template_id: UUID,
    payload: CreateVersionRequest,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    template = await get_team_template(
        template_id, principal.team.id, db
    )

    if not template.is_active:
        raise HTTPException(
            status_code=400,
            detail="Cannot add a version to an inactive template",
        )

    latest_version = await db.execute(
        select(func.max(PromptVersion.version)).where(
            PromptVersion.template_id == template.id
        )
    )

    current_version = latest_version.scalar() or 0
    next_version = current_version + 1

    version = PromptVersion(
        template_id=template.id,
        version=next_version,
        prompt_text=payload.prompt_text,
        model_config=payload.model_config_data,
        is_promoted=False,
    )

    db.add(version)
    await db.commit()
    await db.refresh(version)

    return {"version": version_to_dict(version)}


@router.get("/templates/{template_id}/versions")
async def list_prompt_versions(
    template_id: UUID,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    template = await get_team_template(
        template_id, principal.team.id, db
    )

    result = await db.execute(
        select(PromptVersion)
        .where(PromptVersion.template_id == template.id)
        .order_by(PromptVersion.version.desc())
    )

    versions = result.scalars().all()

    return {
        "template_id": str(template.id),
        "versions": [version_to_dict(item) for item in versions],
        "count": len(versions),
    }


# ---------- Promotion ----------

@router.post("/templates/{template_id}/promote/{version_number}")
async def promote_prompt_version(
    template_id: UUID,
    version_number: int,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    template = await get_team_template(
        template_id, principal.team.id, db
    )

    if not template.is_active:
        raise HTTPException(
            status_code=400,
            detail="Cannot promote a version of an inactive template",
        )

    result = await db.execute(
        select(PromptVersion).where(
            PromptVersion.template_id == template.id,
            PromptVersion.version == version_number,
        )
    )

    selected_version = result.scalar_one_or_none()

    if selected_version is None:
        raise HTTPException(
            status_code=404,
            detail="Prompt version not found",
        )

    # Only one version can be promoted for a template.
    all_versions = await db.execute(
        select(PromptVersion).where(
            PromptVersion.template_id == template.id
        )
    )

    for version in all_versions.scalars().all():
        version.is_promoted = version.id == selected_version.id

    await db.commit()
    await db.refresh(selected_version)

    return {
        "message": "Prompt version promoted successfully",
        "template_id": str(template.id),
        "promoted_version": version_to_dict(selected_version),
    }


# ---------- Prompt rendering ----------

@router.post("/templates/{template_id}/render")
async def render_prompt(
    template_id: UUID,
    payload: RenderPromptRequest,
    principal=Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    template = await get_team_template(
        template_id, principal.team.id, db
    )

    if not template.is_active:
        raise HTTPException(
            status_code=400,
            detail="Prompt template is inactive",
        )

    query = select(PromptVersion).where(
        PromptVersion.template_id == template.id
    )

    if payload.version is not None:
        query = query.where(
            PromptVersion.version == payload.version
        )
    else:
        query = query.where(
            PromptVersion.is_promoted.is_(True)
        )

    result = await db.execute(
        query.order_by(PromptVersion.version.desc()).limit(1)
    )
    version = result.scalar_one_or_none()

    if version is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "No matching prompt version found. "
                "Create and promote a version first."
            ),
        )

    # Check required variables declared by the template.
    required_variables = set(template.variables or [])
    supplied_variables = set(payload.variables.keys())

    missing_variables = required_variables - supplied_variables

    if missing_variables:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Missing required prompt variables",
                "missing_variables": sorted(missing_variables),
            },
        )

    # Also ensure every placeholder in the prompt has a value.
    try:
        placeholders = {
            field_name.split(".")[0].split("[")[0]
            for _, field_name, _, _ in Formatter().parse(
                version.prompt_text
            )
            if field_name
        }
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid prompt template formatting",
        )

    missing_placeholders = placeholders - supplied_variables

    if missing_placeholders:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Missing variables used in prompt text",
                "missing_variables": sorted(missing_placeholders),
            },
        )

    try:
        rendered_prompt = version.prompt_text.format_map(
            payload.variables
        )
    except (KeyError, ValueError, IndexError):
        raise HTTPException(
            status_code=400,
            detail="Could not render prompt with supplied variables",
        )

    return {
        "template_id": str(template.id),
        "template_name": template.name,
        "version": version.version,
        "is_promoted": version.is_promoted,
        "rendered_prompt": rendered_prompt,
        "model_config": version.model_config or {},
    }
