"""
ReelTrip API — FastAPI entry point.

Serves the frontend web app and provides API endpoints for
extracting video metadata from Instagram Reels and YouTube Shorts,
running the Stage 2 AI analysis pipeline, Stage 3 location
validation and geocoding, and Stage 4 itinerary planning.
"""

import logging
import os
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from core.config import settings
from models.schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    ContentAnalysis,
    EnhancedItinerary,
    ExtractRequest,
    ExtractResponse,
    HealthResponse,
    ItineraryPlan,
    LocateRequest,
    LocateResponse,
    LocationResult,
    PlanRequest,
    PlanResponse,
    VideoMetadata,
)
from services.audio_transcriber import TranscriptionError, transcribe_video
from services.cache import (
    get_cached_analysis,
    get_cached_itinerary,
    get_cached_location,
    store_analysis,
    store_itinerary,
    store_location,
)
from services.content_fuser import fuse_content
from services.frame_extractor import (
    FrameExtractionError,
    extract_video_frames,
)
from services.location_cleaner import clean_and_rank_locations
from services.places_client import (
    enrich_primary_place,
    fetch_nearby_places,
    validate_locations,
)
from services.video_extractor import VideoExtractionError, extract_video_metadata
from services.vision_analyzer import analyze_frames
from agent.graph import run_planning_agent, run_planning_agent_streaming

