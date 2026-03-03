"""
Vision analysis service.

Analyzes video frames using Groq Vision LLM (Llama 3.2 11B) to
extract travel location signals. Each frame is encoded as base64
and sent individually. Frame failures are handled gracefully —
individual frame errors never crash the pipeline.
"""

import asyncio
import base64
import json
import logging

from core.config import settings
from models.schemas import FrameObservation

logger = logging.getLogger(__name__)


class VisionAnalysisError(Exception):
    """Raised when vision analysis fails (used internally, never propagated)."""

    def __init__(self, message: str, error_code: str = "VISION_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


def encode_image_to_base64(image_path: str) -> str:
    """Read an image file and return its base64-encoded string."""
    with open(image_path, "rb") as img_file:
        return base64.b64encode(img_file.read()).decode("utf-8")


FRAME_ANALYSIS_PROMPT = """You are analyzing a frame from a travel video.
Examine this image carefully and respond ONLY with a valid JSON object — no extra text, no markdown.

Return exactly this JSON structure:
{
  "location_type": "string or null — beach/mountain/city/temple/forest/waterfall/desert/village/cafe/market/viewpoint/other",
  "landmarks": ["list of specific named places, monuments, or recognizable landmarks visible — empty list if none"],
  "visible_text": ["list of any readable text in the image — signs, boards, banners, subtitles — empty list if none"],
  "activities": ["list of activities shown — trekking, swimming, eating, sightseeing, cycling, etc. — empty list if none"],
  "geographic_clues": ["list of clues about location — architecture style, vegetation type, terrain, flag, vehicle type, etc."],
  "travel_vibe": "adventure/romantic/luxury/budget/family/solo/cultural/nature — pick the single best match or null"
}

Be specific. If you see a sign with text, include it in visible_text exactly as written.
If you recognize a specific landmark, name it precisely in landmarks.
If nothing useful is visible, return empty lists rather than guessing."""


async def analyze_frame(image_path: str, frame_index: int, timestamp: float) -> FrameObservation:
    """
    Send a single frame to Groq Vision LLM and return structured observations.
    Never raises — returns a placeholder FrameObservation on any failure.
    """
    try:
        if not settings.groq_available:
            return FrameObservation(
                frame_index=frame_index,
                timestamp_seconds=timestamp,
                raw_observation="Groq API key not configured.",
            )

        base64_image = encode_image_to_base64(image_path)

        from groq import Groq

        def _call_vision():
            client = Groq(api_key=settings.GROQ_API_KEY)
            return client.chat.completions.create(
                model="meta-llama/llama-4-scout-17b-16e-instruct",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/jpeg;base64,{base64_image}",
                                },
                            },
                            {
                                "type": "text",
                                "text": FRAME_ANALYSIS_PROMPT,
                            },
                        ],
                    }
                ],
                max_tokens=500,
                temperature=0.1,
            )

        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(None, _call_vision)

        raw_text = response.choices[0].message.content
        logger.debug("Vision response for frame %d: %s", frame_index, raw_text[:200])

        # Strip markdown code fences if present
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            # Remove first and last lines (```json and ```)
            lines = [l for l in lines if not l.strip().startswith("```")]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning("Could not parse vision JSON for frame %d, storing raw text", frame_index)
            return FrameObservation(
                frame_index=frame_index,
                timestamp_seconds=timestamp,
                raw_observation=raw_text[:500],
            )

        return FrameObservation(
            frame_index=frame_index,
            timestamp_seconds=timestamp,
            location_type=parsed.get("location_type"),
            landmarks=parsed.get("landmarks", []),
            visible_text=parsed.get("visible_text", []),
            activities=parsed.get("activities", []),
            geographic_clues=parsed.get("geographic_clues", []),
            raw_observation=raw_text[:500],
        )

    except Exception as e:
        logger.error("Vision analysis failed for frame %d: %s", frame_index, str(e))
        return FrameObservation(
            frame_index=frame_index,
            timestamp_seconds=timestamp,
            raw_observation=f"Analysis failed: {str(e)[:200]}",
        )


async def analyze_frames(frame_paths: list[str], timestamps: list[float]) -> list[FrameObservation]:
    """
    Analyze all frames concurrently using asyncio.gather.
    Returns list of FrameObservation objects.
    Individual frame failures return placeholders — never raises.
    """
    tasks = [
        analyze_frame(path, i, ts)
        for i, (path, ts) in enumerate(zip(frame_paths, timestamps))
    ]
    results = await asyncio.gather(*tasks)
    return list(results)
