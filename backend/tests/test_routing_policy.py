from types import SimpleNamespace

from app.gateway.routing import RoutingEngine


def provider(name, input_rate, output_rate, priority=100, latency=1000, quality=0.8):
    return SimpleNamespace(
        name=name,
        input_cost_per_1k_tokens_inr=input_rate,
        output_cost_per_1k_tokens_inr=output_rate,
        cost_per_1k_tokens=0,
        priority=priority,
        estimated_latency_ms=latency,
        quality_score=quality,
    )


def test_cheapest_routing_uses_input_and_output_rates():
    engine = RoutingEngine.__new__(RoutingEngine)
    expensive = provider("expensive", 0.10, 0.20, priority=1)
    cheap = provider("cheap", 0.01, 0.02, priority=99)

    ordered = engine._sort_candidates([expensive, cheap], "cheapest")

    assert [item.name for item in ordered] == ["cheap", "expensive"]


def test_fastest_routing_uses_estimated_latency():
    engine = RoutingEngine.__new__(RoutingEngine)
    slow = provider("slow", 0, 0, latency=5000)
    fast = provider("fast", 0, 0, latency=100)

    ordered = engine._sort_candidates([slow, fast], "fastest")

    assert [item.name for item in ordered] == ["fast", "slow"]
