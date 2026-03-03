"""
Google Places API client.

Handles Text Search, Place Details, Nearby Search, and Photo URL resolution
using httpx async HTTP client. All calls are non-fatal — they return
None or empty lists on failure and log errors.
"""

import asyncio
import logging

import httpx

from core.config import settings
from models.schemas import NearbyPlace, PlacePhoto, RankedLocation, ValidatedPlace

logger = logging.getLogger(__name__)

PLACES_BASE_URL = "https://maps.googleapis.com/maps/api/place"
TEXT_SEARCH_URL = f"{PLACES_BASE_URL}/textsearch/json"
DETAILS_URL = f"{PLACES_BASE_URL}/details/json"
NEARBY_SEARCH_URL = f"{PLACES_BASE_URL}/nearbysearch/json"
PHOTO_URL = f"{PLACES_BASE_URL}/photo"


class PlacesAPIError(Exception):
    """Raised on Google Places API errors (quota, auth)."""

    def __init__(self, message: str, error_code: str = "PLACES_API_ERROR"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


def resolve_photo_url(photo_reference: str, max_width: int = 800) -> str:
    """Construct a Google Places photo URL from a photo_reference string."""
    return (
        f"{PHOTO_URL}?maxwidth={max_width}"
        f"&photo_reference={photo_reference}"
        f"&key={settings.GOOGLE_PLACES_API_KEY}"
    )


async def text_search_place(query: str) -> dict | None:
    """
    Call Google Places Text Search API for a location name.
    Returns the first result dict or None if not found.
    """
    if not settings.google_places_available:
        return None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                TEXT_SEARCH_URL,
                params={
                    "query": query,
                    "key": settings.GOOGLE_PLACES_API_KEY,
                    "language": "en",
                },
            )

        data = response.json()
        status = data.get("status", "")

        if status == "OK":
            results = data.get("results", [])
            return results[0] if results else None
        elif status == "ZERO_RESULTS":
            return None
        elif status == "REQUEST_DENIED":
            logger.warning("Places API request denied: %s", data.get("error_message", ""))
            raise PlacesAPIError("Google Places request denied.", "REQUEST_DENIED")
        elif status == "OVER_QUERY_LIMIT":
            logger.warning("Google Places quota exceeded")
            raise PlacesAPIError("Google Places quota exceeded.", "QUOTA_EXCEEDED")
        else:
            logger.warning("Places text search returned status: %s", status)
            return None

    except PlacesAPIError:
        raise
    except Exception as e:
        logger.warning("Places text search failed: %s", str(e))
        return None


async def get_place_details(place_id: str) -> dict | None:
    """
    Call Google Places Details API for a specific place_id.
    Returns the 'result' dict or None on failure.
    """
    try:
        fields = "name,formatted_address,geometry,rating,website,opening_hours,editorial_summary,photos,url"

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                DETAILS_URL,
                params={
                    "place_id": place_id,
                    "fields": fields,
                    "key": settings.GOOGLE_PLACES_API_KEY,
                },
            )

        data = response.json()
        if data.get("status") == "OK":
            return data.get("result")
        return None

    except Exception as e:
        logger.warning("Places details failed for %s: %s", place_id, str(e))
        return None


async def nearby_search(lat: float, lng: float, place_type: str, radius: int = 3000) -> list[dict]:
    """
    Call Google Places Nearby Search for a location type near given coordinates.
    Returns list of result dicts (up to 3 items).
    """
    type_map = {
        "attraction": "tourist_attraction",
        "restaurant": "restaurant",
        "stay": "lodging",
    }
    google_type = type_map.get(place_type, place_type)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                NEARBY_SEARCH_URL,
                params={
                    "location": f"{lat},{lng}",
                    "radius": radius,
                    "type": google_type,
                    "key": settings.GOOGLE_PLACES_API_KEY,
                },
            )

        data = response.json()
        return data.get("results", [])[:3]

    except Exception as e:
        logger.warning("Places nearby search failed: %s", str(e))
        return []


