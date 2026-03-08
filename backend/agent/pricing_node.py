"""
ReelTrip LangGraph Agent — Tool-Calling Itinerary Pricing Node.

Implements a PROPER ReAct-style tool-calling agent using:
  - LangGraph's ToolNode (from langgraph.prebuilt) for automatic tool execution
  - ChatGroq.with_structured_output() for type-safe finalization
  - graph.astream_events(version="v2") for granular SSE streaming

Architecture:
  - AgentState TypedDict with: messages, detected_locations, trip_duration_days,
    budget_type, final_itinerary
  - research_agent node: LLM with bound tools decides whether to search or finalize
  - tools node: ToolNode([TavilySearchResults]) auto-dispatches tool calls
  - finalize node: LLM.with_structured_output(TripItinerary) → structured JSON
  - Streaming via astream_events(version="v2") emits on_tool_start, on_tool_end,
    on_chat_model_start, on_chain_end events for real-time frontend updates

### Frontend SSE Consumption (JavaScript):
```javascript
// The /api/plan/stream endpoint yields SSE events as JSON lines:
//   {"type": "status", "message": "Searching the internet to find the best price for Hotels in Goa..."}
//   {"type": "status", "message": "Agent reasoning — analyzing search results..."}
//   {"type": "result", "data": { ... full EnhancedItinerary JSON ... }}
//
// Use fetch + ReadableStream to consume:
//   const response = await fetch('/api/plan/stream', { method: 'POST', body: ... });
//   const reader = response.body.getReader();
//   // read chunks, parse JSON, update UI accordingly
```

This node runs AFTER add_travel_tips and BEFORE finalize_itinerary.
"""

import json
import logging
import os
from typing import Annotated, TypedDict

from langchain_community.tools.tavily_search import TavilySearchResults
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

from core.config import settings
from models.schemas import (
    DaySlotContent,
    EnhancedItinerary,
    FoodRecommendation,
    ReservationLivePrice,
    Reservations,
    StayInfo,
    TabbedDayContent,
    TabbedItineraryDay,
    TransitLeg,
)

logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

MAX_TOOL_ROUNDS = 6  # safety cap — prevents infinite ReAct loops

PRICING_SYSTEM_PROMPT = (
    "You are a live-pricing travel agent. You MUST use the Tavily search tool "
    "to find the cheapest current live prices in INR for hotels, flights, and "
    "transport. Do not hallucinate prices. Verify everything online.\n\n"
    "Search iteratively: first search for hotels, then transport, then activities/entry fees.\n"
    "You must compare prices and select the best current market price that matches the user's budget type.\n"
    "Group geographically close locations on the same day and avoid unrealistic long-distance jumps.\n"
    "Adapt activities to trip type (Solo/Couple/Family/Friends Group).\n"
    "Food recommendations must strictly follow dietary preference and include budget plus mid/premium options each day.\n"
    "Budget math must be exact: total_min and total_max must equal sum of category breakdown values.\n"
    "After gathering enough pricing data (at least 3 tool calls), signal that you are done "
    "by responding WITHOUT any tool calls. The system will then ask you to produce the "
    "final structured itinerary."
)


# ─── Pydantic Models for .with_structured_output() ──────────────────────────
# These are used by the finalization LLM to produce guaranteed-schema JSON.


class StayOutput(BaseModel):
    """Hotel/stay for a single day."""
    area: str = Field(description="Area or neighbourhood")
    hotel_suggestion: str = Field(description="Real hotel name from search results")
    live_price_per_night_inr: int = Field(description="Live price per night in INR from search")
    booking_source: str = Field(description="Website where this price was found")


class FoodItem(BaseModel):
    """A single meal recommendation."""
    meal: str = Field(description="Breakfast, Lunch, or Dinner")
    dish: str = Field(description="Specific dish name")
    place: str = Field(description="Restaurant or cafe name")
    approx_cost_per_person: int = Field(description="Approximate cost per person in INR")