# Configure logging
logging.basicConfig(
    level=settings.LOG_LEVEL,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Resolve frontend directory path (relative to this file)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown logging."""
    import time

    logger.info("ReelTrip API starting up — Stage 4 — env: %s", settings.APP_ENV)
    logger.info("Supabase cache: %s", "configured" if settings.supabase_configured else "not configured (caching disabled)")
    logger.info("Cookie file: %s", settings.cookies_file_path or "not configured")
    logger.info("Groq API: %s", "configured" if settings.groq_available else "not configured")
    logger.info("OpenAI API: %s", "configured" if settings.openai_available else "not configured")
    logger.info("Google Places API: %s", "configured" if settings.google_places_available else "not configured")
    logger.info("Planning agent: %s", "enabled" if settings.ENABLE_PLANNING else "disabled")

    # Validate Instagram cookies on startup
    if settings.cookies_file_path:
        try:
            with open(settings.cookies_file_path) as f:
                lines = f.readlines()
            session_found = False
            for line in lines:
                if "sessionid" in line and not line.startswith("#"):
                    session_found = True
                    parts = line.strip().split("\t")
                    if len(parts) >= 5:
                        expiry = int(parts[4])
                        if expiry > 0 and expiry < int(time.time()):
                            logger.warning("Instagram sessionid cookie has EXPIRED — please refresh cookies")
                        else:
                            logger.info("Instagram cookies look valid (sessionid present, not expired)")
                    break
            if not session_found:
                logger.warning("Cookie file found but no sessionid — Instagram extraction will fail")
        except Exception:
            logger.warning("Could not validate cookie file")

    # Ensure temp directory exists
    os.makedirs(str(settings.temp_dir_path), exist_ok=True)

    yield
    logger.info("ReelTrip API shutting down.")


app = FastAPI(
    title="ReelTrip API",
    description="AI-powered travel planning from Instagram Reels and YouTube Shorts",
    version="0.4.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── Shared Pipeline Helper ─────────────────────────────────────────────────


async def _run_analysis_pipeline(
    url: str, metadata: VideoMetadata,
) -> tuple[ContentAnalysis, bool, str | None]:
    """
    Run the Stage 2 analysis pipeline: transcription + vision + fusion.
    Returns (analysis, partial, partial_reason).
    Temp files are created and cleaned up internally.
    """
    temp_path = str(settings.temp_dir_path / str(uuid4()))
    os.makedirs(temp_path, exist_ok=True)

    transcript = None
    frame_observations = []
    transcription_skipped = False
    transcription_skip_reason = None
    vision_skipped = False
    vision_skip_reason = None
    partial = False
    skip_reasons = []

    try:
        # Transcription
        if settings.ENABLE_TRANSCRIPTION and settings.any_llm_available:
            try:
                transcript = await transcribe_video(url, temp_path)
                logger.info("Transcription complete (provider: %s)", transcript.provider)
            except TranscriptionError as e:
                logger.warning("Transcription failed: %s", e.message)
                transcription_skipped = True
                transcription_skip_reason = e.message
                partial = True
                skip_reasons.append(f"Transcription: {e.message}")
            except Exception as e:
                logger.error("Unexpected transcription error: %s", str(e))
                transcription_skipped = True
                transcription_skip_reason = str(e)
                partial = True
                skip_reasons.append(f"Transcription: {str(e)[:100]}")
        else:
            transcription_skipped = True
            if not settings.any_llm_available:
                transcription_skip_reason = "No API keys configured"
            else:
                transcription_skip_reason = "Transcription disabled"
            partial = True
            skip_reasons.append(f"Transcription: {transcription_skip_reason}")

        # Frame extraction + vision analysis
        if settings.ENABLE_VISION and settings.groq_available:
            try:
                frame_paths, timestamps = await extract_video_frames(
                    url, temp_path, metadata.duration_seconds
                )
                frame_observations = await analyze_frames(frame_paths, timestamps)
                logger.info("Vision analysis complete (%d frames)", len(frame_observations))
            except FrameExtractionError as e:
                logger.warning("Frame extraction failed: %s", e.message)
                vision_skipped = True
                vision_skip_reason = e.message
                partial = True
                skip_reasons.append(f"Vision: {e.message}")
            except Exception as e:
                logger.error("Unexpected vision error: %s", str(e))
                vision_skipped = True
                vision_skip_reason = str(e)
                partial = True
                skip_reasons.append(f"Vision: {str(e)[:100]}")
        else:
            vision_skipped = True
            if not settings.groq_available:
                vision_skip_reason = "Groq API key not configured"
            else:
                vision_skip_reason = "Vision disabled"
            partial = True
            skip_reasons.append(f"Vision: {vision_skip_reason}")

        # Content fusion (never raises)
        analysis = await fuse_content(
            url=url,
            platform=metadata.platform,
            transcript=transcript,
            frame_observations=frame_observations,
            description=metadata.description,
            analyzed_at=datetime.now(timezone.utc),
        )

        # Override skip flags from pipeline tracking
        analysis.transcription_skipped = transcription_skipped
        analysis.transcription_skip_reason = transcription_skip_reason
        analysis.vision_skipped = vision_skipped
        analysis.vision_skip_reason = vision_skip_reason

    finally:
        # ALWAYS clean up temp directory
        shutil.rmtree(temp_path, ignore_errors=True)

    # Cache the analysis result
    try:
        await store_analysis(url, analysis)
    except Exception as e:
        logger.warning("Failed to cache analysis: %s", str(e))

    # Build partial reason string
    partial_reason = None
    if partial and skip_reasons:
        partial_reason = "Some steps were skipped: " + "; ".join(skip_reasons)

    return analysis, partial, partial_reason


# ─── Routes ──────────────────────────────────────────────────────────────────


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Return service health status."""
    return HealthResponse(
        status="ok",
        service="ReelTrip API",
        stage=4,
        environment=settings.APP_ENV,
    )


@app.post("/api/extract", response_model=ExtractResponse)
async def extract_video(request: ExtractRequest):
    """
    Extract metadata from an Instagram Reel or YouTube Shorts URL.

    Accepts a JSON body with a 'url' field, validates it, runs yt-dlp
    to fetch metadata, and returns structured video information.
    """
    logger.info("Extract request received — URL: %s", request.url[:100])

    if not request.url or not request.url.strip():
        return ExtractResponse(
            success=False,
            error="URL cannot be empty.",
            error_code="EMPTY_URL",
        )

    try:
        metadata = await extract_video_metadata(request.url.strip())
        return ExtractResponse(success=True, data=metadata)

    except VideoExtractionError as e:
        logger.warning("Extraction error: %s (code: %s)", e.message, e.error_code)
        return ExtractResponse(
            success=False,
            error=e.message,
            error_code=e.error_code,
        )

    except Exception as e:
        logger.error("Unexpected error during extraction: %s", str(e))
        return ExtractResponse(
            success=False,
            error="An unexpected error occurred. Please try again.",
            error_code="INTERNAL_ERROR",
        )


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze_video(request: AnalyzeRequest):
    """
    Stage 2 endpoint: full pipeline — metadata extraction + transcription
    + vision analysis + content fusion.
    """
    logger.info("Analyze request received — URL: %s", request.url[:100])

    if not request.url or not request.url.strip():
        return AnalyzeResponse(
            success=False,
            error="URL cannot be empty.",
            error_code="EMPTY_URL",
        )

    url = request.url.strip()

    # Step 1: Check analysis cache
    try:
        cached = await get_cached_analysis(url)
        if cached is not None:
            logger.info("Analysis cache HIT — returning cached result")
            try:
                metadata = await extract_video_metadata(url)
            except Exception:
                metadata = None
            return AnalyzeResponse(
                success=True,
                metadata=metadata,
                analysis=cached,
            )
    except Exception as e:
        logger.warning("Analysis cache check failed: %s", str(e))

    # Step 2: Run Stage 1 metadata extraction
    try:
        metadata = await extract_video_metadata(url)
    except VideoExtractionError as e:
        logger.warning("Stage 1 extraction failed: %s", e.message)
        return AnalyzeResponse(
            success=False,
            error=e.message,
            error_code=e.error_code,
        )
    except Exception as e:
        logger.error("Unexpected Stage 1 error: %s", str(e))
        return AnalyzeResponse(
            success=False,
            error="An unexpected error occurred during video extraction.",
            error_code="INTERNAL_ERROR",
        )

    # Step 3: Run Stage 2 pipeline via shared helper
    analysis, partial, partial_reason = await _run_analysis_pipeline(url, metadata)

    return AnalyzeResponse(
        success=True,
        metadata=metadata,
        analysis=analysis,
        partial=partial,
        partial_reason=partial_reason,
    )


async def _run_location_pipeline(
    url: str, metadata: VideoMetadata, analysis: ContentAnalysis,
) -> tuple[LocationResult, bool, list[str]]:
    """
    Run the Stage 3 location pipeline: ranking + validation + nearby.
    Returns (location, partial, skip_reasons).
    """
    partial = False
    skip_reasons = []

    # Extract candidate locations
    candidate_locations = analysis.candidate_locations if analysis else []

    if not candidate_locations:
        location = LocationResult(
            url=url,
            platform=metadata.platform,
            ranking_skipped=True,
            ranking_skip_reason="No candidate locations detected in video",
            geocoding_skipped=True,
            geocoding_skip_reason="No candidate locations to validate",
            nearby_skipped=True,
            located_at=datetime.now(timezone.utc),
        )
        return location, True, ["No candidate locations detected in video"]

    # LLM location ranking
    ranked_locations = []
    ranking_skipped = False
    ranking_skip_reason = None

    try:
        ranked_locations = await clean_and_rank_locations(candidate_locations)
        logger.info("Location ranking complete: %d locations ranked", len(ranked_locations))
    except Exception as e:
        logger.error("Location ranking failed: %s", str(e))
        ranking_skipped = True
        ranking_skip_reason = f"Ranking error: {str(e)[:200]}"
        partial = True
        skip_reasons.append(f"Ranking: {str(e)[:100]}")

    # Google Places validation + geocoding
    validated_places = []
    primary_place = None
    geocoding_skipped = False
    geocoding_skip_reason = None
    nearby_attractions = []
    nearby_restaurants = []
    nearby_stays = []
    nearby_skipped = True

    if settings.ENABLE_GEOCODING and settings.google_places_available and ranked_locations:
        try:
            validated_places = await validate_locations(
                ranked_locations, settings.MAX_LOCATIONS_TO_VALIDATE
            )
            primary_place = next(
                (p for p in validated_places if p.validated and p.latitude),
                None,
            )
            logger.info(
                "Geocoding complete: %d validated, primary=%s",
                sum(1 for p in validated_places if p.validated),
                primary_place.name if primary_place else "none",
            )
        except Exception as e:
            logger.error("Geocoding failed: %s", str(e))
            geocoding_skipped = True
            geocoding_skip_reason = f"Geocoding error: {str(e)[:200]}"
            partial = True
            skip_reasons.append(f"Geocoding: {str(e)[:100]}")
    elif not ranked_locations:
        geocoding_skipped = True
        geocoding_skip_reason = "No ranked locations to validate"
    elif not settings.google_places_available:
        geocoding_skipped = True
        geocoding_skip_reason = "Google Places API key not configured"
        partial = True
        skip_reasons.append("Geocoding: API key not configured")
    else:
        geocoding_skipped = True
        geocoding_skip_reason = "Geocoding disabled"
        partial = True

    # Enrich primary place with details
    if primary_place:
        try:
            primary_place = await enrich_primary_place(primary_place)
        except Exception as e:
            logger.warning("Primary place enrichment failed: %s", str(e))

    # Nearby search for primary place
    if primary_place and primary_place.validated:
        try:
            nearby_attractions, nearby_restaurants, nearby_stays = await fetch_nearby_places(
                primary_place
            )
            nearby_skipped = False
            logger.info(
                "Nearby search complete: %d attractions, %d restaurants, %d stays",
                len(nearby_attractions), len(nearby_restaurants), len(nearby_stays),
            )
        except Exception as e:
            logger.warning("Nearby search failed: %s", str(e))

    # Build LocationResult
    location = LocationResult(
        url=url,
        platform=metadata.platform,
        ranked_locations=ranked_locations,
        ranking_skipped=ranking_skipped,
        ranking_skip_reason=ranking_skip_reason,
        validated_places=validated_places,
        geocoding_skipped=geocoding_skipped,
        geocoding_skip_reason=geocoding_skip_reason,
        primary_place=primary_place,
        nearby_attractions=nearby_attractions,
        nearby_restaurants=nearby_restaurants,
        nearby_stays=nearby_stays,
        nearby_skipped=nearby_skipped,
        located_at=datetime.now(timezone.utc),
    )

    # Cache location result
    try:
        await store_location(url, location)
    except Exception as e:
        logger.warning("Failed to cache locations: %s", str(e))

    return location, partial, skip_reasons


@app.post("/api/locate", response_model=LocateResponse)
async def locate_places(request: LocateRequest):
    """
    Stage 3 endpoint: full pipeline through location validation and geocoding.
    Calls Stage 1 + Stage 2 internally (or uses cache), then runs Stage 3.
    Always returns partial results on failure — never a 500 error.
    """
    logger.info("Locate request received — URL: %s", request.url[:100])

    if not request.url or not request.url.strip():
        return LocateResponse(
            success=False,
            error="URL cannot be empty.",
            error_code="EMPTY_URL",
        )

    url = request.url.strip()
    metadata = None
    analysis = None
    partial = False
    skip_reasons = []

    # Step 1: Check location cache
    try:
        cached_location = await get_cached_location(url)
        if cached_location is not None:
            logger.info("Location cache HIT — returning cached result")
            try:
                metadata = await extract_video_metadata(url)
            except Exception:
                pass
            try:
                analysis = await get_cached_analysis(url)
            except Exception:
                pass
            return LocateResponse(
                success=True,
                metadata=metadata,
                analysis=analysis,
                location=cached_location,
            )
    except Exception as e:
        logger.warning("Location cache check failed: %s", str(e))

    # Step 2: Run Stage 1 metadata extraction
    try:
        metadata = await extract_video_metadata(url)
    except VideoExtractionError as e:
        logger.warning("Stage 1 extraction failed: %s", e.message)
        return LocateResponse(
            success=False,
            error=e.message,
            error_code=e.error_code,
        )
    except Exception as e:
        logger.error("Unexpected Stage 1 error: %s", str(e))
        return LocateResponse(
            success=False,
            error="An unexpected error occurred during video extraction.",
            error_code="INTERNAL_ERROR",
        )

    # Step 3: Get Stage 2 analysis (from cache or run pipeline)
    try:
        analysis = await get_cached_analysis(url)
    except Exception:
        analysis = None

    if analysis is None:
        analysis, s2_partial, s2_reason = await _run_analysis_pipeline(url, metadata)
        if s2_partial:
            partial = True
            if s2_reason:
                skip_reasons.append(s2_reason)

    # Step 4: Run Stage 3 location pipeline via shared helper
    location, s3_partial, s3_reasons = await _run_location_pipeline(url, metadata, analysis)
    if s3_partial:
        partial = True
        skip_reasons.extend(s3_reasons)

    # Build partial reason
    partial_reason = None
    if partial and skip_reasons:
        partial_reason = "; ".join(skip_reasons)

    return LocateResponse(
        success=True,
        metadata=metadata,
        analysis=analysis,
        location=location,
        partial=partial,
        partial_reason=partial_reason,
    )


@app.post("/api/plan", response_model=PlanResponse)
async def plan_trip(request: PlanRequest):
    """
    Stage 4 endpoint: full pipeline through itinerary planning.
    Calls Stages 1-3 internally (or uses cache), then runs the LangGraph
    planning agent. Always returns partial results on failure — never a 500.
    """
    logger.info("Plan request received — URL: %s", request.url[:100])

    if not request.url or not request.url.strip():
        return PlanResponse(
            success=False,
            error="URL cannot be empty.",
            error_code="EMPTY_URL",
        )

    url = request.url.strip()
    trip_days = min(max(request.trip_days or settings.DEFAULT_TRIP_DAYS, 1), 7)
    budget_tier = request.budget_tier or "mid-range"
    activity_type = request.activity_type or "general"
    video_city = request.video_city or ""
    origin_city = request.origin_city or ""
    selected_cities = request.selected_cities or []
    transport_mode = request.transport_mode or "train"
    trip_type = request.trip_type or "Solo"
    family_members = max(request.family_members or 1, 1)
    adults_count = max(request.adults_count or 1, 1)
    children_count = max(request.children_count or 0, 0)
    senior_citizens_count = max(request.senior_citizens_count or 0, 0)
    estimated_budget_inr = request.estimated_budget_inr or 0
    dietary_preference = request.dietary_preference or "No Preference"
    special_notes = request.special_notes or ""

    # If counts exceed provided total, normalize total up to avoid inconsistency.
    normalized_total = adults_count + children_count + senior_citizens_count
    if normalized_total > family_members:
        family_members = normalized_total
    metadata = None
    analysis = None
    location = None
    enhanced_itinerary = None
    partial = False
    skip_reasons = []

    # Step 1: Check itinerary cache
    try:
        cached_itinerary = await get_cached_itinerary(url)
        if cached_itinerary is not None:
            logger.info("Itinerary cache HIT")
            # Fetch supporting data for response
            try:
                metadata = await extract_video_metadata(url)
            except Exception:
                pass
            try:
                analysis = await get_cached_analysis(url)
            except Exception:
                pass
            try:
                location = await get_cached_location(url)
            except Exception:
                pass
            return PlanResponse(
                success=True,
                metadata=metadata,
                analysis=analysis,
                location=location,
                itinerary=cached_itinerary,
            )
    except Exception as e:
        logger.warning("Itinerary cache check failed: %s", str(e))

    # Step 2: Run Stage 1 metadata extraction
    try:
        metadata = await extract_video_metadata(url)
    except VideoExtractionError as e:
        logger.warning("Stage 1 extraction failed: %s", e.message)
        return PlanResponse(
            success=False,
            error=e.message,
            error_code=e.error_code,
        )
    except Exception as e:
        logger.error("Unexpected Stage 1 error: %s", str(e))
        return PlanResponse(
            success=False,
            error="Failed to extract video information. The URL may be invalid, private, or unavailable.",
            error_code="EXTRACTION_FAILED",
        )

    # Step 3: Get Stage 2 analysis (from cache or run pipeline)
    try:
        analysis = await get_cached_analysis(url)
    except Exception:
        analysis = None

    if analysis is None:
        analysis, s2_partial, s2_reason = await _run_analysis_pipeline(url, metadata)
        if s2_partial:
            partial = True
            if s2_reason:
                skip_reasons.append(s2_reason)

    # Step 4: Get Stage 3 location (from cache or run pipeline)
    try:
        location = await get_cached_location(url)
    except Exception:
        location = None

    if location is None:
        location, s3_partial, s3_reasons = await _run_location_pipeline(url, metadata, analysis)
        if s3_partial:
            partial = True
            skip_reasons.extend(s3_reasons)

    # Step 5: Check planning enabled
    if not settings.ENABLE_PLANNING:
        return PlanResponse(
            success=True,
            metadata=metadata,
            analysis=analysis,
            location=location,
            partial=True,
            partial_reason="Itinerary planning is disabled",
        )

    # Step 6: Run LangGraph planning agent
    itinerary = None
    try:
        itinerary, enhanced_itinerary = await run_planning_agent(
            url=url,
            platform=metadata.platform,
            metadata=metadata,
            analysis=analysis,
            location=location,
            trip_days=trip_days,
            budget_tier=budget_tier,
            activity_type=activity_type,
            video_city=video_city,
            origin_city=origin_city,
            selected_cities=selected_cities,
            transport_mode=transport_mode,
            trip_type=trip_type,
            family_members=family_members,
            adults_count=adults_count,
            children_count=children_count,
            senior_citizens_count=senior_citizens_count,
            estimated_budget_inr=estimated_budget_inr,
            dietary_preference=dietary_preference,
            special_notes=special_notes,
        )
        if itinerary and itinerary.planning_skipped:
            partial = True
            skip_reasons.append(f"Planning: {itinerary.planning_skip_reason or 'skipped'}")
    except Exception as e:
        logger.error("Planning agent error: %s", str(e))
        partial = True
        skip_reasons.append(f"Planning: {str(e)[:100]}")

    # Step 7: Cache itinerary
    if itinerary and not itinerary.planning_skipped:
        try:
            await store_itinerary(url, itinerary)
        except Exception as e:
            logger.warning("Failed to cache itinerary: %s", str(e))

    # Build partial reason
    partial_reason = None
    if partial and skip_reasons:
        partial_reason = "; ".join(skip_reasons)

    return PlanResponse(
        success=True,
        metadata=metadata,
        analysis=analysis,
        location=location,
        itinerary=itinerary,
        enhanced_itinerary=enhanced_itinerary,
        partial=partial,
        partial_reason=partial_reason,
    )


@app.post("/api/plan/stream")
async def plan_trip_stream(request: PlanRequest):
    """
    SSE streaming endpoint: runs the full pipeline and streams status events
    during the pricing agent's ReAct tool-calling loop.

    Sends Server-Sent Events:
        data: {"type": "status", "message": "..."}
        data: {"type": "itinerary", "data": {...}}
        data: {"type": "result", "data": {...} | null}
    """
    import json as _json

    url = request.url.strip() if request.url else ""
    if not url:
        async def _empty_error():
            yield f"data: {_json.dumps({'type': 'error', 'message': 'URL cannot be empty.'})}\n\n"
        return StreamingResponse(_empty_error(), media_type="text/event-stream")

    trip_days = min(max(request.trip_days or settings.DEFAULT_TRIP_DAYS, 1), 7)
    budget_tier = request.budget_tier or "mid-range"
    activity_type = request.activity_type or "general"
    video_city = request.video_city or ""
    origin_city = request.origin_city or ""
    selected_cities = request.selected_cities or []
    transport_mode = request.transport_mode or "train"
    trip_type = request.trip_type or "Solo"
    family_members = max(request.family_members or 1, 1)
    adults_count = max(request.adults_count or 1, 1)
    children_count = max(request.children_count or 0, 0)
    senior_citizens_count = max(request.senior_citizens_count or 0, 0)
    estimated_budget_inr = request.estimated_budget_inr or 0
    dietary_preference = request.dietary_preference or "No Preference"
    special_notes = request.special_notes or ""

    normalized_total = adults_count + children_count + senior_citizens_count
    if normalized_total > family_members:
        family_members = normalized_total

    async def _event_generator():
        # Phase 1: Run Stages 1-3
        metadata = None
        analysis = None
        location = None

        yield f"data: {_json.dumps({'type': 'status', 'message': 'Extracting video metadata...'})}\n\n"

        try:
            metadata = await extract_video_metadata(url)
        except Exception as e:
            yield f"data: {_json.dumps({'type': 'error', 'message': f'Video extraction failed: {str(e)[:100]}'})}\n\n"
            return

        yield f"data: {_json.dumps({'type': 'status', 'message': 'Running AI analysis...'})}\n\n"

        try:
            cached_analysis = await get_cached_analysis(url)
            if cached_analysis:
                analysis = cached_analysis
            else:
                analysis, _, _ = await _run_analysis_pipeline(url, metadata)
        except Exception as e:
            logger.warning("[stream] Analysis failed: %s", e)

        yield f"data: {_json.dumps({'type': 'status', 'message': 'Validating locations...'})}\n\n"

        try:
            cached_location = await get_cached_location(url)
            if cached_location:
                location = cached_location
            else:
                location, _, _ = await _run_location_pipeline(url, metadata, analysis)
        except Exception as e:
            logger.warning("[stream] Location pipeline failed: %s", e)

        # Phase 2: Stream the planning + pricing agent
        async for event in run_planning_agent_streaming(
            url=url,
            platform=metadata.platform if metadata else "unknown",
            metadata=metadata,
            analysis=analysis,
            location=location,
            trip_days=trip_days,
            budget_tier=budget_tier,
            activity_type=activity_type,
            video_city=video_city,
            origin_city=origin_city,
            selected_cities=selected_cities,
            transport_mode=transport_mode,
            trip_type=trip_type,
            family_members=family_members,
            adults_count=adults_count,
            children_count=children_count,
            senior_citizens_count=senior_citizens_count,
            estimated_budget_inr=estimated_budget_inr,
            dietary_preference=dietary_preference,
            special_notes=special_notes,
        ):
            yield f"data: {_json.dumps(event, default=str)}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# Mount static files for frontend assets (AFTER all API routes)
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_frontend():
    """Serve the frontend index.html page."""
    return FileResponse(str(FRONTEND_DIR / "index.html"))
