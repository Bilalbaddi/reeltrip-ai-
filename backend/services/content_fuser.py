"""
Content fusion service.

Combines all signals (transcript, frame observations, captions, hashtags)
into a unified ContentAnalysis using Groq LLM. Always returns a result —
never raises exceptions. Degrades gracefully when data or API is unavailable.
"""

import asyncio
import json
import logging
import re
from datetime import datetime

from core.config import settings
from models.schemas import ContentAnalysis, FrameObservation, TranscriptionResult

logger = logging.getLogger(__name__)


class ContentFusionError(Exception):
    """Raised when content fusion fails (used internally, never propagated)."""

    def __init__(self, message: str, error_code: str = "FUSION_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


def extract_hashtags(text: str | None) -> list[str]:
    """Extract all #hashtag strings from text. Returns lowercase tags without the # symbol."""
    if not text:
        return []
    return [tag.lower() for tag in re.findall(r"#(\w+)", text)]


LOCATION_EXTRACTION_PROMPT = """You are a travel location expert.
Below is combined information from a travel video: transcript, visual observations, captions, and hashtags.

Extract ALL possible location names from this information — countries, states, cities, towns, landmarks, beaches, mountains, temples, waterfalls, neighborhoods, or any specific place name.

Also determine:
1. The single dominant travel vibe: adventure / romantic / luxury / budget / family / solo / cultural / nature
2. A 2-3 sentence human-readable summary of what this travel video is about and where it seems to be filmed.

Respond ONLY with a valid JSON object:
{
  "candidate_locations": ["list of location name strings — be specific, include all hints"],
  "dominant_vibe": "single vibe word from the list above",
  "content_summary": "2-3 sentence summary of the video"
}

If you cannot determine any locations, return an empty list.
Do not guess wildly — only include locations with reasonable evidence from the input text."""


async def fuse_content(
    url: str,
    platform: str,
    transcript: TranscriptionResult | None,
    frame_observations: list[FrameObservation],
    description: str | None,
    analyzed_at: datetime,
) -> ContentAnalysis:
    """
    Combine all signals and call Groq LLM to extract locations, vibe, and summary.
    Always returns a ContentAnalysis — never raises.
    """
    try:
        hashtags = extract_hashtags(description)

        # Build combined context string
        context_parts = []

        if transcript and transcript.text:
            context_parts.append(f"TRANSCRIPT:\n{transcript.text}")

        if description:
            context_parts.append(f"VIDEO CAPTION:\n{description[:500]}")

        if hashtags:
            context_parts.append(f"HASHTAGS: {', '.join(['#' + h for h in hashtags])}")

        for i, obs in enumerate(frame_observations):
            obs_parts = []
            if obs.location_type:
                obs_parts.append(f"Location type: {obs.location_type}")
            if obs.landmarks:
                obs_parts.append(f"Landmarks: {', '.join(obs.landmarks)}")
            if obs.visible_text:
                obs_parts.append(f"Visible text: {', '.join(obs.visible_text)}")
            if obs.activities:
                obs_parts.append(f"Activities: {', '.join(obs.activities)}")
            if obs.geographic_clues:
                obs_parts.append(f"Geographic clues: {', '.join(obs.geographic_clues)}")
            if obs_parts:
                context_parts.append(f"FRAME {i + 1} OBSERVATIONS:\n" + "\n".join(obs_parts))

        combined_context = "\n\n".join(context_parts)

        # If no analyzable content, return minimal result
        if not combined_context.strip():
            return ContentAnalysis(
                url=url,
                platform=platform,
                transcript=transcript,
                transcription_skipped=(transcript is None),
                frame_observations=frame_observations,
                vision_skipped=(len(frame_observations) == 0),
                caption_text=description,
                hashtags=hashtags,
                fusion_skipped=True,
                fusion_skip_reason="No analyzable content found",
                analyzed_at=analyzed_at,
            )

        # Check if Groq is available
        if not settings.groq_available:
            return ContentAnalysis(
                url=url,
                platform=platform,
                transcript=transcript,
                transcription_skipped=(transcript is None),
                frame_observations=frame_observations,
                vision_skipped=(len(frame_observations) == 0),
                caption_text=description,
                hashtags=hashtags,
                fusion_skipped=True,
                fusion_skip_reason="No LLM API configured",
                analyzed_at=analyzed_at,
            )

        # Call Groq LLM for content fusion
        from groq import Groq

        def _call_groq():
            client = Groq(api_key=settings.GROQ_API_KEY)
            return client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a travel content analysis expert. Always respond with valid JSON only.",
                    },
                    {
                        "role": "user",
                        "content": f"{LOCATION_EXTRACTION_PROMPT}\n\nCONTENT TO ANALYZE:\n{combined_context}",
                    },
                ],
                max_tokens=600,
                temperature=0.1,
            )

        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(None, _call_groq)

        raw_text = response.choices[0].message.content
        logger.debug("Fusion LLM response: %s", raw_text[:300])

        # Strip markdown code fences if present
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            lines = [l for l in lines if not l.strip().startswith("```")]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning("Could not parse fusion JSON, using raw text as summary")
            return ContentAnalysis(
                url=url,
                platform=platform,
                transcript=transcript,
                transcription_skipped=(transcript is None),
                frame_observations=frame_observations,
                vision_skipped=(len(frame_observations) == 0),
                caption_text=description,
                hashtags=hashtags,
                content_summary=raw_text[:500],
                analyzed_at=analyzed_at,
            )

        return ContentAnalysis(
            url=url,
            platform=platform,
            transcript=transcript,
            transcription_skipped=(transcript is None),
            frame_observations=frame_observations,
            vision_skipped=(len(frame_observations) == 0),
            caption_text=description,
            hashtags=hashtags,
            candidate_locations=parsed.get("candidate_locations", []),
            dominant_vibe=parsed.get("dominant_vibe"),
            content_summary=parsed.get("content_summary"),
            analyzed_at=analyzed_at,
        )

    except Exception as e:
        logger.error("Content fusion failed: %s", str(e))
        return ContentAnalysis(
            url=url,
            platform=platform,
            transcript=transcript,
            transcription_skipped=(transcript is None),
            frame_observations=frame_observations,
            vision_skipped=(len(frame_observations) == 0),
            caption_text=description,
            hashtags=extract_hashtags(description),
            fusion_skipped=True,
            fusion_skip_reason=f"Fusion error: {str(e)[:200]}",
            analyzed_at=analyzed_at,
        )
