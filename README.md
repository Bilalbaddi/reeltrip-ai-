# ReelTrip

**AI-powered travel planning from Instagram Reels and YouTube Shorts.**

Stage 1 of a multi-stage AI travel planning app.

## What is ReelTrip?

ReelTrip transforms travel inspiration into actionable trip plans. Paste an Instagram Reel or YouTube Short showcasing a destination, and ReelTrip extracts video information, detects locations, and generates a complete day-wise itinerary with budget estimates. Stage 1 focuses on the foundation: video URL input and metadata extraction.

## Stage 1 Features

- Accept Instagram Reel and YouTube Shorts URLs
- Extract video metadata (title, duration, thumbnail, uploader, views) via yt-dlp
- Instagram Reels support via cookie-based authentication (cookie file path configured in `.env`)
- Supabase-powered metadata cache — same URL is never fetched twice
- Display results in a polished dark-themed web interface
- RESTful API with structured JSON responses
- Client-side and server-side URL validation
- Friendly error messages for invalid/unsupported URLs

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend Framework | FastAPI |
| ASGI Server | Uvicorn |
| Video Metadata | yt-dlp |
| Data Validation | Pydantic v2 |
| Config Management | pydantic-settings |
| Cache / Database | Supabase (PostgreSQL) |
| HTTP Client | httpx |
| Frontend | HTML5 + CSS3 + Vanilla JS |
| Python Version | 3.11+ |

## Prerequisites

- Python 3.11+
- pip
- A stable internet connection (for yt-dlp to fetch metadata)
- A Supabase project (for metadata caching — optional, app works without it)
- Instagram cookies file (for Instagram Reels — optional, YouTube works without it)

## Setup & Run

```bash
# 1. Clone the repo
git clone <your-repo-url>
cd reel_trip

# 2. Create and activate virtual environment
python -m venv venv
source venv/bin/activate       # On Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set up environment
cp .env.example .env
# Edit .env with your Supabase URL and key (optional)
# Add your Instagram cookies file path (optional)

# 5. Set up Supabase (optional)
# Run database/schema.sql in the Supabase SQL Editor

# 6. Start the server
cd backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# 7. Open the app
# Visit: http://localhost:8000
```

## API Reference

### GET /health

Service health check.

```bash
curl http://localhost:8000/health
```

Response:
```json
{
  "status": "ok",
  "service": "ReelTrip API",
  "stage": 1,
  "environment": "development"
}
```

### POST /api/extract

Extract video metadata from a URL. Returns cached result if available, otherwise fetches via yt-dlp and caches for future requests.

```bash
curl -X POST http://localhost:8000/api/extract \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/shorts/dQw4w9WgXcQ"}'
```

Success response:
```json
{
  "success": true,
  "data": {
    "url": "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "platform": "youtube",
    "title": "Video Title",
    "duration_seconds": 30,
    "duration_formatted": "30s",
    "thumbnail": "https://...",
    "uploader": "Creator Name",
    "view_count": 1200000,
    "extracted_at": "2026-02-28T12:00:00"
  }
}
```

Error response:
```json
{
  "success": false,
  "error": "Unsupported URL platform. Only Instagram Reels and YouTube Shorts are supported.",
  "error_code": "UNSUPPORTED_PLATFORM"
}
```

## Testing

Try these URLs to verify the app works:

- **YouTube Short**: `https://www.youtube.com/shorts/dQw4w9WgXcQ`
- **Instagram Reel**: Paste any public Instagram Reel URL (requires cookies configured)
- **Invalid URL**: `https://google.com` (should show unsupported platform error)
- **Empty URL**: Submit with no input (should show empty URL error)

## Project Roadmap

| Stage | Description | Status |
|-------|-------------|--------|
| Stage 1 | Foundation + URL input + metadata extraction + Supabase cache | Complete |
| Stage 2 | Audio transcription (Whisper) + frame extraction | Next |
| Stage 3 | Vision LLM location detection (Groq) | Planned |
| Stage 4 | LangGraph agent + itinerary generation | Planned |
| Stage 5 | User preferences + budget estimation | Planned |
| Stage 6 | PDF export + sharing | Planned |
