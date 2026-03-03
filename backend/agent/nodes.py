"""
ReelTrip LangGraph Agent — Node Functions.

Each function in this file is a LangGraph node.
Every node:
  - Receives the full AgentState dict as its first argument
  - Receives a RunnableConfig as its second argument (contains groq_client)
  - Returns a PARTIAL dict of state fields to update
  - NEVER raises — catches all exceptions and returns error info in state
  - Logs all errors with logging.error() before continuing

Node execution order (defined in graph.py):
  load_context -> plan_days -> enrich_activities -> estimate_budget
  -> add_travel_tips -> finalize_itinerary
"""

import json
import logging
import re
from datetime import datetime, timezone

from groq import Groq
from langchain_core.runnables import RunnableConfig

from agent.prompts import (
    ENRICH_ACTIVITIES_PROMPT,
    ESTIMATE_BUDGET_PROMPT,
    PLAN_DAYS_PROMPT,
    TRAVEL_TIPS_PROMPT,
)
from models.schemas import (
    BudgetBreakdown,
    DayPlan,
    ItineraryPlan,
    TimeSlot,
    TravelTip,
    TripBudget,
)

logger = logging.getLogger(__name__)


# ─── Utility ──────────────────────────────────────────────────────────────────


def _strip_code_fences(text: str) -> str:
    """Removes markdown code fences (```json ... ```) from LLM responses."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s*```$", "", text, flags=re.MULTILINE)
    return text.strip()


def _call_groq_json(
    client: Groq, system: str, user: str, max_tokens: int = 2000
) -> dict | list:
    """
    Calls Groq LLM, strips code fences, and parses JSON.
    Returns parsed dict or list.
    Raises ValueError if JSON parsing fails.
    This is a SYNC function — called directly inside LangGraph nodes
    (the entire graph.invoke() runs in run_in_executor).
    """
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=0.3,
    )
    raw = response.choices[0].message.content
    cleaned = _strip_code_fences(raw)
    return json.loads(cleaned)


def _calculate_trip_days(location) -> int:
    """
    Determines optimal trip days based on available places.
    1-3 places -> 1 day, 4-7 -> 2 days, 8-12 -> 3 days, 13+ -> 4 days (cap).
    """
    total_places = 0
    if location:
        if location.primary_place and location.primary_place.validated:
            total_places += 1
        total_places += len(location.validated_places or [])
        total_places += len(location.nearby_attractions or [])
        total_places += len(location.nearby_restaurants or [])

    if total_places <= 3:
        return 1
    elif total_places <= 7:
        return 2
    elif total_places <= 12:
        return 3
    else:
        return 4


def _build_places_list(location) -> list[dict]:
    """
    Builds a flat list of all known places from LocationResult.
    Each item: {name, address, google_maps_url, category, rating}
    Deduplicates by name (case-insensitive).
    """
    places = []
    if not location:
        return places

    if location.primary_place and location.primary_place.validated:
        p = location.primary_place
        places.append(
            {
                "name": p.name or p.raw_name,
                "address": p.formatted_address,
                "google_maps_url": p.google_maps_url,
                "category": "primary",
                "rating": p.rating,
            }
        )

    for vp in location.validated_places or []:
        if vp.validated and vp.name:
            places.append(
                {
                    "name": vp.name,
                    "address": vp.formatted_address,
                    "google_maps_url": vp.google_maps_url,
                    "category": vp.location_type or "place",
                    "rating": vp.rating,
                }
            )

    for np in location.nearby_attractions or []:
        places.append(
            {
                "name": np.name,
                "address": np.vicinity,
                "google_maps_url": None,
                "category": "attraction",
                "rating": np.rating,
            }
        )

    for np in location.nearby_restaurants or []:
        places.append(
            {
                "name": np.name,
                "address": np.vicinity,
                "google_maps_url": None,
                "category": "restaurant",
                "rating": np.rating,
            }
        )

    for np in location.nearby_stays or []:
        places.append(
            {
                "name": np.name,
                "address": np.vicinity,
                "google_maps_url": None,
                "category": "stay",
                "rating": np.rating,
            }
        )

    # Deduplicate by name (case-insensitive)
    seen = set()
    unique = []
    for p in places:
        key = p["name"].lower().strip()
        if key not in seen:
            seen.add(key)
            unique.append(p)

    return unique


# ─── NODE 1: load_context ─────────────────────────────────────────────────────


def node_load_context(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 1: Load and assemble travel context.
    Reads metadata, analysis, and location from state.
    Builds the flat places list and determines trip_days if not already set.
    """
    try:
        location = state.get("location")
        analysis = state.get("analysis")
        metadata = state.get("metadata")

        # Determine destination name
        dest_name = "Unknown Destination"
        if location and location.primary_place and location.primary_place.name:
            dest_name = location.primary_place.name
        elif location and location.ranked_locations:
            dest_name = location.ranked_locations[0].name
        elif metadata and metadata.title:
            dest_name = metadata.title[:50]

        # Build places list
        all_places = _build_places_list(location)

        # Determine trip_days (use provided value or auto-calculate)
        trip_days = state.get("trip_days") or 0
        if trip_days <= 0:
            trip_days = _calculate_trip_days(location)
        trip_days = max(1, min(4, trip_days))  # clamp to 1-4

        logger.info(
            "[load_context] Destination: %s, Places: %d, Days: %d",
            dest_name,
            len(all_places),
            trip_days,
        )

        return {
            "destination_name": dest_name,
            "all_places": all_places,
            "trip_days": trip_days,
            "errors": [],
        }

    except Exception as e:
        logger.error("[load_context] Error: %s", e)
        return {
            "destination_name": state.get("destination_name", "Unknown Destination"),
            "all_places": [],
            "trip_days": state.get("trip_days") or 2,
            "errors": [f"load_context failed: {str(e)}"],
        }


