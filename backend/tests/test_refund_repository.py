import pytest

from app.agents.mock_orders import MockOrdersRepository


@pytest.mark.asyncio
async def test_delivered_paid_order_is_refund_eligible():
    repository = MockOrdersRepository()
    result = await repository.calculate_refund("ORD-1001")
    assert result["eligible"] is True
    assert result["refund_amount_inr"] == "2499.00"


@pytest.mark.asyncio
async def test_shipped_order_is_not_refund_eligible():
    repository = MockOrdersRepository()
    result = await repository.calculate_refund("ORD-1003")
    assert result["eligible"] is False


@pytest.mark.asyncio
async def test_refund_requires_explicit_confirmation():
    repository = MockOrdersRepository()
    result = await repository.issue_refund(
        "ORD-1001", customer_confirmation=False
    )
    assert result["issued"] is False
    assert (await repository.get_order("ORD-1001"))["refund_status"] == "not_requested"


@pytest.mark.asyncio
async def test_confirmed_refund_can_only_be_issued_once():
    repository = MockOrdersRepository()
    first = await repository.issue_refund(
        "ORD-1001", customer_confirmation=True
    )
    second = await repository.issue_refund(
        "ORD-1001", customer_confirmation=True
    )
    assert first["issued"] is True
    assert second["issued"] is False
