"""Tool Router: Progressive Tier 1 ~ Tier 4 Routing and Policy Pre-check."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.sentinel import enforce_tool_policy


@dataclass(frozen=True)
class ToolRouteDecision:
    tool_name: str
    executor_tier: str
    risk_level: str
    default_node_id: str | None


_TOOL_TIER_MAP: dict[str, tuple[str, str | None]] = {
    "planner.travel_dag": ("INTERNAL", None),
    "planner.llm_assistant": ("TIER1_API", None),
    "probe.weather_and_plan": ("TIER1_API", None),
    "probe.web_scraper": ("TIER1_API", "nde_runtime_playwright"),
    "sentinel.scan_indirect_injection": ("INTERNAL", None),
    "connector.multi_travel_parity": ("TIER3_DEVICE_NODE", "nde_browser_ctrip"),
    "connector.12306_quote": ("TIER3_DEVICE_NODE", "nde_browser_12306"),
    "connector.monitor_probe": ("TIER2_PLAYWRIGHT", "nde_runtime_playwright"),
    "verifier.quote_parity": ("INTERNAL", None),
    "verifier.clean_extract": ("INTERNAL", None),
    "verifier.order_ledger": ("INTERNAL", None),
    "reconciler.query_before_retry": ("TIER3_DEVICE_NODE", "nde_browser_ctrip"),
    "sentinel.param_hash_gate": ("INTERNAL", None),
    "executor.submit_travel_orders": ("TIER3_DEVICE_NODE", "nde_browser_ctrip"),
}


def route_tool(
    db: Session,
    *,
    tool_name: str,
    task_id: str | None = None,
    step_id: str | None = None,
    tainted_by_external_web: bool = False,
) -> ToolRouteDecision:
    """Validate tool via Sentinel policy engine and assign progressive execution tier."""
    risk_level = enforce_tool_policy(
        db,
        tool_name=tool_name,
        task_id=task_id,
        step_id=step_id,
        tainted_by_external_web=tainted_by_external_web,
    )
    tier, node_id = _TOOL_TIER_MAP.get(tool_name, ("TIER1_API", None))
    return ToolRouteDecision(
        tool_name=tool_name,
        executor_tier=tier,
        risk_level=risk_level,
        default_node_id=node_id,
    )
