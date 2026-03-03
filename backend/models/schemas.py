"""
Pydantic v2 request and response models for the ReelTrip API.

Defines all data schemas used across API endpoints including
video metadata extraction requests and responses.
"""

from datetime import datetime

from pydantic import BaseModel


class ExtractRequest(BaseModel):
    """Request body for the /api/extract endpoint."""

    url: str  # Use str (not HttpUrl) for flexible validation with friendly errors


class VideoMetadata(BaseModel):
    """Structured metadata extracted from a video URL."""

    url: str  # Original URL submitted by the user
    platform: str  # "instagram" or "youtube"
    title: str | None = None  # Video title
    duration_seconds: int | None = None  # Raw duration in seconds
    duration_formatted: str | None = None  # Human-readable duration (e.g. "2m 34s")
    thumbnail: str | None = None  # Thumbnail image URL
    uploader: str | None = None  # Channel or creator name
    view_count: int | None = None  # Total view count
    like_count: int | None = None  # Total like count
    description: str | None = None  # Video description (truncated to 300 chars)
    extracted_at: datetime  # Timestamp of extraction


class ExtractResponse(BaseModel):
    """Response from the /api/extract endpoint."""

    success: bool  # Whether extraction succeeded
    data: VideoMetadata | None = None  # Metadata on success, None on failure
    error: str | None = None  # Error message on failure
    error_code: str | None = None  # Machine-readable error code (e.g. "INVALID_URL")


class HealthResponse(BaseModel):
    """Response from the /health endpoint."""

    status: str  # "ok"
    service: str  # Service name
    stage: int  # Current development stage
    environment: str  # App environment (development/production)


# ─── Stage 2 Models ───────────────────────────────────────────────────────────


class FrameObservation(BaseModel):
    """Visual analysis result for a single video frame."""

    frame_index: int
    timestamp_seconds: float
    location_type: str | None = None
    landmarks: list[str] = []
    visible_text: list[str] = []
    activities: list[str] = []
    geographic_clues: list[str] = []
    raw_observation: str | None = None


class TranscriptionResult(BaseModel):
    """Result from Whisper audio transcription."""

    text: str
    language: str | None = None
    duration_seconds: float | None = None
    provider: str | None = None


class ContentAnalysis(BaseModel):
    """Combined intelligence from all Stage 2 signals."""

    url: str
    platform: str

    # Audio signals
    transcript: TranscriptionResult | None = None
    transcription_skipped: bool = False
    transcription_skip_reason: str | None = None

    # Visual signals
    frame_observations: list[FrameObservation] = []
    vision_skipped: bool = False
    vision_skip_reason: str | None = None

    # Metadata signals
    caption_text: str | None = None
    hashtags: list[str] = []

    # Fused intelligence
    candidate_locations: list[str] = []
    dominant_vibe: str | None = None
    content_summary: str | None = None
    fusion_skipped: bool = False
    fusion_skip_reason: str | None = None

    analyzed_at: datetime


class AnalyzeRequest(BaseModel):
    """Request body for the /api/analyze endpoint."""

    url: str


class AnalyzeResponse(BaseModel):
    """Response from the /api/analyze endpoint."""

    success: bool
    metadata: VideoMetadata | None = None
    analysis: ContentAnalysis | None = None
    error: str | None = None
    error_code: str | None = None
    partial: bool = False
    partial_reason: str | None = None


# ─── Stage 3 Models ───────────────────────────────────────────────────────────


class RankedLocation(BaseModel):
    """A candidate location name with AI-assigned confidence and classification."""

    name: str
    confidence: float  # 0.0 to 1.0
    location_type: str  # "landmark", "city", "region", "country", "unknown"
    source: str  # "transcript", "vision", "caption", "hashtag", "fusion"


class PlacePhoto(BaseModel):
    """A resolved photo for a Google Place."""

    photo_reference: str | None = None
    photo_url: str | None = None  # resolved displayable URL
    width: int | None = None
    height: int | None = None


class NearbyPlace(BaseModel):
    """A nearby place returned from Google Places Nearby Search."""

    place_id: str | None = None
    name: str
    vicinity: str | None = None  # short address
    rating: float | None = None
    types: list[str] = []
    category: str  # "attraction", "restaurant", "stay"


