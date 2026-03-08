"""
ReelTrip LangGraph Agent State Definition.

The AgentState TypedDict is passed between all nodes in the graph.
Every node reads from state and returns a dict of fields to update.
LangGraph merges returned dicts into the state automatically.

IMPORTANT: State fields that accumulate (like errors) use Annotated[list, operator.add]
so multiple nodes can append without overwriting each other.
"""

import operator
from typing import Annotated, TypedDict

from models.schemas import (
    ContentAnalysis,
    DayPlan,
    EnhancedItinerary,
    ItineraryPlan,
    LocationResult,
    TravelTip,
    TripBudget,
    VideoMetadata,
)


class AgentState(TypedDict, total=False):
    """
    Full state object passed through every node in the ReelTrip planning agent.
    All fields are optional at start and populated as the graph progresses.
    """

    # ── Input context (set before graph starts) ──────────────────────────────
    url: str
    platform: str
    trip_days: int  # how many days to plan
    budget_tier: str  # "budget", "mid-range", "luxury"
    activity_type: str  # user-selected activity profile/theme
    video_city: str  # default city detected from video
    origin_city: str  # user origin city
    selected_cities: list[str]  # cities selected for inter-city travel plan

    # ── User preferences (for enhanced itinerary) ────────────────────────────
    transport_mode: str  # "flight", "train", "bus", "cab", "self-drive"
    trip_type: str  # "Solo", "Couple", "Family", "Friends Group"
    family_members: int  # total travelers in group/family
    adults_count: int  # adults in the group
    children_count: int  # children in the group
    senior_citizens_count: int  # senior citizens in the group
    estimated_budget_inr: int  # user's total budget in INR
    dietary_preference: str  # "Vegetarian", "Non-Vegetarian", "Vegan", etc.
    special_notes: str  # any special notes from the user

    # ── Loaded context (populated by load_context node) ──────────────────────
    metadata: VideoMetadata | None
    analysis: ContentAnalysis | None
    location: LocationResult | None
    destination_name: str  # primary destination name
    all_places: list[dict]  # flat list of all places

    # ── Planning outputs (populated by plan_days node) ────────────────────────
    days: list[DayPlan]  # list of DayPlan objects
    overview: str  # trip overview paragraph
    best_time_to_visit: str | None

    # ── Budget outputs (populated by estimate_budget node) ────────────────────
    budget: TripBudget | None

    # ── Travel tips (populated by add_travel_tips node) ───────────────────────
    travel_tips: list[TravelTip]

    # ── Final output (populated by finalize_itinerary node) ──────────────────
    itinerary: ItineraryPlan | None

    # ── Enhanced itinerary with live pricing (populated by pricing node) ─────
    enhanced_itinerary: EnhancedItinerary | None

    # ── Error tracking (uses operator.add so multiple nodes can append) ───────
    errors: Annotated[list[str], operator.add]

    # ── Control flags ─────────────────────────────────────────────────────────
    planning_failed: bool  # if True, finalize node returns planning_skipped
    retry_count: int  # tracks retries in finalize node
