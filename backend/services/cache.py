"""
Supabase-based URL metadata cache.

Provides an async cache layer using Supabase REST API (via httpx) to avoid
redundant yt-dlp calls for previously extracted URLs. When Supabase is not
configured, all operations silently return None / no-op — the app works
without caching.
"""

import json
import logging
from urllib.parse import quote

import httpx

from core.config import settings
from models.schemas import ContentAnalysis, ItineraryPlan, LocationResult, VideoMetadata

logger = logging.getLogger(__name__)


def _headers() -> dict[str, str]:
    """Build Supabase REST API headers."""
    return {
        "apikey": settings.SUPABASE_KEY,
        "Authorization": f"Bearer {settings.SUPABASE_KEY}",
        "Content-Type": "application/json",
    }


async def get_cached_metadata(url: str) -> VideoMetadata | None:
    """
    Look up a URL in the Supabase cache.

    Args:
        url: The video URL to look up.

    Returns:
        A VideoMetadata object if found in cache, None otherwise.
        Returns None silently if Supabase is not configured or unreachable.
    """
    if not settings.supabase_configured:
        return None

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_cache"
        params = {"url": f"eq.{url}", "select": "metadata_json,cached_at"}

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(endpoint, headers=_headers(), params=params)

        if response.status_code != 200:
            logger.warning("Supabase cache lookup returned status %d", response.status_code)
            return None

        rows = response.json()
        if not rows:
            return None

        data = rows[0]["metadata_json"]
        if isinstance(data, str):
            data = json.loads(data)

        logger.info("Cache HIT for URL: %s", url[:80])
        return VideoMetadata(**data)

    except Exception as e:
        logger.warning("Cache lookup failed: %s", str(e))
        return None


async def store_metadata(url: str, metadata: VideoMetadata) -> None:
    """
    Store extracted metadata in the Supabase cache.

    Args:
        url: The video URL (used as the cache key).
        metadata: The VideoMetadata to cache.
    """
    if not settings.supabase_configured:
        return

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_cache"
        headers = _headers()
        # Upsert: insert or update if URL already exists
        headers["Prefer"] = "resolution=merge-duplicates"

        payload = {
            "url": url,
            "metadata_json": json.loads(metadata.model_dump_json()),
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)

        if response.status_code in (200, 201):
            logger.info("Cached metadata for URL: %s", url[:80])
        else:
            logger.warning("Supabase cache store returned status %d: %s", response.status_code, response.text[:200])

    except Exception as e:
        logger.warning("Failed to cache metadata: %s", str(e))


# ─── Stage 2: Analysis Cache ──────────────────────────────────────────────────


async def get_cached_analysis(url: str) -> ContentAnalysis | None:
    """
    Look up a previously computed ContentAnalysis for this URL from Supabase.
    Returns None if not found or if Supabase is not configured.
    """
    if not settings.supabase_configured:
        return None

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_analysis"
        params = {"url": f"eq.{url}", "select": "*", "limit": "1"}

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(endpoint, headers=_headers(), params=params)

        if response.status_code != 200:
            logger.warning("Analysis cache lookup returned status %d", response.status_code)
            return None

        rows = response.json()
        if not rows:
            return None

        row = rows[0]

        # Reconstruct ContentAnalysis from stored columns
        from models.schemas import FrameObservation, TranscriptionResult

        transcript = None
        if row.get("transcript_text"):
            transcript = TranscriptionResult(
                text=row["transcript_text"],
                language=row.get("transcript_language"),
                provider=row.get("transcript_provider"),
            )

        frame_observations = []
        if row.get("frame_observations"):
            obs_data = row["frame_observations"]
            if isinstance(obs_data, str):
                obs_data = json.loads(obs_data)
            frame_observations = [FrameObservation(**obs) for obs in obs_data]

        analysis = ContentAnalysis(
            url=row["url"],
            platform=row.get("platform", ""),
            transcript=transcript,
            transcription_skipped=row.get("transcription_skipped", False),
            frame_observations=frame_observations,
            vision_skipped=row.get("vision_skipped", False),
            caption_text=row.get("caption_text"),
            hashtags=row.get("hashtags", []),
            candidate_locations=row.get("candidate_locations", []),
            dominant_vibe=row.get("dominant_vibe"),
            content_summary=row.get("content_summary"),
            fusion_skipped=row.get("fusion_skipped", False),
            analyzed_at=row.get("analyzed_at", row.get("created_at")),
        )

        logger.info("Analysis cache HIT for URL: %s", url[:80])
        return analysis

    except Exception as e:
        logger.warning("Analysis cache lookup failed: %s", str(e))
        return None


