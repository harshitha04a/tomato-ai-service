"""Small in-memory mock orders database for the refund-resolution demo.

The repository is intentionally isolated behind an async interface so it can
be replaced with a real persistence adapter without changing the agent.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


class MockOrdersRepository:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._orders: dict[str, dict[str, Any]] = {
            "ORD-1001": {
                "order_id": "ORD-1001",
                "customer_name": "Alice",
                "email": "alice@example.test",
                "product": "Wireless headphones",
                "amount_inr": Decimal("2499.00"),
                "status": "delivered",
                "payment_status": "paid",
                "return_window_open": True,
                "refund_status": "not_requested",
            },
            "ORD-1002": {
                "order_id": "ORD-1002",
                "customer_name": "Bob",
                "email": "bob@example.test",
                "product": "Mechanical keyboard",
                "amount_inr": Decimal("4999.00"),
                "status": "delivered",
                "payment_status": "paid",
                "return_window_open": True,
                "refund_status": "not_requested",
            },
            "ORD-1003": {
                "order_id": "ORD-1003",
                "customer_name": "Charlie",
                "email": "charlie@example.test",
                "product": "USB-C hub",
                "amount_inr": Decimal("1799.00"),
                "status": "shipped",
                "payment_status": "paid",
                "return_window_open": False,
                "refund_status": "not_requested",
            },
        }

    async def get_order(self, order_id: str) -> dict[str, Any] | None:
        async with self._lock:
            order = self._orders.get(order_id.strip().upper())
            return deepcopy(order) if order else None

    async def calculate_refund(self, order_id: str) -> dict[str, Any]:
        order = await self.get_order(order_id)
        if order is None:
            return {"eligible": False, "reason": "Order not found."}
        if order["payment_status"] != "paid":
            return {"eligible": False, "reason": "Order has not been paid."}
        if order["status"] != "delivered":
            return {"eligible": False, "reason": "Only delivered orders can be refunded."}
        if not order["return_window_open"]:
            return {"eligible": False, "reason": "The return window is closed."}
        if order["refund_status"] == "issued":
            return {"eligible": False, "reason": "A refund has already been issued."}
        return {
            "eligible": True,
            "order_id": order["order_id"],
            "refund_amount_inr": str(order["amount_inr"]),
            "currency": "INR",
            "reason": "Order is paid, delivered, and within the return window.",
        }

    async def issue_refund(self, order_id: str, customer_confirmation: bool) -> dict[str, Any]:
        if not customer_confirmation:
            return {"issued": False, "reason": "Customer confirmation is required."}
        async with self._lock:
            key = order_id.strip().upper()
            order = self._orders.get(key)
            if order is None:
                return {"issued": False, "reason": "Order not found."}
            if order["payment_status"] != "paid" or order["status"] != "delivered" or not order["return_window_open"]:
                return {"issued": False, "reason": "Order is not eligible for a refund."}
            if order["refund_status"] == "issued":
                return {"issued": False, "reason": "Refund already issued."}
            order["refund_status"] = "issued"
            order["refund_issued_at"] = datetime.now(timezone.utc).isoformat()
            return {
                "issued": True,
                "order_id": key,
                "refund_amount_inr": str(order["amount_inr"]),
                "currency": "INR",
                "refund_status": "issued",
                "issued_at": order["refund_issued_at"],
            }


mock_orders = MockOrdersRepository()