# ─── NODE 2: plan_days ────────────────────────────────────────────────────────


def node_plan_days(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 2: Generate the day-wise plan structure.
    Calls Groq LLM with the destination context and places list.
    """
    try:
        client: Groq = config["configurable"]["groq_client"]
        dest = state["destination_name"]
        places = state.get("all_places", [])
        trip_days = state["trip_days"]
        budget_tier = state.get("budget_tier", "mid-range")
        analysis = state.get("analysis")

        dominant_vibe = "adventure"
        if analysis and analysis.dominant_vibe:
            dominant_vibe = analysis.dominant_vibe

        # Build destination context string
        dest_context_parts = []
        if analysis and analysis.content_summary:
            dest_context_parts.append(f"Video summary: {analysis.content_summary}")
        if analysis and analysis.transcript and analysis.transcript.text:
            dest_context_parts.append(
                f"Transcript snippet: {analysis.transcript.text[:300]}"
            )
        dest_context = (
            "\n".join(dest_context_parts)
            if dest_context_parts
            else f"Destination: {dest}"
        )

        # Build places list string
        places_str_lines = []
        for i, p in enumerate(places[:15], 1):
            rating_str = f" (Rating: {p['rating']})" if p.get("rating") else ""
            addr_str = f" — {p['address']}" if p.get("address") else ""
            places_str_lines.append(
                f"{i}. [{p['category'].upper()}] {p['name']}{addr_str}{rating_str}"
            )
        places_str = (
            "\n".join(places_str_lines)
            if places_str_lines
            else f"1. [PRIMARY] {dest}"
        )

        prompt = PLAN_DAYS_PROMPT.format(
            trip_days=trip_days,
            destination_context=dest_context,
            places_list=places_str,
            budget_tier=budget_tier,
            dominant_vibe=dominant_vibe,
        )

        result = _call_groq_json(
            client,
            system="You are an expert travel itinerary planner. Always respond with valid JSON only.",
            user=prompt,
            max_tokens=3000,
        )

        # Parse into Pydantic models
        days = []
        for d in result.get("days", []):
            slots = []
            for s in d.get("slots", []):
                slots.append(
                    TimeSlot(
                        slot=s.get("slot", "morning"),
                        time_range=s.get("time_range", "9:00 AM – 12:00 PM"),
                        place_name=s.get("place_name", dest),
                        place_address=s.get("place_address"),
                        activity=s.get("activity", "Explore the area"),
                        duration_hours=float(s.get("duration_hours", 2.0)),
                        tips=s.get("tips", []),
                        google_maps_url=s.get("google_maps_url"),
                    )
                )
            days.append(
                DayPlan(
                    day_number=d.get("day_number", len(days) + 1),
                    day_title=d.get("day_title", f"Day {len(days) + 1}"),
                    theme=d.get("theme", "Exploration"),
                    slots=slots,
                    day_notes=d.get("day_notes"),
                )
            )

        logger.info("[plan_days] Generated %d days for %s", len(days), dest)

        return {
            "days": days,
            "overview": result.get("overview", f"A memorable trip to {dest}."),
            "best_time_to_visit": result.get("best_time_to_visit"),
            "errors": [],
        }

    except Exception as e:
        logger.error("[plan_days] Error: %s", e)
        return {
            "days": [],
            "overview": f"A trip to {state.get('destination_name', 'the destination')}.",
            "best_time_to_visit": None,
            "planning_failed": True,
            "errors": [f"plan_days failed: {str(e)}"],
        }


# ─── NODE 3: enrich_activities ────────────────────────────────────────────────


def node_enrich_activities(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 3: Enrich activity descriptions and tips for each slot.
    Skips silently if plan_days failed or no days exist.
    """
    try:
        if state.get("planning_failed") or not state.get("days"):
            return {"errors": []}

        client: Groq = config["configurable"]["groq_client"]
        dest = state["destination_name"]
        days = state["days"]
        analysis = state.get("analysis")

        # Build video context string for enrichment
        video_context_parts = []
        if analysis and analysis.transcript and analysis.transcript.text:
            video_context_parts.append(
                f"Transcript: {analysis.transcript.text[:400]}"
            )
        frame_obs_texts = []
        if analysis and analysis.frame_observations:
            for obs in analysis.frame_observations[:2]:
                if obs.activities:
                    frame_obs_texts.append(
                        f"- Activities seen: {', '.join(obs.activities)}"
                    )
                if obs.geographic_clues:
                    frame_obs_texts.append(
                        f"- Geographic clues: {', '.join(obs.geographic_clues)}"
                    )
        if frame_obs_texts:
            video_context_parts.append(
                "Visual observations:\n" + "\n".join(frame_obs_texts)
            )
        video_context = (
            "\n\n".join(video_context_parts)
            if video_context_parts
            else "No additional video context."
        )

        # Serialize current days to JSON
        days_json = json.dumps(
            [d.model_dump() for d in days], default=str, indent=2
        )

        prompt = ENRICH_ACTIVITIES_PROMPT.format(
            destination_name=dest,
            itinerary_json=days_json,
            video_context=video_context,
        )

        result = _call_groq_json(
            client,
            system="You are an expert Indian travel guide. Always respond with valid JSON only.",
            user=prompt,
            max_tokens=3000,
        )

        # Parse enriched days
        enriched_days = []
        raw_days = result if isinstance(result, list) else result.get("days", [])
        for d in raw_days:
            slots = []
            for s in d.get("slots", []):
                slots.append(
                    TimeSlot(
                        slot=s.get("slot", "morning"),
                        time_range=s.get("time_range", "9:00 AM – 12:00 PM"),
                        place_name=s.get("place_name", dest),
                        place_address=s.get("place_address"),
                        activity=s.get("activity", "Explore the area"),
                        duration_hours=float(s.get("duration_hours", 2.0)),
                        tips=s.get("tips", []),
                        google_maps_url=s.get("google_maps_url"),
                    )
                )
            enriched_days.append(
                DayPlan(
                    day_number=d.get("day_number", len(enriched_days) + 1),
                    day_title=d.get("day_title", f"Day {len(enriched_days) + 1}"),
                    theme=d.get("theme", "Exploration"),
                    slots=slots,
                    day_notes=d.get("day_notes"),
                )
            )

        # If enrichment returned fewer days, keep originals
        if len(enriched_days) < len(days):
            logger.warning(
                "[enrich_activities] Got %d enriched vs %d original — keeping originals",
                len(enriched_days),
                len(days),
            )
            return {"errors": []}

        logger.info("[enrich_activities] Enriched %d days", len(enriched_days))
        return {"days": enriched_days, "errors": []}

    except Exception as e:
        logger.error("[enrich_activities] Error: %s — keeping original days", e)
        return {"errors": [f"enrich_activities failed (non-fatal): {str(e)}"]}


# ─── NODE 4: estimate_budget ──────────────────────────────────────────────────


def node_estimate_budget(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 4: Estimate per-day and total trip budget in INR.
    """
    try:
        client: Groq = config["configurable"]["groq_client"]
        dest = state["destination_name"]
        trip_days = state["trip_days"]
        budget_tier = state.get("budget_tier", "mid-range")

        prompt = ESTIMATE_BUDGET_PROMPT.format(
            destination_name=dest,
            trip_days=trip_days,
            budget_tier=budget_tier,
        )

        result = _call_groq_json(
            client,
            system="You are a travel budget expert. Always respond with valid JSON only.",
            user=prompt,
            max_tokens=1200,
        )

        per_day_items = []
        for d in result.get("per_day", []):
            per_day_items.append(
                BudgetBreakdown(
                    day_number=d.get("day_number", len(per_day_items) + 1),
                    accommodation_min=int(d.get("accommodation_min", 0)),
                    accommodation_max=int(d.get("accommodation_max", 0)),
                    food_min=int(d.get("food_min", 0)),
                    food_max=int(d.get("food_max", 0)),
                    transport_min=int(d.get("transport_min", 0)),
                    transport_max=int(d.get("transport_max", 0)),
                    entry_fees_min=int(d.get("entry_fees_min", 0)),
                    entry_fees_max=int(d.get("entry_fees_max", 0)),
                    day_total_min=int(d.get("day_total_min", 0)),
                    day_total_max=int(d.get("day_total_max", 0)),
                )
            )

        budget = TripBudget(
            per_day=per_day_items,
            total_min=int(
                result.get(
                    "total_min", sum(d.day_total_min for d in per_day_items)
                )
            ),
            total_max=int(
                result.get(
                    "total_max", sum(d.day_total_max for d in per_day_items)
                )
            ),
            currency=result.get("currency", "INR"),
            budget_tier=result.get("budget_tier", budget_tier),
            notes=result.get("notes"),
        )

        logger.info(
            "[estimate_budget] Budget: INR %d – %d", budget.total_min, budget.total_max
        )
        return {"budget": budget, "errors": []}

    except Exception as e:
        logger.error("[estimate_budget] Error: %s", e)
        return {"budget": None, "errors": [f"estimate_budget failed (non-fatal): {str(e)}"]}


# ─── NODE 5: add_travel_tips ──────────────────────────────────────────────────


def node_add_travel_tips(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 5: Generate practical travel tips for the trip.
    """
    try:
        client: Groq = config["configurable"]["groq_client"]
        dest = state["destination_name"]
        trip_days = state["trip_days"]
        dominant_vibe = "adventure"
        analysis = state.get("analysis")
        if analysis and analysis.dominant_vibe:
            dominant_vibe = analysis.dominant_vibe
        best_time = state.get("best_time_to_visit", "year-round")

        prompt = TRAVEL_TIPS_PROMPT.format(
            destination_name=dest,
            dominant_vibe=dominant_vibe,
            trip_days=trip_days,
            best_time_to_visit=best_time,
        )

        result = _call_groq_json(
            client,
            system="You are an expert Indian travel advisor. Always respond with valid JSON only.",
            user=prompt,
            max_tokens=1000,
        )

        tips = []
        tip_list = result if isinstance(result, list) else result.get("tips", [])
        for t in tip_list:
            tips.append(
                TravelTip(
                    category=t.get("category", "general"),
                    tip=t.get("tip", ""),
                    importance=t.get("importance", "general"),
                )
            )

        logger.info("[add_travel_tips] Generated %d tips", len(tips))
        return {"travel_tips": tips, "errors": []}

    except Exception as e:
        logger.error("[add_travel_tips] Error: %s", e)
        return {"travel_tips": [], "errors": [f"add_travel_tips failed (non-fatal): {str(e)}"]}


# ─── NODE 6: finalize_itinerary ───────────────────────────────────────────────


def node_finalize_itinerary(state: dict, config: RunnableConfig) -> dict:
    """
    LangGraph Node 6: Assembles all node outputs into a final ItineraryPlan.
    Validates that days are present. If not, marks planning_failed.
    """
    try:
        days = state.get("days", [])
        destination = state.get("destination_name", "Unknown Destination")
        url = state.get("url", "")
        platform = state.get("platform", "unknown")

        # If no days were generated, mark as failed
        if not days:
            logger.error("[finalize_itinerary] No days in state — planning failed")
            return {
                "itinerary": ItineraryPlan(
                    url=url,
                    platform=platform,
                    destination_name=destination,
                    trip_duration_days=state.get("trip_days", 1),
                    overview="Itinerary generation failed.",
                    days=[],
                    planning_skipped=True,
                    planning_skip_reason="No day plans were generated by the planning node.",
                    planned_at=datetime.now(timezone.utc),
                ),
                "errors": ["finalize: no days generated"],
            }

        itinerary = ItineraryPlan(
            url=url,
            platform=platform,
            destination_name=destination,
            trip_duration_days=len(days),
            best_time_to_visit=state.get("best_time_to_visit"),
            overview=state.get("overview", f"A wonderful trip to {destination}."),
            days=days,
            budget=state.get("budget"),
            travel_tips=state.get("travel_tips", []),
            planned_at=datetime.now(timezone.utc),
            planning_skipped=False,
        )

        logger.info(
            "[finalize_itinerary] Itinerary complete: %d days, %d tips",
            len(days),
            len(itinerary.travel_tips),
        )
        return {"itinerary": itinerary, "errors": []}

    except Exception as e:
        logger.error("[finalize_itinerary] Error: %s", e)
        return {
            "itinerary": ItineraryPlan(
                url=state.get("url", ""),
                platform=state.get("platform", "unknown"),
                destination_name=state.get("destination_name", "Unknown"),
                trip_duration_days=state.get("trip_days", 1),
                overview="Itinerary assembly failed.",
                days=[],
                planning_skipped=True,
                planning_skip_reason=str(e),
                planned_at=datetime.now(timezone.utc),
            ),
            "errors": [f"finalize_itinerary failed: {str(e)}"],
        }