async def validate_and_enrich_location(ranked: RankedLocation) -> ValidatedPlace:
    """
    Take a RankedLocation and return a ValidatedPlace.
    Calls Text Search to validate, then constructs the ValidatedPlace.
    """
    if not settings.google_places_available:
        return ValidatedPlace(
            raw_name=ranked.name,
            confidence=ranked.confidence,
            location_type=ranked.location_type,
            validation_skipped=True,
            validation_skip_reason="Google Places API key not configured",
        )

    try:
        result = await text_search_place(ranked.name)

        if not result:
            return ValidatedPlace(
                raw_name=ranked.name,
                confidence=ranked.confidence,
                location_type=ranked.location_type,
                validated=False,
            )

        place_id = result.get("place_id")
        geo = result.get("geometry", {}).get("location", {})
        lat = geo.get("lat")
        lng = geo.get("lng")

        # Build Google Maps URL
        google_maps_url = None
        if place_id:
            google_maps_url = f"https://maps.google.com/?q=place_id:{place_id}"

        # Extract types (filter out generic ones)
        raw_types = result.get("types", [])
        filtered_types = [
            t for t in raw_types
            if t not in ("point_of_interest", "establishment", "geocode", "political")
        ]

        # Extract first photo
        photo = None
        photos = result.get("photos", [])
        if photos:
            ref = photos[0].get("photo_reference")
            if ref:
                photo = PlacePhoto(
                    photo_reference=ref,
                    photo_url=resolve_photo_url(ref),
                    width=photos[0].get("width"),
                    height=photos[0].get("height"),
                )

        return ValidatedPlace(
            raw_name=ranked.name,
            confidence=ranked.confidence,
            location_type=ranked.location_type,
            validated=True,
            place_id=place_id,
            name=result.get("name", ranked.name),
            formatted_address=result.get("formatted_address"),
            latitude=lat,
            longitude=lng,
            rating=result.get("rating"),
            google_maps_url=google_maps_url,
            types=filtered_types,
            photo=photo,
        )

    except PlacesAPIError:
        return ValidatedPlace(
            raw_name=ranked.name,
            confidence=ranked.confidence,
            location_type=ranked.location_type,
            validation_skipped=True,
            validation_skip_reason="Google Places API error",
        )
    except Exception as e:
        logger.warning("Validation failed for '%s': %s", ranked.name, str(e))
        return ValidatedPlace(
            raw_name=ranked.name,
            confidence=ranked.confidence,
            location_type=ranked.location_type,
            validation_skipped=True,
            validation_skip_reason=f"Validation error: {str(e)[:100]}",
        )


async def enrich_primary_place(place: ValidatedPlace) -> ValidatedPlace:
    """
    Fetch Place Details for the primary destination.
    Returns the place with website, opening_hours, editorial_summary populated.
    """
    if not place.validated or not place.place_id:
        return place

    try:
        details = await get_place_details(place.place_id)
        if not details:
            return place

        place.website = details.get("website")

        opening_hours = details.get("opening_hours", {})
        place.opening_hours = opening_hours.get("weekday_text", [])

        editorial = details.get("editorial_summary", {})
        if isinstance(editorial, dict):
            place.editorial_summary = editorial.get("overview")
        elif isinstance(editorial, str):
            place.editorial_summary = editorial

        return place

    except Exception as e:
        logger.warning("Primary place enrichment failed: %s", str(e))
        return place


async def validate_locations(
    ranked: list[RankedLocation],
    max_validate: int = 5,
) -> list[ValidatedPlace]:
    """
    Validate the top N ranked locations concurrently using asyncio.gather.
    Returns list of ValidatedPlace objects, validated first.
    """
    to_validate = ranked[:max_validate]
    tasks = [validate_and_enrich_location(r) for r in to_validate]
    results = await asyncio.gather(*tasks)
    places = list(results)

    # Sort: validated first (by confidence desc), then unvalidated
    places.sort(
        key=lambda p: (p.validated, p.confidence),
        reverse=True,
    )
    return places


async def fetch_nearby_places(
    primary: ValidatedPlace,
) -> tuple[list[NearbyPlace], list[NearbyPlace], list[NearbyPlace]]:
    """
    Fetch nearby attractions, restaurants, and stays for the primary destination.
    Returns (attractions, restaurants, stays) tuple, max 3 items each.
    """
    if not primary.latitude or not primary.longitude:
        return [], [], []

    try:
        attr_raw, rest_raw, stay_raw = await asyncio.gather(
            nearby_search(primary.latitude, primary.longitude, "attraction"),
            nearby_search(primary.latitude, primary.longitude, "restaurant"),
            nearby_search(primary.latitude, primary.longitude, "stay"),
        )

        def _to_nearby(items: list[dict], category: str) -> list[NearbyPlace]:
            result = []
            for r in items:
                # Skip the primary place itself
                if r.get("name") == primary.name:
                    continue
                result.append(
                    NearbyPlace(
                        place_id=r.get("place_id"),
                        name=r.get("name", ""),
                        vicinity=r.get("vicinity"),
                        rating=r.get("rating"),
                        types=r.get("types", [])[:3],
                        category=category,
                    )
                )
            return result[:3]

        return (
            _to_nearby(attr_raw, "attraction"),
            _to_nearby(rest_raw, "restaurant"),
            _to_nearby(stay_raw, "stay"),
        )

    except Exception as e:
        logger.warning("Nearby search failed: %s", str(e))
        return [], [], []
