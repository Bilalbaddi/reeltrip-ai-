"""
Video metadata extraction service.

Uses yt-dlp to asynchronously extract metadata from Instagram Reels
and YouTube Shorts URLs. All yt-dlp operations run in a thread executor
to avoid blocking the async event loop. Results are cached in Supabase
so the same URL is never fetched twice.
"""

import asyncio
import logging
from datetime import datetime, timezone

import yt_dlp

from core.config import settings
from models.schemas import VideoMetadata
from services.cache import get_cached_metadata, store_metadata
from utils.url_validator import format_duration, is_valid_reel_url

logger = logging.getLogger(__name__)


class VideoExtractionError(Exception):
    """Raised when yt-dlp fails to extract video metadata."""

    def __init__(self, message: str, error_code: str = "EXTRACTION_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


async def extract_video_metadata(url: str) -> VideoMetadata:
    """
    Extract metadata from a video URL using yt-dlp.

    Returns cached results if available. Otherwise, calls yt-dlp,
    caches the result in Supabase, and returns it.

    Args:
        url: The video URL to extract metadata from.

    Returns:
        A VideoMetadata object with the extracted information.

    Raises:
        VideoExtractionError: If the URL is invalid, unsupported, or extraction fails.
    """
    # Step 1: Validate the URL
    is_valid, platform = is_valid_reel_url(url)

    if not is_valid and platform == "unsupported":
        raise VideoExtractionError(
            "Unsupported URL platform. Only Instagram Reels and YouTube Shorts are supported.",
            "UNSUPPORTED_PLATFORM",
        )

    if not is_valid:
        raise VideoExtractionError(
            "Invalid or malformed URL.",
            "INVALID_URL",
        )

    # Step 2: Check cache before calling yt-dlp
    cached = await get_cached_metadata(url)
    if cached is not None:
        return cached

    # Step 3: Configure yt-dlp options
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "ignoreerrors": False,
    }

    # Inject cookie file for Instagram authentication (if configured)
    cookie_path = settings.cookies_file_path
    if cookie_path:
        ydl_opts["cookiefile"] = str(cookie_path)
        logger.debug("Using cookie file: %s", cookie_path)

    # Instagram-specific hardening
    if platform == "instagram":
        ydl_opts["http_headers"] = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        if not cookie_path:
            raise VideoExtractionError(
                "Instagram Reels require cookie authentication. "
                "Please export your Instagram cookies to a Netscape-format .txt file "
                "and set COOKIES_FILE in your .env file.",
                "COOKIES_REQUIRED",
            )

    # Step 4: Define synchronous extraction function
    def _extract_sync(video_url: str) -> dict:
        """Run yt-dlp extraction synchronously (called in thread executor)."""
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(video_url, download=False)

    # Step 5: Run in thread executor to avoid blocking the event loop
    try:
        loop = asyncio.get_event_loop()
        info = await loop.run_in_executor(None, _extract_sync, url)
    except Exception as e:
        logger.error("yt-dlp extraction failed for URL '%s': %s", url[:100], str(e))
        error_str = str(e).lower()

        # Instagram-specific error detection
        if platform == "instagram":
            if any(kw in error_str for kw in ["login", "cookie", "session", "401", "challenge"]):
                raise VideoExtractionError(
                    "Instagram session has expired. Please re-export fresh cookies "
                    "from your browser and replace the cookies file.",
                    "COOKIES_EXPIRED",
                ) from e
            raise VideoExtractionError(
                "Failed to extract Instagram Reel. This usually means your cookies "
                "have expired or Instagram is blocking the request. "
                "Try refreshing your cookies file.",
                "INSTAGRAM_FAILED",
            ) from e

        raise VideoExtractionError(
            "Failed to extract video information. The URL may be invalid, private, or unavailable.",
            "EXTRACTION_FAILED",
        ) from e

    # Step 6: Check if info was returned
    if info is None:
        raise VideoExtractionError(
            "Could not retrieve video information. The video may be private or deleted.",
            "NO_INFO_RETURNED",
        )

    # Step 7: Build VideoMetadata
    description = info.get("description", "")
    if description and len(description) > 300:
        description = description[:300]

    result = VideoMetadata(
        url=url,
        platform=platform,
        title=info.get("title"),
        duration_seconds=info.get("duration"),
        duration_formatted=format_duration(info.get("duration")),
        thumbnail=info.get("thumbnail"),
        uploader=info.get("uploader") or info.get("channel") or info.get("creator"),
        view_count=info.get("view_count"),
        like_count=info.get("like_count"),
        description=description or None,
        extracted_at=datetime.now(timezone.utc),
    )

    # Step 8: Cache the result for future lookups
    await store_metadata(url, result)

    return result