class ValidatedPlace(BaseModel):
    """A location that has been validated and geocoded via Google Places API."""

    # Input
    raw_name: str  # original candidate name from Stage 2
    confidence: float  # from RankedLocation
    location_type: str  # from RankedLocation

    # Validation result
    validated: bool = False
    validation_skipped: bool = False
    validation_skip_reason: str | None = None

    # Google Places data (populated if validated=True)
    place_id: str | None = None
    name: str | None = None  # canonical name from Google
    formatted_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = None
    google_maps_url: str | None = None
    types: list[str] = []
    photo: PlacePhoto | None = None

    # Place details (only for primary destination)
    website: str | None = None
    opening_hours: list[str] = []  # weekday text lines
    editorial_summary: str | None = None


class LocationResult(BaseModel):
    """Complete Stage 3 location intelligence result."""

    url: str
    platform: str

    # Ranked candidates from Stage 3a
    ranked_locations: list[RankedLocation] = []
    ranking_skipped: bool = False
    ranking_skip_reason: str | None = None

    # Validated places from Stage 3b
    validated_places: list[ValidatedPlace] = []
    geocoding_skipped: bool = False
    geocoding_skip_reason: str | None = None

    # Primary destination (best validated place)
    primary_place: ValidatedPlace | None = None

    # Nearby enrichment for primary place
    nearby_attractions: list[NearbyPlace] = []
    nearby_restaurants: list[NearbyPlace] = []
    nearby_stays: list[NearbyPlace] = []
    nearby_skipped: bool = False

    located_at: datetime


class LocateRequest(BaseModel):
    """Request body for POST /api/locate."""

    url: str


class LocateResponse(BaseModel):
    """Response from POST /api/locate."""

    success: bool
    metadata: VideoMetadata | None = None
    analysis: ContentAnalysis | None = None
    location: LocationResult | None = None
    error: str | None = None
    error_code: str | None = None
    partial: bool = False
    partial_reason: str | None = None


# ─── Stage 4 Models ───────────────────────────────────────────────────────────


class TimeSlot(BaseModel):
    """A single activity slot within a day (morning / afternoon / evening)."""

    slot: str  # "morning", "afternoon", "evening"
    time_range: str  # e.g. "9:00 AM – 12:00 PM"
    place_name: str  # name of the place to visit
    place_address: str | None = None
    activity: str  # what to do here
    duration_hours: float  # estimated hours to spend
    tips: list[str] = []  # specific tips for this slot
    google_maps_url: str | None = None


class DayPlan(BaseModel):
    """A single day in the itinerary."""

    day_number: int  # 1, 2, 3...
    day_title: str  # e.g. "Day 1: Waterfalls & Forest Trails"
    theme: str  # e.g. "Nature & Adventure"
    slots: list[TimeSlot]  # morning, afternoon, evening
    day_notes: str | None = None


class BudgetBreakdown(BaseModel):
    """Per-day budget estimate."""

    day_number: int
    accommodation_min: int  # INR
    accommodation_max: int
    food_min: int
    food_max: int
    transport_min: int
    transport_max: int
    entry_fees_min: int
    entry_fees_max: int
    day_total_min: int  # sum of all mins
    day_total_max: int  # sum of all maxes
    currency: str = "INR"


class TripBudget(BaseModel):
    """Full trip budget summary."""

    per_day: list[BudgetBreakdown]
    total_min: int
    total_max: int
    currency: str = "INR"
    budget_tier: str  # "budget", "mid-range", "luxury"
    notes: str | None = None


class TravelTip(BaseModel):
    """A single travel tip for the trip."""

    category: str  # "weather", "transport", "safety", "culture", "photography", "packing", "timing", "food"
    tip: str
    importance: str = "general"  # "critical", "important", "general"


class ItineraryPlan(BaseModel):
    """The complete itinerary output from the LangGraph agent."""

    url: str
    platform: str
    destination_name: str
    trip_duration_days: int
    best_time_to_visit: str | None = None
    overview: str  # 2-3 sentence trip overview
    days: list[DayPlan] = []
    budget: TripBudget | None = None
    travel_tips: list[TravelTip] = []
    planning_model: str = "llama-3.3-70b-versatile"
    planned_at: datetime

    # Pipeline metadata
    planning_skipped: bool = False
    planning_skip_reason: str | None = None


class PlanRequest(BaseModel):
    """Request body for POST /api/plan."""

    url: str
    trip_days: int | None = None  # optional override; uses agent default if None
    budget_tier: str | None = None  # optional: "budget", "mid-range", "luxury"


class PlanResponse(BaseModel):
    """Response from POST /api/plan."""

    success: bool
    metadata: VideoMetadata | None = None
    analysis: ContentAnalysis | None = None
    location: LocationResult | None = None
    itinerary: ItineraryPlan | None = None
    error: str | None = None
    error_code: str | None = None
    partial: bool = False
    partial_reason: str | None = None
