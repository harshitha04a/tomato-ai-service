from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.gateway.governance import GatewayGovernance
from app.gateway.guardrails import prepare_messages


def test_cost_accounting_uses_separate_input_and_output_rates():
    provider = SimpleNamespace(
        input_cost_per_1k_tokens_inr=Decimal("0.01576"),
        output_cost_per_1k_tokens_inr=Decimal("0.03338"),
        cost_per_1k_tokens=Decimal("0"),
    )

    amount = GatewayGovernance.calculate_cost_inr(
        provider,
        prompt_tokens=1000,
        completion_tokens=1000,
    )

    assert amount == Decimal("0.049140")


def test_cost_accounting_returns_zero_for_zero_tokens():
    provider = SimpleNamespace(
        input_cost_per_1k_tokens_inr=Decimal("0.01576"),
        output_cost_per_1k_tokens_inr=Decimal("0.03338"),
    )

    assert GatewayGovernance.calculate_cost_inr(provider, 0, 0) == 0


def test_pii_is_redacted_from_content_and_tool_arguments():
    messages = [
        {
            "role": "user",
            "content": "Contact me at person@example.com or 9876543210",
        },
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "type": "function",
                    "function": {
                        "name": "lookup_customer",
                        "arguments": (
                            '{"email":"person@example.com",'
                            '"phone":"9876543210"}'
                        ),
                    },
                }
            ],
        },
    ]

    result = prepare_messages(
        messages,
        blocked_topics=[],
        redact_pii=True,
    )

    serialized = str(result)
    assert "person@example.com" not in serialized
    assert "9876543210" not in serialized
    assert "[REDACTED_EMAIL]" in serialized
    assert "[REDACTED_PHONE]" in serialized


def test_blocked_topics_are_checked_in_tool_arguments_too():
    messages = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "function": {
                        "name": "run_action",
                        "arguments": '{"request":"restricted operation"}',
                    }
                }
            ],
        }
    ]

    with pytest.raises(ValueError, match="blocked topic"):
        prepare_messages(
            messages,
            blocked_topics=["restricted operation"],
            redact_pii=True,
        )


@pytest.mark.asyncio
async def test_budget_check_uses_atomic_redis_reservation(monkeypatch):
    governance = GatewayGovernance()

    class FakeDB:
        pass

    class FakeRedis:
        def __init__(self):
            self.script = None
            self.args = None

        async def eval(self, script, numkeys, *args):
            self.script = script
            self.args = args
            assert numkeys == 2
            return [1, "reserved", 30, 3.0]

    redis = FakeRedis()

    async def fake_get_redis():
        return redis

    async def fake_monthly_usage(db_arg, team_id):
        return 10, Decimal("1.00")

    monkeypatch.setattr(governance, "get_monthly_usage", fake_monthly_usage)
    monkeypatch.setattr("app.gateway.governance.get_redis", fake_get_redis)

    team = SimpleNamespace(
        id="team-123",
        token_budget=100,
        budget_inr=Decimal("50.00"),
    )

    await governance.enforce_budgets(
        FakeDB(),
        team,
        estimated_tokens=20,
        estimated_cost_inr=Decimal("2.00"),
        reservation_id="request-123",
    )

    assert "HVALS" in redis.script
    assert redis.args[-3] == "request-123"


@pytest.mark.asyncio
async def test_budget_check_rejects_projected_token_overage(monkeypatch):
    governance = GatewayGovernance()

    class FakeDB:
        pass

    class FakeRedis:
        async def eval(self, script, numkeys, *args):
            return [0, "token", 105, 0]

    async def fake_get_redis():
        return FakeRedis()

    async def fake_monthly_usage(db_arg, team_id):
        return 95, Decimal("0")

    monkeypatch.setattr(governance, "get_monthly_usage", fake_monthly_usage)
    monkeypatch.setattr("app.gateway.governance.get_redis", fake_get_redis)
    team = SimpleNamespace(
        id="team-123",
        token_budget=100,
        budget_inr=Decimal("50.00"),
    )

    with pytest.raises(HTTPException) as exc:
        await governance.enforce_budgets(
            FakeDB(),
            team,
            estimated_tokens=10,
            estimated_cost_inr=Decimal("0"),
            reservation_id="request-456",
        )

    assert exc.value.status_code == 429
    assert exc.value.detail["error"] == "token_budget_exceeded"
