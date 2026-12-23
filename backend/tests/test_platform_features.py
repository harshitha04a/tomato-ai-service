import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.admin import require_admin_key
from app.api.evaluations import get_evaluation_job
from app.api.mcp import handle_mcp
from app.agents import refund_agent
from app.core.shadow import _output_similarity
from app.gateway.routes import _apply_ab_routing


@pytest.mark.asyncio
async def test_admin_api_requires_configured_secret(monkeypatch):
    from app.api import admin

    monkeypatch.setattr(admin.settings, "admin_api_key", "deployment-secret")
    await require_admin_key("deployment-secret")

    with pytest.raises(HTTPException) as exc:
        await require_admin_key("wrong-secret")
    assert exc.value.status_code == 401

    monkeypatch.setattr(admin.settings, "admin_api_key", None)
    with pytest.raises(HTTPException) as exc:
        await require_admin_key("deployment-secret")
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_mcp_initialization_and_tools_list_are_json_rpc_responses():
    initialized = await handle_mcp(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        },
        None,
    )
    tools = await handle_mcp(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        None,
    )

    assert initialized["jsonrpc"] == "2.0"
    assert initialized["result"]["protocolVersion"] == "2025-03-26"
    assert initialized["result"]["capabilities"] == {"tools": {}}
    assert {tool["name"] for tool in tools["result"]["tools"]} == {
        "team_spend_most_yesterday",
        "provider_health",
    }


@pytest.mark.asyncio
async def test_evaluation_job_status_is_scoped_to_authenticated_team():
    team_id = uuid.uuid4()

    class Result:
        def scalar_one_or_none(self):
            return None

    class FakeSession:
        async def execute(self, statement):
            self.statement = statement
            return Result()

    db = FakeSession()
    principal = SimpleNamespace(team=SimpleNamespace(id=team_id))

    with pytest.raises(HTTPException) as exc:
        await get_evaluation_job(uuid.uuid4(), principal, db)

    assert exc.value.status_code == 404
    assert team_id in db.statement.compile().params.values()


def test_ab_routing_assigns_candidate_first_at_full_candidate_percentage():
    candidate = SimpleNamespace(provider=SimpleNamespace(name="candidate"))
    control = SimpleNamespace(provider=SimpleNamespace(name="control"))
    team = SimpleNamespace(
        ab_test_enabled=True,
        ab_candidate_provider="candidate",
        ab_traffic_percent=100,
    )

    decisions, variant = _apply_ab_routing(
        "req-ab-test",
        team,
        [control, candidate],
    )

    assert variant == "candidate"
    assert decisions[0] is candidate
    assert decisions[1] is control


def test_shadow_similarity_redacts_pii_before_comparison():
    primary = {"choices": [{"message": {"content": "Email a@example.test is eligible"}}]}
    candidate = {"choices": [{"message": {"content": "Email b@example.test is eligible"}}]}

    assert _output_similarity(primary, candidate) == 1.0


@pytest.mark.asyncio
async def test_refund_agent_reads_promoted_prompt_from_registry(monkeypatch):
    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one_or_none(self):
            return self.value

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, statement):
            return Result(next(values))

    template = SimpleNamespace(
        id="template-id",
        variables=["order_id"],
    )
    promoted = SimpleNamespace(
        prompt_text="Resolve request for {order_id}; never invent details."
    )
    values = iter([template, promoted])
    monkeypatch.setattr(refund_agent, "AsyncSessionLocal", FakeSession)

    rendered = await refund_agent._active_refund_prompt(
        uuid.uuid4(),
        "ORD-1001",
    )
    assert rendered == "Resolve request for ORD-1001; never invent details."
