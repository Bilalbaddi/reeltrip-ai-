"""
ReelTrip LangGraph Agent — Graph Assembly.

This module builds and compiles the StateGraph.
The compiled graph is created once (lazily) and reused across requests.

Usage:
    from agent.graph import run_planning_agent
    itinerary = await run_planning_agent(url, platform, metadata, analysis, location)
"""

import asyncio
import logging
from datetime import datetime, timezone

from groq import Groq
from langgraph.graph import END, StateGraph

from agent.nodes import (
    node_add_travel_tips,
    node_enrich_activities,
    node_estimate_budget,
    node_finalize_itinerary,
    node_load_context,
    node_plan_days,
)
from agent.state import AgentState
from core.config import settings
from models.schemas import (
    ContentAnalysis,
    ItineraryPlan,
    LocationResult,
    VideoMetadata,
)

logger = logging.getLogger(__name__)


def build_graph():
    """
    Assembles and compiles the ReelTrip planning StateGraph.

    Graph structure (linear pipeline):
        load_context -> plan_days -> enrich_activities
        -> estimate_budget -> add_travel_tips -> finalize_itinerary -> END
    """
    graph = StateGraph(AgentState)

    # Register all nodes
    graph.add_node("load_context", node_load_context)
    graph.add_node("plan_days", node_plan_days)
    graph.add_node("enrich_activities", node_enrich_activities)
    graph.add_node("estimate_budget", node_estimate_budget)
    graph.add_node("add_travel_tips", node_add_travel_tips)
    graph.add_node("finalize_itinerary", node_finalize_itinerary)

    # Define edges (linear flow)
    graph.set_entry_point("load_context")
    graph.add_edge("load_context", "plan_days")
    graph.add_edge("plan_days", "enrich_activities")
    graph.add_edge("enrich_activities", "estimate_budget")
    graph.add_edge("estimate_budget", "add_travel_tips")
    graph.add_edge("add_travel_tips", "finalize_itinerary")
    graph.add_edge("finalize_itinerary", END)

    return graph.compile()


# Module-level compiled graph — built once, reused
_compiled_graph = None


def get_compiled_graph():
    """Returns the module-level compiled graph, building it if not yet built."""
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_graph()
    return _compiled_graph


async def run_planning_agent(
    url: str,
    platform: str,
    metadata: VideoMetadata | None,
    analysis: ContentAnalysis | None,
    location: LocationResult | None,
    trip_days: int | None = None,
    budget_tier: str = "mid-range",
) -> ItineraryPlan:
    """
    Runs the full LangGraph planning agent asynchronously.

    LangGraph's graph.invoke() is synchronous — this function wraps it in
    run_in_executor to avoid blocking the FastAPI event loop.

    Returns an ItineraryPlan. Never raises — on failure returns ItineraryPlan
    with planning_skipped=True.
    """
    if not settings.groq_available:
        return ItineraryPlan(
            url=url,
            platform=platform,
            destination_name="Unknown",
            trip_duration_days=trip_days or 2,
            overview="Planning skipped.",
            days=[],
            planning_skipped=True,
            planning_skip_reason="GROQ_API_KEY not configured.",
            planned_at=datetime.now(timezone.utc),
        )

    graph = get_compiled_graph()
    groq_client = Groq(api_key=settings.GROQ_API_KEY)

    # Build initial state
    initial_state = {
        "url": url,
        "platform": platform,
        "trip_days": trip_days or 0,  # 0 = auto-calculate in load_context
        "budget_tier": budget_tier,
        "metadata": metadata,
        "analysis": analysis,
        "location": location,
        "destination_name": "",
        "all_places": [],
        "days": [],
        "overview": "",
        "best_time_to_visit": None,
        "budget": None,
        "travel_tips": [],
        "itinerary": None,
        "errors": [],
        "planning_failed": False,
        "retry_count": 0,
    }

    # Config passed to every node via the `config` parameter
    graph_config = {
        "configurable": {
            "groq_client": groq_client,
        }
    }

    def _invoke_sync():
        return graph.invoke(initial_state, config=graph_config)

    try:
        loop = asyncio.get_event_loop()
        final_state = await loop.run_in_executor(None, _invoke_sync)

        itinerary = final_state.get("itinerary")
        if itinerary is None:
            raise ValueError("Graph completed but itinerary is None")

        if final_state.get("errors"):
            logger.warning(
                "[run_planning_agent] Completed with errors: %s",
                final_state["errors"],
            )

        return itinerary

    except Exception as e:
        logger.error("[run_planning_agent] Fatal error: %s", e)
        return ItineraryPlan(
            url=url,
            platform=platform,
            destination_name="Unknown",
            trip_duration_days=trip_days or 2,
            overview="Itinerary planning failed due to an unexpected error.",
            days=[],
            planning_skipped=True,
            planning_skip_reason=str(e),
            planned_at=datetime.now(timezone.utc),
        )
