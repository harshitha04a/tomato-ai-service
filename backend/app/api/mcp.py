"""Stateless MCP-compatible HTTP endpoint for platform read tools."""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import require_admin_key
from app.core.database import get_db
from app.models.entities import Team, UsageRecord
from app.providers.registry import provider_registry

router = APIRouter(tags=["MCP"])
_MCP_TOOLS = [
    {
        "name": "team_spend_most_yesterday",
        "description": "Return the Tomato team with the highest recorded INR spend yesterday in Asia/Kolkata time.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "provider_health",
        "description": "Check reachability of configured LLM providers.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _rpc_error(request_id, code: int, message: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


@router.post(
    "/mcp",
    dependencies=[Depends(require_admin_key)],
)
async def handle_mcp(
    payload: dict,
    db: AsyncSession = Depends(get_db),
):
    request_id = payload.get("id")
    method = payload.get("method")
    if not isinstance(method, str):
        return _rpc_error(request_id, -32600, "Invalid JSON-RPC request")

    if method == "notifications/initialized":
        return Response(status_code=202)
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "initialize":
        params = payload.get("params") or {}
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "tomato-ai-platform", "version": "1.0.0"},
            },
        }
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": _MCP_TOOLS},
        }
    if method != "tools/call":
        return _rpc_error(request_id, -32601, "Method not found")

    params = payload.get("params") or {}
    tool_name = params.get("name")
    if tool_name == "team_spend_most_yesterday":
        india = ZoneInfo("Asia/Kolkata")
        today = datetime.now(india).date()
        start = datetime.combine(
            today - timedelta(days=1), time.min, tzinfo=india
        ).astimezone(timezone.utc)
        end = datetime.combine(today, time.min, tzinfo=india).astimezone(timezone.utc)
        result = await db.execute(
            select(
                Team.name,
                func.coalesce(func.sum(UsageRecord.cost_inr), 0),
                func.coalesce(func.sum(UsageRecord.total_tokens), 0),
            )
            .join(UsageRecord, UsageRecord.team_id == Team.id)
            .where(
                UsageRecord.created_at >= start,
                UsageRecord.created_at < end,
            )
            .group_by(Team.id, Team.name)
            .order_by(func.sum(UsageRecord.cost_inr).desc())
            .limit(1)
        )
        row = result.first()
        value = (
            {
                "team": row[0],
                "spend_inr": float(row[1]),
                "tokens": int(row[2]),
                "period_timezone": "Asia/Kolkata",
            }
            if row
            else {"team": None, "spend_inr": 0, "tokens": 0}
        )
    elif tool_name == "provider_health":
        value = {
            provider.name: await provider.health_check()
            for provider in provider_registry.all()
        }
    else:
        return _rpc_error(request_id, -32602, "Unknown tool")

    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [{"type": "text", "text": json.dumps(value)}],
            "isError": False,
        },
    }
