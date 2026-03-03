"""
URL validation and utility functions.

Provides URL validation for supported video platforms (Instagram Reels, YouTube Shorts)
and a helper to format duration in seconds into a human-readable string.
"""


def is_valid_reel_url(url: str) -> tuple[bool, str]:
    """
    Validate whether a URL is a supported Instagram Reel or YouTube Short.

    Args:
        url: The URL string to validate.

    Returns:
        A tuple of (is_valid, platform_or_reason).
        If valid: (True, "instagram") or (True, "youtube").
        If invalid: (False, "unsupported") or (False, "invalid").
    """
    try:
        cleaned = url.strip()

        # Instagram Reels
        if "instagram.com/reel/" in cleaned or "instagram.com/p/" in cleaned:
            return (True, "instagram")

        # YouTube Shorts and standard YouTube URLs
        if (
            "youtube.com/shorts/" in cleaned
            or "youtu.be/" in cleaned
            or "youtube.com/watch" in cleaned
        ):
            return (True, "youtube")

        return (False, "unsupported")
    except Exception:
        return (False, "invalid")


def format_duration(seconds: int | None) -> str:
    """
    Format a duration in seconds into a human-readable string.

    Args:
        seconds: Duration in seconds, or None.

    Returns:
        Formatted string like "2m 34s", "45s", or "1h 2m 0s".
        Returns "Unknown" if seconds is None or 0.
    """
    if not seconds:
        return "Unknown"

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    elif minutes > 0:
        return f"{minutes}m {secs}s"
    else:
        return f"{secs}s"
