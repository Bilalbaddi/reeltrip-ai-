"""
Location cleaning and ranking service.

Cleans, deduplicates, and ranks candidate location names using Groq LLM.
Input is a raw list[str] from Stage 2's ContentAnalysis.candidate_locations.
Output is a list[RankedLocation] sorted by confidence descending.
Never raises — returns best-effort results on any failure.
"""

import asyncio
import json
import logging

from core.config import settings
from models.schemas import RankedLocation

logger = logging.getLogger(__name__)


class LocationCleaningError(Exception):
    """Raised when location cleaning fails (used internally, never propagated)."""

    def __init__(self, message: str, error_code: str = "LOCATION_CLEANING_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


# Generic words that are never valid place names
NON_PLACE_WORDS = {
    "travel", "trip", "journey", "adventure", "beautiful", "amazing", "video",
    "reel", "shorts", "vlog", "visit", "explore", "place", "location", "spot",
    "destination", "here", "there", "this", "that", "the", "and", "with",
    "hidden", "gem", "must", "best", "top", "great", "incredible", "stunning",
    "paradise", "heaven", "dream", "perfect", "wonderful", "awesome", "cool",
    "wow", "omg", "nice", "good", "love", "like", "check", "out", "go",
}


def prefilter_candidates(candidates: list[str]) -> list[str]:
    """
    Remove obviously non-place strings before sending to LLM.

    - Strips whitespace, removes empty strings and strings < 2 chars
    - Removes strings entirely in NON_PLACE_WORDS (case-insensitive)
    - Removes pure numbers
    - Deduplicates case-insensitively (keeps first occurrence)
    - Returns max 20 items (LLM cost control)
    """
    seen: set[str] = set()
    result: list[str] = []

    for candidate in candidates:
        stripped = candidate.strip()
        if not stripped or len(stripped) < 2:
            continue
        if stripped.lower() in NON_PLACE_WORDS:
            continue
        if stripped.isdigit():
            continue

        key = stripped.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(stripped)

    return result[:20]


LOCATION_RANKING_PROMPT = """You are a geographic expert. Below is a list of candidate location names extracted from a travel video.

Your task:
1. Remove any entries that are clearly NOT real places (generic words, activities, emotions, people names)
2. Standardize place names (fix obvious typos, use official English names)
3. Rank the remaining real places by specificity — most specific and confident first
4. Assign a confidence score from 0.0 to 1.0 (1.0 = you are certain this is a real, specific place)
5. Classify each as: landmark / city / region / country / unknown

Return ONLY a valid JSON array — no extra text, no markdown, no explanation:
[
  {
    "name": "standardized place name",
    "confidence": 0.95,
    "location_type": "landmark",
    "source": "fusion"
  },
  ...
]

If none of the candidates are real places, return an empty array: []

CANDIDATE LOCATIONS:
{candidates}"""


async def clean_and_rank_locations(
    candidates: list[str],
    source_map: dict[str, str] | None = None,
) -> list[RankedLocation]:
    """
    Take raw candidate location strings from Stage 2.
    Return cleaned, deduplicated, LLM-ranked list of RankedLocation objects.

    source_map: optional dict mapping candidate name -> source
    Always returns a list — never raises. Returns empty list on failure.
    """
    if not candidates:
        return []

    prefiltered = prefilter_candidates(candidates)
    if not prefiltered:
        return []

    # If no LLM, return basic RankedLocations from prefiltered list
    if not settings.groq_available:
        logger.info("Groq not available — returning unranked locations")
        return [
            RankedLocation(
                name=loc,
                confidence=0.5,
                location_type="unknown",
                source=(source_map or {}).get(loc, "fusion"),
            )
            for loc in prefiltered[:settings.MAX_LOCATIONS_TO_VALIDATE]
        ]

    try:
        from groq import Groq

        candidates_text = "\n".join(f"- {c}" for c in prefiltered)

        def _call_groq():
            client = Groq(api_key=settings.GROQ_API_KEY)
            return client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a geographic expert. Always respond with valid JSON only.",
                    },
                    {
                        "role": "user",
                        "content": LOCATION_RANKING_PROMPT.format(candidates=candidates_text),
                    },
                ],
                max_tokens=800,
                temperature=0.0,
            )

        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(None, _call_groq)

        raw_text = response.choices[0].message.content
        logger.debug("Location ranking response: %s", raw_text[:300])

        # Strip markdown code fences if present
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            lines = [line for line in lines if not line.strip().startswith("```")]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning("Could not parse location ranking JSON, returning prefiltered")
            return [
                RankedLocation(
                    name=loc,
                    confidence=0.5,
                    location_type="unknown",
                    source="fusion",
                )
                for loc in prefiltered[:settings.MAX_LOCATIONS_TO_VALIDATE]
            ]

        if not isinstance(parsed, list):
            parsed = [parsed]

        # Build RankedLocation objects
        ranked = []
        for item in parsed:
            if not isinstance(item, dict) or "name" not in item:
                continue
            name = item["name"]
            ranked.append(
                RankedLocation(
                    name=name,
                    confidence=float(item.get("confidence", 0.5)),
                    location_type=item.get("location_type", "unknown"),
                    source=(source_map or {}).get(name, item.get("source", "fusion")),
                )
            )

        # Sort by confidence descending, cap at 10
        ranked.sort(key=lambda r: r.confidence, reverse=True)
        return ranked[:10]

    except Exception as e:
        logger.error("Location ranking failed: %s", str(e))
        return [
            RankedLocation(
                name=loc,
                confidence=0.5,
                location_type="unknown",
                source="fusion",
            )
            for loc in prefiltered[:settings.MAX_LOCATIONS_TO_VALIDATE]
        ]
