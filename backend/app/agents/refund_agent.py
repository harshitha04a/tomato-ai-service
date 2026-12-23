"""Refund-resolution agent. All model inference is routed through /v1/chat/completions."""
from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.agents.mock_orders import mock_orders
from app.models.entities import PromptTemplate, PromptVersion

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Retrieve an order from the mock orders database.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_refund",
            "description": "Check refund eligibility and calculate the refundable amount. Does not issue a refund.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "issue_refund",
            "description": "Issue an eligible refund only after the customer explicitly confirms. Set customer_confirmation true only when the latest customer message explicitly authorizes the refund.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "customer_confirmation": {"type": "boolean"},
                },
                "required": ["order_id", "customer_confirmation"],
                "additionalProperties": False,
            },
        },
    },
]

SYSTEM_PROMPT = """You are Tomato's customer refund-resolution assistant.
Use the available tools to look up orders and check refund eligibility before answering.
Never invent order details or promise a refund that the tools did not confirm.
Never issue a refund unless the customer's latest message explicitly confirms that they want the refund.
If an order is not eligible, explain the exact reason and offer the next appropriate step.
Be concise, polite, and clear. All tool actions are simulated against the demo mock-orders database."""


async def _active_refund_prompt(
    team_id: UUID,
    order_id: str | None,
) -> str:
    async with AsyncSessionLocal() as db:
        template_result = await db.execute(
            select(PromptTemplate).where(
                PromptTemplate.team_id == team_id,
                PromptTemplate.name == "refund-resolution",
                PromptTemplate.is_active.is_(True),
            )
        )
        template = template_result.scalar_one_or_none()
        if template is None:
            return SYSTEM_PROMPT

        version_result = await db.execute(
            select(PromptVersion)
            .where(
                PromptVersion.template_id == template.id,
                PromptVersion.is_promoted.is_(True),
            )
            .order_by(PromptVersion.version.desc())
            .limit(1)
        )
        version = version_result.scalar_one_or_none()
        if version is None:
            return SYSTEM_PROMPT

        variables = {"order_id": order_id or ""}
        missing = set(template.variables or []) - variables.keys()
        if missing:
            raise RuntimeError(
                "The promoted refund prompt requires unsupported variables: "
                + ", ".join(sorted(missing))
            )
        try:
            return version.prompt_text.format_map(variables)
        except (KeyError, ValueError, IndexError) as exc:
            raise RuntimeError(
                "The promoted refund prompt could not be rendered."
            ) from exc


async def _execute_tool(
    name: str,
    arguments: dict[str, Any],
    confirmed: bool,
    confirmed_order_id: str | None,
) -> dict[str, Any]:
    order_id = str(arguments.get("order_id", "")).strip()
    if name == "get_order":
        order = await mock_orders.get_order(order_id)
        if not order:
            return {"found": False, "message": "Order not found."}
        order["amount_inr"] = str(order["amount_inr"])
        return {"found": True, "order": order}
    if name == "calculate_refund":
        return await mock_orders.calculate_refund(order_id)
    if name == "issue_refund":
        requested_confirmation = bool(arguments.get("customer_confirmation"))
        order_matches_confirmation = bool(
            confirmed_order_id and order_id.upper() == confirmed_order_id.upper()
        )
        return await mock_orders.issue_refund(
            order_id,
            customer_confirmation=bool(
                confirmed and requested_confirmation and order_matches_confirmation
            ),
        )
    return {"error": f"Tool '{name}' is not allowed."}


async def run_refund_agent(
    *,
    message: str,
    authorization: str,
    team_id: UUID,
    model: str = "auto",
    order_id: str | None = None,
) -> dict[str, Any]:
    """Call the gateway, execute only allow-listed tools, then call gateway again."""
    system_prompt = await _active_refund_prompt(team_id, order_id)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
    ]
    if order_id:
        messages.append({"role": "user", "content": f"Please help with order {order_id}. {message}"})
    else:
        messages.append({"role": "user", "content": message})

    # Confirmation is derived from the actual customer text, not from model output.
    lowered = message.lower()
    confirmation_phrases = (
        "yes, issue the refund", "yes issue the refund", "please issue the refund",
        "i confirm the refund", "go ahead with the refund", "process my refund",
    )
    customer_confirmed = any(phrase in lowered for phrase in confirmation_phrases)
    mentioned_order = re.search(r"\bORD-\d+\b", message, flags=re.IGNORECASE)
    confirmed_order_id = (
        mentioned_order.group(0).upper() if mentioned_order
        else order_id.upper() if customer_confirmed and order_id
        else None
    )

    url = settings.gateway_internal_base_url.rstrip("/") + "/v1/chat/completions"
    headers = {"Authorization": authorization, "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "tools": TOOLS,
        "tool_choice": "auto",
        "parallel_tool_calls": False,
        "temperature": 0.1,
        "stream": False,
    }
    tool_results: list[dict[str, Any]] = []

    timeout = httpx.Timeout(90.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(4):
            response = await client.post(url, headers=headers, json=payload)
            if response.status_code >= 400:
                try:
                    error = response.json()
                except ValueError:
                    error = {"message": response.text[:1000]}
                raise RuntimeError(f"Gateway returned HTTP {response.status_code}: {error}")
            data = response.json()
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("Gateway returned no completion choices.")
            assistant_message = choices[0].get("message") or {}
            messages.append({
                "role": "assistant",
                "content": assistant_message.get("content"),
                **({"tool_calls": assistant_message["tool_calls"]} if assistant_message.get("tool_calls") else {}),
            })
            calls = assistant_message.get("tool_calls") or []
            if not calls:
                return {
                    "answer": assistant_message.get("content") or "I could not complete the request. Please provide the order ID and details.",
                    "model": data.get("model", model),
                    "tool_results": tool_results,
                    "gateway_request_id": response.headers.get("X-Request-ID"),
                }
            for call in calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                result = await _execute_tool(
                    name, arguments, customer_confirmed, confirmed_order_id
                )
                tool_results.append({"tool": name, "result": result})
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "name": name,
                    "content": json.dumps(result, default=str),
                })
            payload["messages"] = messages

    return {
        "answer": "I completed the available order checks, but the conversation reached its tool-call limit. Please ask me to summarize the result.",
        "model": model,
        "tool_results": tool_results,
        "gateway_request_id": None,
    }