class TimeSlotOutput(BaseModel):
    """A single activity slot (morning/afternoon/evening)."""
    time: str = Field(description="Time range, e.g. '07:00 AM - 11:00 AM'")
    activity: str = Field(description="What to do")
    location: str = Field(description="Place name")
    entry_fee_inr: int = Field(default=0, description="Entry fee in INR (0 if free)")


class DayPlanOutput(BaseModel):
    """A single day in the itinerary."""
    day: int = Field(description="Day number (1-indexed)")
    title: str = Field(description="Creative day title")
    morning: TimeSlotOutput | None = None
    afternoon: TimeSlotOutput | None = None
    evening: TimeSlotOutput | None = None
    stay: StayOutput | None = None
    food_recommendations: list[FoodItem] = Field(default_factory=list)


class LivePriceOutput(BaseModel):
    """One provider quote for a transit leg."""

    provider: str
    price_inr: int = 0
    booking_source: str = "not found"


class TransitLegOutput(BaseModel):
    """A reservation leg covering origin->first destination and inter-city routes."""

    leg_sequence: int
    from_location: str
    to_location: str
    transport_mode: str
    live_prices: list[LivePriceOutput] = Field(default_factory=list)


class ReservationsOutput(BaseModel):
    """Top section contract for reservations tab."""

    transit_legs: list[TransitLegOutput] = Field(default_factory=list)


class DayTabContentOutput(BaseModel):
    """Payload shown for a single day tab."""

    title: str | None = None
    morning: TimeSlotOutput | None = None
    afternoon: TimeSlotOutput | None = None
    evening: TimeSlotOutput | None = None
    hotel: StayOutput | None = None
    food_recommendations: list[FoodItem] = Field(default_factory=list)


class TabbedItineraryOutput(BaseModel):
    """A single day tab item."""

    tab_id: str
    tab_label: str
    content: DayTabContentOutput


class TripItinerary(BaseModel):
    """Top-level structured output model for the frontend two-part layout."""

    reservations: ReservationsOutput
    tabbed_itinerary: list[TabbedItineraryOutput] = Field(default_factory=list)


# ─── AgentState (sub-graph state, per user spec) ────────────────────────────

class AgentState(TypedDict, total=False):
    """
    State for the pricing ReAct sub-graph.
    Uses Annotated[list, add_messages] for proper LangGraph message accumulation.
    """
    messages: Annotated[list, add_messages]
    detected_locations: list[str]
    trip_duration_days: int
    budget_type: str
    origin_city: str
    video_city: str
    selected_cities: list[str]
    final_itinerary: dict


# ─── Tool Setup ───────────────────────────────────────────────────────────────

def _get_tavily_tool() -> TavilySearchResults:
    """Create TavilySearchResults tool; sets env var from settings."""
    os.environ["TAVILY_API_KEY"] = settings.TAVILY_API_KEY or ""
    return TavilySearchResults(max_results=4)


# ─── LLM Setup ───────────────────────────────────────────────────────────────

def _get_llm() -> ChatGroq:
    """Create the ChatGroq LLM instance."""
    return ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=settings.GROQ_API_KEY,
        temperature=0.3,
        max_tokens=4096,
    )


# ─── Sub-graph Nodes ─────────────────────────────────────────────────────────

def research_agent(state: AgentState) -> dict:
    """
    ReAct reasoning node: LLM with bound tools decides whether to search
    (returns tool_calls) or signal completion (returns plain text).
    """
    llm = _get_llm()
    tavily_tool = _get_tavily_tool()
    llm_with_tools = llm.bind_tools([tavily_tool])

    response = llm_with_tools.invoke(state["messages"])
    return {"messages": [response]}


def should_continue(state: AgentState) -> str:
    """
    Router: checks the last AI message for tool_calls.
    - If tool_calls present AND under MAX_TOOL_ROUNDS → "tools" (ToolNode)
    - Otherwise → "finalize"
    """
    messages = state["messages"]
    last_msg = messages[-1]

    # Count how many AI messages with tool_calls we've had (approximates rounds)
    tool_rounds = sum(
        1 for m in messages
        if isinstance(m, AIMessage) and hasattr(m, "tool_calls") and m.tool_calls
    )

    if (
        isinstance(last_msg, AIMessage)
        and hasattr(last_msg, "tool_calls")
        and last_msg.tool_calls
        and tool_rounds < MAX_TOOL_ROUNDS
    ):
        return "tools"
    return "finalize"