async def store_analysis(url: str, analysis: ContentAnalysis) -> None:
    """
    Store a ContentAnalysis result in Supabase for future cache hits.
    Silently ignores failures — cache writes must never block the response.
    """
    if not settings.supabase_configured:
        return

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_analysis"
        headers = _headers()
        headers["Prefer"] = "resolution=merge-duplicates"

        # Serialize frame observations to JSON-compatible list
        frame_obs_json = [obs.model_dump() for obs in analysis.frame_observations]

        payload = {
            "url": url,
            "platform": analysis.platform,
            "transcript_text": analysis.transcript.text if analysis.transcript else None,
            "transcript_language": analysis.transcript.language if analysis.transcript else None,
            "transcript_provider": analysis.transcript.provider if analysis.transcript else None,
            "frame_observations": frame_obs_json,
            "caption_text": analysis.caption_text,
            "hashtags": analysis.hashtags,
            "candidate_locations": analysis.candidate_locations,
            "dominant_vibe": analysis.dominant_vibe,
            "content_summary": analysis.content_summary,
            "transcription_skipped": analysis.transcription_skipped,
            "vision_skipped": analysis.vision_skipped,
            "fusion_skipped": analysis.fusion_skipped,
            "analyzed_at": analysis.analyzed_at.isoformat() if analysis.analyzed_at else None,
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)

        if response.status_code in (200, 201):
            logger.info("Cached analysis for URL: %s", url[:80])
        else:
            logger.warning(
                "Analysis cache store returned status %d: %s",
                response.status_code,
                response.text[:200],
            )

    except Exception as e:
        logger.warning("Failed to cache analysis: %s", str(e))


# ─── Stage 3: Location Cache ────────────────────────────────────────────────


async def get_cached_location(url: str) -> LocationResult | None:
    """
    Look up a cached LocationResult for this URL from Supabase url_locations table.
    Returns None if not found or Supabase not configured.
    """
    if not settings.supabase_configured:
        return None

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_locations"
        params = {"url": f"eq.{url}", "select": "location_json", "limit": "1"}

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(endpoint, headers=_headers(), params=params)

        if response.status_code != 200:
            logger.warning("Location cache lookup returned status %d", response.status_code)
            return None

        rows = response.json()
        if not rows:
            return None

        data = rows[0].get("location_json")
        if isinstance(data, str):
            data = json.loads(data)

        logger.info("Location cache HIT for URL: %s", url[:80])
        return LocationResult(**data)

    except Exception as e:
        logger.warning("Location cache lookup failed: %s", str(e))
        return None


async def store_location(url: str, location: LocationResult) -> None:
    """
    Store a LocationResult in Supabase url_locations table.
    Silently ignores all failures.
    """
    if not settings.supabase_configured:
        return

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_locations"
        headers = _headers()
        headers["Prefer"] = "resolution=merge-duplicates"

        # Denormalized fields for indexing
        primary_name = None
        primary_lat = None
        primary_lng = None
        if location.primary_place and location.primary_place.validated:
            primary_name = location.primary_place.name
            primary_lat = location.primary_place.latitude
            primary_lng = location.primary_place.longitude

        payload = {
            "url": url,
            "location_json": json.loads(location.model_dump_json()),
            "primary_place_name": primary_name,
            "primary_place_lat": primary_lat,
            "primary_place_lng": primary_lng,
            "candidate_count": len(location.ranked_locations),
            "validated_count": sum(1 for p in location.validated_places if p.validated),
            "located_at": location.located_at.isoformat() if location.located_at else None,
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)

        if response.status_code in (200, 201):
            logger.info("Cached locations for URL: %s", url[:80])
        else:
            logger.warning(
                "Location cache store returned status %d: %s",
                response.status_code,
                response.text[:200],
            )

    except Exception as e:
        logger.warning("Failed to cache locations: %s", str(e))


# ─── Stage 4: Itinerary Cache ─────────────────────────────────────────────────


async def get_cached_itinerary(url: str) -> ItineraryPlan | None:
    """
    Look up a cached ItineraryPlan for this URL from Supabase url_itineraries table.
    Returns None if not found or Supabase not configured.
    """
    if not settings.supabase_configured:
        return None

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_itineraries"
        params = {"url": f"eq.{url}", "select": "itinerary_json", "limit": "1"}

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(endpoint, headers=_headers(), params=params)

        if response.status_code != 200:
            logger.warning("Itinerary cache lookup returned status %d", response.status_code)
            return None

        rows = response.json()
        if not rows:
            return None

        data = rows[0].get("itinerary_json")
        if isinstance(data, str):
            data = json.loads(data)

        logger.info("Itinerary cache HIT for URL: %s", url[:80])
        return ItineraryPlan(**data)

    except Exception as e:
        logger.warning("Itinerary cache lookup failed: %s", str(e))
        return None


async def store_itinerary(url: str, itinerary: ItineraryPlan) -> None:
    """
    Store an ItineraryPlan in Supabase url_itineraries table.
    Silently ignores all failures.
    """
    if not settings.supabase_configured:
        return

    try:
        endpoint = f"{settings.SUPABASE_URL}/rest/v1/url_itineraries"
        headers = _headers()
        headers["Prefer"] = "resolution=merge-duplicates"

        payload = {
            "url": url,
            "itinerary_json": json.loads(itinerary.model_dump_json()),
            "destination_name": itinerary.destination_name,
            "trip_days": itinerary.trip_duration_days,
            "budget_tier": itinerary.budget.budget_tier if itinerary.budget else None,
            "planned_at": itinerary.planned_at.isoformat() if itinerary.planned_at else None,
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)

        if response.status_code in (200, 201):
            logger.info("Cached itinerary for URL: %s", url[:80])
        else:
            logger.warning(
                "Itinerary cache store returned status %d: %s",
                response.status_code,
                response.text[:200],
            )

    except Exception as e:
        logger.warning("Failed to cache itinerary: %s", str(e))
