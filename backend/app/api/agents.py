from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.dependencies import AuthenticatedPrincipal, get_current_principal
from app.agents.mock_orders import mock_orders
from app.agents.refund_agent import run_refund_agent

router = APIRouter(prefix="/api/agents", tags=["Agents"])


class RefundAgentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
    order_id: str | None = Field(default=None, max_length=64)
    model: str = "auto"


@router.get("/refund/orders/{order_id}")
async def inspect_mock_order(
    order_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
):
    order = await mock_orders.get_order(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    order["amount_inr"] = str(order["amount_inr"])
    return {"order": order, "demo_database": True}


@router.post("/refund")
async def refund_resolution_agent(
    payload: RefundAgentRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer API key is required")
    try:
        result = await run_refund_agent(
            message=payload.message,
            authorization=authorization,
            team_id=principal.team.id,
            model=payload.model,
            order_id=payload.order_id,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Refund agent could not complete the gateway request") from exc
    return {
        **result,
        "team_id": str(principal.team.id),
        "agent": "refund-resolution",
        "llm_access": "gateway_only",
    }