def finalize(state: AgentState) -> dict:
    """
    Finalization node: uses LLM.with_structured_output(TripItinerary) to
    produce a guaranteed-schema JSON itinerary from the conversation history.

    Falls back to manual JSON parsing if structured output fails.
    """
    llm = _get_llm()

    # Build a finalization prompt that includes the full conversation context
    finalize_prompt = (
        "Based on ALL the search results and information gathered in this conversation, "
        "produce the final complete travel itinerary in TWO sections: reservations and tabbed_itinerary. "
        "Reservations MUST include the full journey legs: origin_city to first destination, plus every inter-city leg. "
        "Every leg MUST include at least one live_prices entry. "
        "Every hotel price, transport cost, and entry fee MUST come from the search results above. "
        "Do NOT hallucinate prices. If a price was not found, use 0 and booking_source='not found'. "
        "Return ONLY raw JSON matching the schema."
    )

    # Attempt structured output via .with_structured_output()
    try:
        structured_llm = llm.with_structured_output(TripItinerary)
        messages = list(state["messages"]) + [HumanMessage(content=finalize_prompt)]
        result = structured_llm.invoke(messages)

        if isinstance(result, TripItinerary):
            normalized = _normalize_final_itinerary(result.model_dump(by_alias=True), state)
            return {"final_itinerary": normalized}
        elif isinstance(result, dict):
            normalized = _normalize_final_itinerary(result, state)
            return {"final_itinerary": normalized}
    except Exception as e:
        logger.warning("[finalize] Structured output failed, attempting fallback: %s", e)

    # Fallback: ask LLM to produce raw JSON and parse manually
    try:
        fallback_prompt = (
            f"{finalize_prompt}\n\n"
            "Respond with ONLY a valid JSON object matching the TripItinerary schema. "
            "No markdown, no explanation — just the JSON."
        )
        messages = list(state["messages"]) + [HumanMessage(content=fallback_prompt)]
        response = llm.invoke(messages)
        raw_text = response.content or ""

        # Strip markdown fences
        import re
        cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)

        result = json.loads(cleaned.strip())
        normalized = _normalize_final_itinerary(result, state)
        return {"final_itinerary": normalized}
    except Exception as e2:
        logger.error("[finalize] Fallback also failed: %s", e2)
        # Return minimal contract-compliant structure so frontend never renders empty.
        return {
            "final_itinerary": _normalize_final_itinerary({}, state),
        }


