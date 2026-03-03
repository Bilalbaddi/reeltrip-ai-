"""
Audio download and transcription service.

Downloads audio-only from video URLs using yt-dlp, then transcribes
using Groq Whisper API (primary) with OpenAI Whisper API as fallback.
All blocking operations run in a thread executor to avoid blocking
the async event loop.
"""

import asyncio
import glob
import logging
import os

from core.config import settings
from models.schemas import TranscriptionResult

logger = logging.getLogger(__name__)


class TranscriptionError(Exception):
    """Raised when audio download or transcription fails."""

    def __init__(self, message: str, error_code: str = "TRANSCRIPTION_FAILED"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


async def download_audio(url: str, output_dir: str) -> str:
    """
    Download audio-only from a video URL using yt-dlp.

    Returns the absolute path to the downloaded audio file.
    Raises TranscriptionError if download fails.
    """
    import yt_dlp

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(output_dir, "audio.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "128",
            }
        ],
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
        logger.error("Audio download failed for URL '%s': %s", url[:100], str(e))
        raise TranscriptionError(
            f"Failed to download audio: {str(e)[:200]}",
            "AUDIO_DOWNLOAD_FAILED",
        ) from e

    # Find the resulting audio file
    audio_files = glob.glob(os.path.join(output_dir, "audio.*"))
    if not audio_files:
        raise TranscriptionError(
            "Audio download produced no output file.",
            "NO_AUDIO_FILE",
        )

    audio_path = os.path.abspath(audio_files[0])
    logger.info("Audio downloaded: %s", audio_path)
    return audio_path


async def transcribe_with_groq(audio_path: str) -> TranscriptionResult:
    """
    Transcribe audio using Groq Whisper API (whisper-large-v3).
    Raises TranscriptionError if the API call fails.
    """
    if not settings.groq_available:
        raise TranscriptionError(
            "Groq API key not configured.",
            "NO_GROQ_KEY",
        )

    from groq import Groq

    def _call_groq():
        client = Groq(api_key=settings.GROQ_API_KEY)
        with open(audio_path, "rb") as audio_file:
            return client.audio.transcriptions.create(
                file=(os.path.basename(audio_path), audio_file),
                model="whisper-large-v3",
                response_format="verbose_json",
            )

    try:
        loop = asyncio.get_event_loop()
        transcription = await loop.run_in_executor(None, _call_groq)

        return TranscriptionResult(
            text=transcription.text,
            language=getattr(transcription, "language", None),
            duration_seconds=getattr(transcription, "duration", None),
            provider="groq",
        )
    except TranscriptionError:
        raise
    except Exception as e:
        logger.error("Groq transcription failed: %s", str(e))
        raise TranscriptionError(
            f"Groq Whisper transcription failed: {str(e)[:200]}",
            "GROQ_TRANSCRIPTION_FAILED",
        ) from e


async def transcribe_with_openai(audio_path: str) -> TranscriptionResult:
    """
    Transcribe audio using OpenAI Whisper API (whisper-1).
    Used as fallback if Groq fails or is not configured.
    Raises TranscriptionError if the API call fails.
    """
    if not settings.openai_available:
        raise TranscriptionError(
            "OpenAI API key not configured.",
            "NO_OPENAI_KEY",
        )

    from openai import OpenAI

    def _call_openai():
        client = OpenAI(api_key=settings.OPENAI_API_KEY)
        with open(audio_path, "rb") as audio_file:
            return client.audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="verbose_json",
            )

    try:
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, _call_openai)

        return TranscriptionResult(
            text=result.text,
            language=getattr(result, "language", None),
            duration_seconds=getattr(result, "duration", None),
            provider="openai",
        )
    except TranscriptionError:
        raise
    except Exception as e:
        logger.error("OpenAI transcription failed: %s", str(e))
        raise TranscriptionError(
            f"OpenAI Whisper transcription failed: {str(e)[:200]}",
            "OPENAI_TRANSCRIPTION_FAILED",
        ) from e


async def transcribe_video(url: str, temp_dir: str) -> TranscriptionResult:
    """
    Full pipeline: download audio then transcribe.
    Tries Groq first, falls back to OpenAI.

    Args:
        url: Video URL to download audio from.
        temp_dir: Unique temp directory for this request (caller manages cleanup).

    Returns:
        TranscriptionResult with transcript text and metadata.

    Raises:
        TranscriptionError: If all transcription attempts fail.
    """
    audio_path = await download_audio(url, temp_dir)

    # Try Groq first
    if settings.groq_available:
        try:
            result = await transcribe_with_groq(audio_path)
            logger.info("Transcription complete via Groq (lang: %s)", result.language)
            return result
        except TranscriptionError as e:
            logger.warning("Groq transcription failed, trying OpenAI fallback: %s", e.message)

    # Fall back to OpenAI
    if settings.openai_available:
        try:
            result = await transcribe_with_openai(audio_path)
            logger.info("Transcription complete via OpenAI fallback (lang: %s)", result.language)
            return result
        except TranscriptionError as e:
            logger.error("OpenAI fallback also failed: %s", e.message)
            raise

    raise TranscriptionError(
        "No transcription API available. Configure GROQ_API_KEY or OPENAI_API_KEY.",
        "NO_TRANSCRIPTION_API",
    )
