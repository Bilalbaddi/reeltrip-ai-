"""
Video frame extraction service.

Downloads video using yt-dlp and extracts keyframes at calculated
timestamps using ffmpeg subprocess calls. All blocking operations
run in a thread executor to avoid blocking the async event loop.
"""

import asyncio
import glob
import logging
import os
import subprocess

from core.config import settings

logger = logging.getLogger(__name__)


class FrameExtractionError(Exception):
    """Raised when frame extraction fails."""

    def __init__(self, message: str, error_code: str = "FRAME_EXTRACTION_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


def is_ffmpeg_available() -> bool:
    """Returns True if ffmpeg is installed and accessible on PATH."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


async def download_video(url: str, output_dir: str) -> str:
    """
    Download video (low quality for speed) using yt-dlp for frame extraction.
    Returns absolute path to the downloaded video file.
    """
    import yt_dlp

    ydl_opts = {
        "format": "worst[ext=mp4]/worst/bestvideo[height<=480]+bestaudio/best[height<=480]",
        "outtmpl": os.path.join(output_dir, "video.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }

    # Inject cookies for Instagram authentication
    cookie_path = settings.cookies_file_path
    if cookie_path:
        ydl_opts["cookiefile"] = str(cookie_path)

    def _download_sync():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _download_sync)
    except Exception as e:
        logger.error("Video download failed for URL '%s': %s", url[:100], str(e))
        raise FrameExtractionError(
            f"Failed to download video: {str(e)[:200]}",
            "VIDEO_DOWNLOAD_FAILED",
        ) from e

    # Find the resulting video file
    video_files = glob.glob(os.path.join(output_dir, "video.*"))
    if not video_files:
        raise FrameExtractionError(
            "Video download produced no output file.",
            "NO_VIDEO_FILE",
        )

    video_path = os.path.abspath(video_files[0])
    logger.info("Video downloaded: %s", video_path)
    return video_path


def calculate_frame_timestamps(duration_seconds: float, frame_count: int = 4) -> list[float]:
    """
    Calculate timestamps at which to extract frames.

    For normal videos: evenly spaced at 25%, 50%, 75%, 90% of duration.
    For very short videos (< 5s): uses 1s, 2s, 3s, 4s or fewer.
    """
    if duration_seconds <= 0:
        return [0.5]

    if duration_seconds < 5:
        timestamps = []
        for i in range(1, frame_count + 1):
            t = float(i)
            if t < duration_seconds:
                timestamps.append(t)
        if not timestamps:
            timestamps = [duration_seconds * 0.5]
        return sorted(set(timestamps))

    # Normal distribution: 25%, 50%, 75%, 90%
    percentages = [0.25, 0.50, 0.75, 0.90]
    timestamps = [round(duration_seconds * p, 2) for p in percentages[:frame_count]]

    # Clamp all values to be within valid range
    max_ts = duration_seconds - 0.1
    timestamps = [min(t, max_ts) for t in timestamps]

    return sorted(set(timestamps))


async def extract_frames(video_path: str, output_dir: str, timestamps: list[float]) -> list[str]:
    """
    Extract frames at given timestamps using ffmpeg subprocess.
    Returns list of absolute paths to extracted JPEG frame images.
    """
    loop = asyncio.get_event_loop()
    frame_paths = []

    async def _extract_single(i: int, timestamp: float) -> str | None:
        output_path = os.path.join(output_dir, f"frame_{i:02d}.jpg")
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(timestamp),
            "-i", video_path,
            "-vframes", "1",
            "-q:v", "2",
            output_path,
        ]

        def _run_ffmpeg():
            return subprocess.run(cmd, capture_output=True, timeout=30)

        try:
            result = await loop.run_in_executor(None, _run_ffmpeg)
            if result.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 0:
                return os.path.abspath(output_path)
            else:
                logger.warning("Frame extraction failed at %.2fs (returncode: %d)", timestamp, result.returncode)
                return None
        except Exception as e:
            logger.warning("Frame extraction error at %.2fs: %s", timestamp, str(e))
            return None

    # Run all frame extractions concurrently
    tasks = [_extract_single(i, ts) for i, ts in enumerate(timestamps)]
    results = await asyncio.gather(*tasks)

    frame_paths = [p for p in results if p is not None]

    if not frame_paths:
        raise FrameExtractionError(
            "Could not extract any frames from the video.",
            "NO_FRAMES_EXTRACTED",
        )

    logger.info("Extracted %d frames from video", len(frame_paths))
    return frame_paths


async def extract_video_frames(
    url: str, temp_dir: str, duration_seconds: float | None = None
) -> tuple[list[str], list[float]]:
    """
    Full pipeline: check ffmpeg -> download video -> calculate timestamps -> extract frames.

    Returns a tuple of (frame_paths, timestamps).
    """
    if not is_ffmpeg_available():
        raise FrameExtractionError(
            "ffmpeg not found on PATH. Install ffmpeg to enable visual analysis.",
            "FFMPEG_NOT_FOUND",
        )

    video_path = await download_video(url, temp_dir)

    duration = duration_seconds or 30.0
    timestamps = calculate_frame_timestamps(duration, settings.MAX_FRAME_COUNT)

    frame_paths = await extract_frames(video_path, temp_dir, timestamps)

    return frame_paths, timestamps