def _normalize_final_itinerary(raw: dict, state: AgentState) -> dict:
    """
    Enforce the required frontend contract:
    - Top-level keys: reservations + tabbed_itinerary
    - reservations.transit_legs must include origin->first destination and each inter-city leg
    - tabbed_itinerary must contain one tab per requested day
    """
    normalized = dict(raw or {})

    reservations = dict(normalized.get("reservations") or {})
    transit_legs = list(reservations.get("transit_legs") or [])

    # Route chain: origin -> video_city -> selected city sequence (deduplicated in-order)
    origin = str(state.get("origin_city") or "").strip()
    video_city = str(state.get("video_city") or "").strip()
    selected = state.get("selected_cities") or []
    if isinstance(selected, str):
        selected = [s.strip() for s in selected.split(",") if s.strip()]

    route_chain: list[str] = []
    for city in [origin, video_city, *selected]:
        if isinstance(city, str) and city.strip() and (not route_chain or route_chain[-1].lower() != city.strip().lower()):
            route_chain.append(city.strip())

    # If LLM omitted legs, deterministically create all required journey legs.
    if len(route_chain) >= 2 and not transit_legs:
        generated = []
        for idx in range(len(route_chain) - 1):
            generated.append(
                {
                    "leg_sequence": idx + 1,
                    "from_location": route_chain[idx],
                    "to_location": route_chain[idx + 1],
                    "transport_mode": "Flight" if idx == 0 else "Train",
                    "live_prices": [
                        {
                            "provider": "not found",
                            "price_inr": 0,
                            "booking_source": "not found",
                        }
                    ],
                }
            )
        transit_legs = generated

    # Normalize each leg and guarantee at least one quote.
    normalized_legs = []
    for idx, leg in enumerate(transit_legs):
        if not isinstance(leg, dict):
            continue
        from_loc = str(leg.get("from_location") or leg.get("from") or "").strip()
        to_loc = str(leg.get("to_location") or leg.get("to") or "").strip()
        mode = str(leg.get("transport_mode") or leg.get("mode") or "Flight").strip() or "Flight"
        quotes = leg.get("live_prices") or []
        if not quotes:
            fallback_price = int(leg.get("live_price_inr", 0) or 0)
            fallback_source = str(leg.get("booking_source") or "not found")
            quotes = [
                {
                    "provider": "not found",
                    "price_inr": fallback_price,
                    "booking_source": fallback_source,
                }
            ]

        clean_quotes = []
        for quote in quotes:
            if not isinstance(quote, dict):
                continue
            clean_quotes.append(
                {
                    "provider": str(quote.get("provider") or "unknown"),
                    "price_inr": int(quote.get("price_inr", 0) or 0),
                    "booking_source": str(quote.get("booking_source") or "not found"),
                }
            )

        if from_loc and to_loc:
            normalized_legs.append(
                {
                    "leg_sequence": int(leg.get("leg_sequence", idx + 1) or (idx + 1)),
                    "from_location": from_loc,
                    "to_location": to_loc,
                    "transport_mode": mode,
                    "live_prices": clean_quotes or [
                        {
                            "provider": "unknown",
                            "price_inr": 0,
                            "booking_source": "not found",
                        }
                    ],
                }
            )

    normalized_legs.sort(key=lambda x: x.get("leg_sequence", 0))
    reservations["transit_legs"] = normalized_legs
    normalized["reservations"] = reservations

    tabbed = list(normalized.get("tabbed_itinerary") or [])
    requested_days = int(state.get("trip_duration_days", 0) or 0)

    # Backward-compat conversion if model returned old day_wise_plan shape.
    if not tabbed and normalized.get("day_wise_plan"):
        old_days = list(normalized.get("day_wise_plan") or [])
        tabbed = []
        for i, d in enumerate(old_days):
            tabbed.append(
                {
                    "tab_id": f"day_{i + 1}",
                    "tab_label": f"Day {i + 1}",
                    "content": {
                        "title": d.get("title", f"Day {i + 1}"),
                        "morning": d.get("morning"),
                        "afternoon": d.get("afternoon"),
                        "evening": d.get("evening"),
                        "hotel": d.get("stay") or d.get("hotel"),
                        "food_recommendations": d.get("food_recommendations", []),
                    },
                }
            )

    if requested_days > 0:
        if not tabbed:
            tabbed = []
        if len(tabbed) < requested_days:
            for i in range(len(tabbed), requested_days):
                tabbed.append(
                    {
                        "tab_id": f"day_{i + 1}",
                        "tab_label": f"Day {i + 1}",
                        "content": {"title": f"Day {i + 1}"},
                    }
                )
        elif len(tabbed) > requested_days:
            tabbed = tabbed[:requested_days]

    normalized_tabbed = []
    for i, tab in enumerate(tabbed):
        if not isinstance(tab, dict):
            continue
        content = dict(tab.get("content") or {})
        normalized_tabbed.append(
            {
                "tab_id": str(tab.get("tab_id") or f"day_{i + 1}"),
                "tab_label": str(tab.get("tab_label") or f"Day {i + 1}"),
                "content": {
                    "title": content.get("title") or f"Day {i + 1}",
                    "morning": content.get("morning"),
                    "afternoon": content.get("afternoon"),
                    "evening": content.get("evening"),
                    "hotel": content.get("hotel") or content.get("stay"),
                    "food_recommendations": list(content.get("food_recommendations") or []),
                },
            }
        )
    normalized["tabbed_itinerary"] = normalized_tabbed

    return normalized


# ─── Sub-graph Builder ───────────────────────────────────────────────────────

def _build_pricing_subgraph():
    """
    Build and compile the ReAct pricing sub-graph using ToolNode.

    Graph structure:
        research_agent → (has tool_calls?) → tools (ToolNode) → research_agent
                                           ↘ finalize → END
    """
    tavily_tool = _get_tavily_tool()

    # ToolNode from langgraph.prebuilt handles automatic tool dispatch
    tool_node = ToolNode([tavily_tool])

    graph = StateGraph(AgentState)

    graph.add_node("research_agent", research_agent)
    graph.add_node("tools", tool_node)
    graph.add_node("finalize", finalize)

    graph.set_entry_point("research_agent")
    graph.add_conditional_edges("research_agent", should_continue, {
        "tools": "tools",
        "finalize": "finalize",
    })
    graph.add_edge("tools", "research_agent")
    graph.add_edge("finalize", END)

    return graph.compile()


_pricing_subgraph = None


def _get_pricing_subgraph():
    """Lazy singleton for the compiled pricing sub-graph."""
    global _pricing_subgraph
    if _pricing_subgraph is None:
        _pricing_subgraph = _build_pricing_subgraph()
    return _pricing_subgraph


# ─── Map to EnhancedItinerary (for parent pipeline compatibility) ────────────

def _map_to_enhanced_itinerary(raw: dict) -> EnhancedItinerary:
    """
    Convert the raw TripItinerary dict (from .with_structured_output or fallback)
    into the EnhancedItinerary Pydantic model used by the parent pipeline.
    """
    reservations_raw = dict(raw.get("reservations") or {})
    legs: list[TransitLeg] = []
    for leg in reservations_raw.get("transit_legs", []):
        if not isinstance(leg, dict):
            continue
        quotes: list[ReservationLivePrice] = []
        for quote in leg.get("live_prices", []):
            if not isinstance(quote, dict):
                continue
            quotes.append(
                ReservationLivePrice(
                    provider=str(quote.get("provider") or "unknown"),
                    price_inr=int(quote.get("price_inr", 0) or 0),
                    booking_source=quote.get("booking_source"),
                )
            )

        legs.append(
            TransitLeg(
                leg_sequence=int(leg.get("leg_sequence", len(legs) + 1) or (len(legs) + 1)),
                from_location=str(leg.get("from_location") or ""),
                to_location=str(leg.get("to_location") or ""),
                transport_mode=str(leg.get("transport_mode") or "Flight"),
                live_prices=quotes,
            )
        )

    tabbed_days: list[TabbedItineraryDay] = []
    for i, tab in enumerate(raw.get("tabbed_itinerary", [])):
        if not isinstance(tab, dict):
            continue
        content = dict(tab.get("content") or {})

        def _slot(slot_data: dict | None) -> DaySlotContent | None:
            if not isinstance(slot_data, dict):
                return None
            return DaySlotContent(
                time=slot_data.get("time"),
                activity=slot_data.get("activity"),
                location=slot_data.get("location"),
                entry_fee_inr=int(slot_data.get("entry_fee_inr", 0) or 0),
            )

        hotel_raw = content.get("hotel") or content.get("stay")
        hotel = None
        if isinstance(hotel_raw, dict):
            hotel = StayInfo(
                area=hotel_raw.get("area"),
                hotel_suggestion=hotel_raw.get("hotel_suggestion"),
                live_price_per_night_inr=int(hotel_raw.get("live_price_per_night_inr", 0) or 0),
                booking_source=hotel_raw.get("booking_source"),
            )

        foods: list[FoodRecommendation] = []
        for f in content.get("food_recommendations", []):
            if not isinstance(f, dict):
                continue
            foods.append(
                FoodRecommendation(
                    meal=str(f.get("meal") or "Meal"),
                    dish=f.get("dish"),
                    place=f.get("place"),
                    approx_cost_per_person=int(f.get("approx_cost_per_person", 0) or 0),
                )
            )

        tabbed_days.append(
            TabbedItineraryDay(
                tab_id=str(tab.get("tab_id") or f"day_{i + 1}"),
                tab_label=str(tab.get("tab_label") or f"Day {i + 1}"),
                content=TabbedDayContent(
                    title=content.get("title") or f"Day {i + 1}",
                    morning=_slot(content.get("morning")),
                    afternoon=_slot(content.get("afternoon")),
                    evening=_slot(content.get("evening")),
                    hotel=hotel,
                    food_recommendations=foods,
                ),
            )
        )

    return EnhancedItinerary(
        reservations=Reservations(transit_legs=legs),
        tabbed_itinerary=tabbed_days,
    )


# ─── Prompt Builder ──────────────────────────────────────────────────────────

def _build_user_prompt(parent_state: dict) -> str:
    """Build the initial user prompt with context from the parent pipeline state."""
    dest = parent_state.get("destination_name", "Unknown Destination")
    trip_days = parent_state.get("trip_days", 2)
    budget_tier = parent_state.get("budget_tier", "mid-range")
    activity_type = parent_state.get("activity_type", "general")
    video_city = parent_state.get("video_city", dest)
    origin_city = parent_state.get("origin_city", "")
    selected_cities = parent_state.get("selected_cities", []) or []
    transport_mode = parent_state.get("transport_mode", "train")
    trip_type = parent_state.get("trip_type", "Solo")
    family_members = int(parent_state.get("family_members", 1) or 1)
    adults_count = int(parent_state.get("adults_count", 1) or 1)
    children_count = int(parent_state.get("children_count", 0) or 0)
    senior_citizens_count = int(parent_state.get("senior_citizens_count", 0) or 0)
    estimated_budget_inr = parent_state.get("estimated_budget_inr", 0)
    dietary_preference = parent_state.get("dietary_preference", "No Preference")
    special_notes = parent_state.get("special_notes", "")
    all_places = parent_state.get("all_places", [])
    analysis = parent_state.get("analysis")
    days = parent_state.get("days", [])
    budget = parent_state.get("budget")

    plan_parts = []
    if days:
        for d in days:
            slot_names = [s.place_name for s in d.slots] if d.slots else []
            plan_parts.append(f"Day {d.day_number} ({d.theme}): {', '.join(slot_names)}")
    if budget:
        plan_parts.append(
            f"Budget estimate: INR {budget.total_min}-{budget.total_max} ({budget.budget_tier})"
        )
    plan_context = "\n".join(plan_parts) if plan_parts else "No existing plan."

    transcript = ""
    detected_locations = []
    if analysis:
        if analysis.transcript and analysis.transcript.text:
            transcript = analysis.transcript.text[:400]
        detected_locations = analysis.candidate_locations or []

    place_names = [p.get("name", "") for p in all_places[:8]]

    return f"""Generate a complete {trip_days}-day travel itinerary for {dest} with LIVE pricing.

## User Preferences
- Trip Type: {trip_type}
- Activity Type: {activity_type}
- Video City (default destination): {video_city}
- Origin City: {origin_city or 'not provided'}
- Inter-city route preference: {', '.join(selected_cities) if selected_cities else 'not provided'}
- Total Travelers: {family_members}
- Adults: {adults_count}, Children: {children_count}, Seniors: {senior_citizens_count}
- Budget Tier: {budget_tier}
- Estimated Budget: INR {estimated_budget_inr or 'not specified'}
- Transport: {transport_mode}
- Dietary: {dietary_preference}
- Special Notes: {special_notes or 'None'}

## Known Places
{', '.join(place_names) if place_names else 'None detected'}

## Existing Plan Context
{plan_context}

## Video Transcript (excerpt)
{transcript or 'Not available'}

## INSTRUCTIONS
1. Use the tavily_search_results tool to search for:
    - "{budget_tier} hotels in {dest} price per night INR 2026"
    - "entry fee ticket price {dest} tourist attractions 2026"
    - "restaurant food cost {dest} {dietary_preference} {activity_type}"
    - "flight ticket {origin_city or 'India'} to {video_city} price INR"
2. For each inter-city leg in this chain, search leg-specific transit prices:
    {origin_city or 'origin'} -> {video_city or dest} -> {', '.join(selected_cities) if selected_cities else '(no extra cities)'}
3. In final JSON, output EXACT top-level keys:
    - reservations.transit_legs[] with leg_sequence, from_location, to_location, transport_mode, live_prices[]
    - tabbed_itinerary[] with tab_id, tab_label, content(morning, afternoon, evening, hotel)
4. reservations.transit_legs MUST include:
    - Leg 1: origin_city -> first destination
    - Additional legs between each destination city during the trip
5. Price everything for {family_members} travelers ({adults_count} adults, {children_count} children, {senior_citizens_count} seniors).
6. Do NOT hallucinate prices — if missing, use price_inr=0 and booking_source="not found"."""


# ─── Async Streaming Runner (uses astream_events v2) ─────────────────────────

async def run_pricing_agent_streaming(parent_state: dict):
    """
    Async generator that runs the pricing sub-graph and yields SSE events
    using graph.astream_events(version="v2") for granular event tracking.

    Yields dicts:
        {"type": "status", "message": "Searching the internet to find the best price for Hotels in Goa..."}
        {"type": "status", "message": "Agent reasoning — analyzing search results..."}
        {"type": "status", "message": "Formatting final itinerary with live prices..."}
        {"type": "result", "data": { ... full EnhancedItinerary dict ... }}

    ### How to consume from the frontend (JavaScript):
    ```javascript
    // Use fetch + ReadableStream for SSE:
    const response = await fetch('/api/plan/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestBody),
    });
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const lines = decoder.decode(value).split('\\n');
        for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const data = JSON.parse(line.slice(6));
            if (data.type === 'status') {
                // Update UI status text: data.message
                document.getElementById('pricing-stream-status').textContent = data.message;
            } else if (data.type === 'result') {
                // data.data is the full enhanced itinerary JSON (or null)
                renderEnhancedItinerary(data.data);
            }
        }
    }
    ```
    """
    if not settings.tavily_available:
        yield {"type": "status", "message": "Tavily API not configured — skipping live pricing"}
        yield {"type": "result", "data": None}
        return

    subgraph = _get_pricing_subgraph()
    user_prompt = _build_user_prompt(parent_state)
    dest = parent_state.get("destination_name", "destination")

    # Extract detected locations from parent state for status messages
    detected_locations = []
    analysis = parent_state.get("analysis")
    if analysis and hasattr(analysis, "candidate_locations"):
        detected_locations = analysis.candidate_locations or []

    initial_state: AgentState = {
        "messages": [
            SystemMessage(content=PRICING_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ],
        "detected_locations": detected_locations,
        "trip_duration_days": parent_state.get("trip_days", 2),
        "budget_type": parent_state.get("budget_tier", "mid-range"),
        "origin_city": parent_state.get("origin_city", ""),
        "video_city": parent_state.get("video_city", ""),
        "selected_cities": parent_state.get("selected_cities", []),
        "final_itinerary": {},
    }

    yield {"type": "status", "message": f"Starting live price search for {dest}..."}

    try:
        # Use astream_events(version="v2") for granular event streaming
        # Event kinds we care about:
        #   on_tool_start  → emit status about what's being searched
        #   on_tool_end    → search complete
        #   on_chat_model_start → agent is reasoning
        #   on_chain_end   → finalize node produced result
        async for event in subgraph.astream_events(initial_state, version="v2"):
            kind = event.get("event", "")
            name = event.get("name", "")

            # ── Tool start: emit "Searching the internet..." status ──
            if kind == "on_tool_start":
                tool_input = event.get("data", {}).get("input", {})
                query = ""
                if isinstance(tool_input, dict):
                    query = tool_input.get("query", "")
                elif isinstance(tool_input, str):
                    query = tool_input
                if query:
                    yield {
                        "type": "status",
                        "message": f'Searching the internet to find the best price for "{query}"...',
                    }

            # ── Tool end: search results received ──
            elif kind == "on_tool_end":
                yield {"type": "status", "message": "Search results received, analyzing..."}

            # ── Chat model start: agent is reasoning ──
            elif kind == "on_chat_model_start":
                # Only emit for research_agent node reasoning, not finalize
                tags = event.get("tags", [])
                if "finalize" not in name.lower():
                    yield {"type": "status", "message": "Agent reasoning — analyzing search results..."}

            # ── Chain end: extract final_itinerary whenever present ──
            elif kind == "on_chain_end":
                output = event.get("data", {}).get("output", {})
                raw_json = output.get("final_itinerary", {}) if isinstance(output, dict) else {}

                if raw_json and isinstance(raw_json, dict) and (
                    raw_json.get("reservations") is not None or raw_json.get("tabbed_itinerary") is not None
                ):
                    try:
                        enhanced = _map_to_enhanced_itinerary(raw_json)
                        yield {"type": "status", "message": "Live pricing complete!"}
                        yield {"type": "result", "data": enhanced.model_dump()}
                        return  # done — no more events needed
                    except Exception as e:
                        logger.error("[pricing_stream] Parse error: %s", e)
                        yield {"type": "status", "message": "Failed to parse pricing results"}
                        yield {"type": "result", "data": None}
                        return

        # If we exhausted all events without hitting finalize result, check final state
        yield {"type": "status", "message": "Pricing search completed"}
        yield {"type": "result", "data": None}

    except Exception as e:
        logger.error("[pricing_stream] Fatal error: %s", e)
        yield {"type": "status", "message": f"Pricing search error: {str(e)[:100]}"}
        yield {"type": "result", "data": None}


# ─── Synchronous Node (for non-streaming /api/plan) ──────────────────────────

def node_itinerary_pricing(state: dict, config: dict) -> dict:
    """
    LangGraph Node: Itinerary Intelligence & Pricing (synchronous).

    Runs the ReAct pricing sub-graph with ToolNode synchronously.
    For streaming, use run_pricing_agent_streaming() instead.

    This node plugs into the parent pipeline graph (AgentState from state.py).
    """
    if not settings.tavily_available:
        logger.warning("[itinerary_pricing] Tavily API key not configured — skipping")
        return {
            "enhanced_itinerary": None,
            "errors": ["itinerary_pricing skipped: TAVILY_API_KEY not configured"],
        }

    try:
        subgraph = _get_pricing_subgraph()
        user_prompt = _build_user_prompt(state)

        # Extract detected locations from parent state
        detected_locations = []
        analysis = state.get("analysis")
        if analysis and hasattr(analysis, "candidate_locations"):
            detected_locations = analysis.candidate_locations or []

        initial_sub_state: AgentState = {
            "messages": [
                SystemMessage(content=PRICING_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ],
            "detected_locations": detected_locations,
            "trip_duration_days": state.get("trip_days", 2),
            "budget_type": state.get("budget_tier", "mid-range"),
            "origin_city": state.get("origin_city", ""),
            "video_city": state.get("video_city", ""),
            "selected_cities": state.get("selected_cities", []),
            "final_itinerary": {},
        }

        final_state = subgraph.invoke(initial_sub_state)
        raw_json = final_state.get("final_itinerary")

        if not raw_json:
            raise ValueError("Sub-graph completed but final_itinerary is empty")

        enhanced = _map_to_enhanced_itinerary(raw_json)

        logger.info(
            "[itinerary_pricing] Done: %d day tabs, %d reservation legs",
            len(enhanced.tabbed_itinerary),
            len(enhanced.reservations.transit_legs),
        )

        return {"enhanced_itinerary": enhanced, "errors": []}

    except Exception as e:
        logger.error("[itinerary_pricing] Error: %s", e)
        return {
            "enhanced_itinerary": None,
            "errors": [f"itinerary_pricing failed (non-fatal): {str(e)}"],
        }
