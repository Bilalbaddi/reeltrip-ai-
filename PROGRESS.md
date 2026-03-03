# ReelTrip – Development Progress

## Stage 1: Foundation, Web App & Video Metadata Extraction
**Status:** Complete
**Completed On:** 2026-02-28

---

### Files Created
| File | Purpose |
|------|---------|
| backend/main.py | FastAPI entry point, routes, CORS, static serving |
| backend/core/config.py | Environment config via pydantic-settings |
| backend/utils/url_validator.py | URL validation + platform detection + duration formatter |
| backend/models/schemas.py | All Pydantic v2 request/response models |
| backend/services/video_extractor.py | yt-dlp async wrapper with cache integration + cookie support |
| backend/services/cache.py | Supabase-based URL metadata cache (get/store via httpx) |
| frontend/index.html | Single-page web UI |
| frontend/style.css | Full dark-theme stylesheet |
| frontend/app.js | All frontend JS — fetch calls, DOM updates |
| database/schema.sql | Supabase table definition for url_cache |
| .env.example | Environment variable template |
| .gitignore | Git ignore rules (includes cookie + db patterns) |
| requirements.txt | Python dependencies |
| README.md | Project documentation |
| PROGRESS.md | This file |

---

### API Endpoints
| Method | Path | Description | Auth Required |
|--------|------|-------------|---------------|
| GET | /health | Service health check | No |
| POST | /api/extract | Extract video metadata from URL (cached) | No |
| GET | / | Serves the frontend web app | No |

**Example — POST /api/extract**

Request:
```json
{ "url": "https://www.youtube.com/shorts/dQw4w9WgXcQ" }
```

Success Response:
```json
{
  "success": true,
  "data": {
    "url": "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "platform": "youtube",
    "title": "Video Title Here",
    "duration_seconds": 30,
    "duration_formatted": "30s",
    "thumbnail": "https://...",
    "uploader": "Creator Name",
    "view_count": 1200000,
    "extracted_at": "2026-02-28T12:00:00"
  },
  "error": null,
  "error_code": null
}
```

Error Response:
```json
{
  "success": false,
  "data": null,
  "error": "Unsupported URL platform. Only Instagram Reels and YouTube Shorts are supported.",
  "error_code": "UNSUPPORTED_PLATFORM"
}
```

---

### Frontend Pages
| Route | File | Description |
|-------|------|-------------|
| / | frontend/index.html | Main web app — URL input + metadata display |

---

### Environment Variables
| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| APP_ENV | development | No | App environment (development/production) |
| LOG_LEVEL | INFO | No | Python logging level |
| ALLOWED_ORIGINS | localhost:8000 | No | CORS allowed origins (JSON array) |
| COOKIES_FILE | (empty) | No | Path to Instagram cookies file (Netscape format) |
| SUPABASE_URL | (empty) | No | Supabase project URL |
| SUPABASE_KEY | (empty) | No | Supabase anon/public API key |

---

### How to Run (Stage 1)
```bash
python -m venv venv
source venv/bin/activate       # On Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with Supabase credentials and cookie file path
# Run database/schema.sql in Supabase SQL Editor
cd backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000
# Open: http://localhost:8000
```

---

### Supabase Cache Setup
1. Create a Supabase project at [supabase.com](https://supabase.com)
2. Open the SQL Editor and run `database/schema.sql`
3. Copy your project URL and anon key into `.env`
4. Restart the server — caching is now active

**Cache behavior:**
- First request for a URL: yt-dlp fetches metadata, stores in Supabase, returns result
- Subsequent requests for same URL: returns instantly from Supabase (no yt-dlp call)
- If Supabase is not configured: app works normally, just without caching

---

### Instagram Cookie Setup
1. Install a browser extension like "Get cookies.txt LOCALLY"
2. Log into Instagram in your browser
3. Export cookies to a `.txt` file in the project root
4. Set `COOKIES_FILE=your-cookies-file.txt` in `.env`
5. Cookie files are gitignored (`*cookies*` pattern) — never committed

---

### Known Limitations in Stage 1
- No AI, no LLM, no location detection — metadata extraction only
- Instagram Reels extraction may fail for private/restricted content or if cookies expire
- No authentication or rate limiting on the API
- Frontend is served as a static file — no SSR, no React
- No PDF export, no itinerary, no budget estimation yet
- Cache has no TTL — entries persist indefinitely (fine for video metadata)

---

### Critical Notes — Read Before Starting Stage 2
1. **yt-dlp is synchronous** — always run it inside `run_in_executor` to avoid blocking the event loop
2. **FastAPI lifespan is used**, not the deprecated `@app.on_event("startup")` — do not change this
3. **Pydantic v2 syntax** is used throughout — field validators use `@field_validator`, not `@validator`
4. **CORS is configured via settings** — update `ALLOWED_ORIGINS` in `.env` when deploying
5. **Instagram extraction is fragile** — yt-dlp may return partial data or fail for some Reels; all fields are nullable in the schema for this reason
6. **`run_in_executor` uses the default thread pool** — for high concurrency later, consider a custom executor
7. **Frontend fetches to `/api/extract`** — the `/api/` prefix is intentional to separate API routes from page routes
8. **Static files are served from `../frontend`** relative to `backend/main.py` — resolved via `Path(__file__)` for Windows compatibility
9. **No Telegram bot in Stage 1** — bot integration is deferred to a later stage
10. **All metadata fields are optional/nullable** — yt-dlp doesn't always return all fields, especially for Instagram
11. **Supabase cache is transparent** — if Supabase is unreachable or not configured, all cache operations silently no-op
12. **Cookie file path is in `.env`** — never hardcoded, resolved relative to project root via `Path(__file__)`
13. **`.env` path is resolved from `config.py`** — uses `Path(__file__).resolve().parent.parent.parent / ".env"` so it works regardless of CWD

---

---

## Stage 2: Audio + Vision Intelligence Layer
**Status:** Complete
**Completed On:** 2026-02-28

---

### New Files Created
| File | Purpose |
|------|---------|
| backend/services/audio_transcriber.py | Audio download (yt-dlp) + Whisper transcription (Groq primary, OpenAI fallback) |
| backend/services/frame_extractor.py | Video download (yt-dlp) + keyframe extraction (ffmpeg subprocess) |
| backend/services/vision_analyzer.py | Frame analysis via Groq Vision LLM (Llama 3.2 11B) |
| backend/services/content_fuser.py | Fuses all signals via Groq LLM (Llama 3.3 70B) |
| database/analysis_schema.sql | Supabase `url_analysis` table for Stage 2 cache |
| temp/.gitkeep | Temp directory for intermediate files |

### Modified Files
| File | Changes |
|------|---------|
| backend/core/config.py | Added GROQ_API_KEY, OPENAI_API_KEY, feature flags, temp dir config |
| backend/models/schemas.py | Added FrameObservation, TranscriptionResult, ContentAnalysis, AnalyzeRequest, AnalyzeResponse |
| backend/services/cache.py | Added get_cached_analysis(), store_analysis() for url_analysis table |
| backend/main.py | Added POST /api/analyze route, Stage 2 startup logging |
| frontend/index.html | Added progress steps, analysis results card sections |
| frontend/style.css | Added Stage 2 styles (progress, vibes, pills, transcript, observations) |
| frontend/app.js | Updated to call /api/analyze, progress animation, renderAnalysis() |
| requirements.txt | Added groq, openai packages |
| .env.example | Added GROQ_API_KEY, OPENAI_API_KEY |
| .gitignore | Added temp/ pattern |

---

### New API Endpoint
| Method | Path | Description |
|--------|------|-------------|
| POST | /api/analyze | Full Stage 2 pipeline: metadata + transcription + vision + fusion |

**Pipeline flow:**
```
URL → Stage 1 metadata extraction
    → Audio download → Whisper transcription (Groq/OpenAI)
    → Video download → ffmpeg keyframe extraction → Vision LLM analysis
    → Content fusion (Groq LLM) → candidate locations, vibe, summary
    → Cache in Supabase → Return AnalyzeResponse
```

---

### New Environment Variables
| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| GROQ_API_KEY | (empty) | For AI features | Groq API key (free at console.groq.com) |
| OPENAI_API_KEY | (empty) | No | OpenAI key — only used as Whisper fallback |

---

### Stage 2 Setup
1. Get a free Groq API key at [console.groq.com](https://console.groq.com)
2. Add `GROQ_API_KEY=gsk_...` to `.env`
3. Optionally add `OPENAI_API_KEY=sk-...` for Whisper fallback
4. Run `database/analysis_schema.sql` in Supabase SQL Editor
5. Ensure `ffmpeg` is installed (`ffmpeg -version` to check)
6. `pip install -r requirements.txt` to install groq + openai packages
7. Restart the server

---

### Stage 2 Architecture Notes
- **Graceful degradation**: Every Stage 2 step can fail independently. If transcription fails, vision still runs. If vision fails, fusion still runs with whatever data is available. Partial results are clearly communicated to the user.
- **Temp file management**: Each request gets a unique temp subdirectory (`temp/{uuid}/`), cleaned up in a `finally` block even on errors. No leftover files.
- **Analysis cache**: Results are cached in Supabase `url_analysis` table. Same URL never re-analyzed.
- **No new blocking calls**: All Groq/OpenAI SDK calls run in `run_in_executor` threads.
- **Frontend progress**: Simulated progress steps animate while waiting for the API response, with real status updates on completion.

---

---

## Stage 3: Location Identification, Validation & Geocoding
**Status:** Complete
**Completed On:** 2026-02-28

---

### New Files Created
| File | Purpose |
|------|---------|
| backend/services/location_cleaner.py | Dedup, filter, Groq LLM ranking of candidate locations |
| backend/services/places_client.py | Google Places API: text search, details, nearby, photo URL |
| database/locations_schema.sql | Supabase `url_locations` cache table |

### Modified Files
| File | Changes |
|------|---------|
| backend/core/config.py | Added GOOGLE_PLACES_API_KEY, ENABLE_GEOCODING, MAX_LOCATIONS_TO_VALIDATE + google_places_available property |
| backend/models/schemas.py | Appended 8 Stage 3 models (RankedLocation, PlacePhoto, NearbyPlace, ValidatedPlace, LocationResult, LocateRequest, LocateResponse) |
| backend/services/cache.py | Added get_cached_location(), store_location() for url_locations table |
| backend/main.py | Refactored Stage 2 into _run_analysis_pipeline() helper, added POST /api/locate route, updated health to stage=3 |
| frontend/index.html | Leaflet CDN, 2 new progress steps, location card + map + nearby HTML |
| frontend/style.css | Appended Stage 3 styles (location cards, map, nearby tabs, confidence badges) |
| frontend/app.js | handleSubmit → /api/locate, added renderLocations(), Leaflet map, nearby tab switching |
| .env.example | Added GOOGLE_PLACES_API_KEY |

---

### New API Endpoint
| Method | Path | Description |
|--------|------|-------------|
| POST | /api/locate | Full Stage 1+2+3 pipeline: metadata + analysis + location validation + nearby places |

**Pipeline flow:**
```
URL → Check location cache (return if hit)
    → Stage 1 metadata extraction (from cache or yt-dlp)
    → Stage 2 analysis (from cache or run pipeline)
    → Extract candidate_locations from fusion
    → LLM ranking via Groq (clean, dedup, rank by confidence)
    → Google Places validation (text search → geocode → photo)
    → Enrich primary place (details API → website, hours, editorial)
    → Nearby search (attractions, restaurants, stays)
    → Build LocationResult → Cache → Return LocateResponse
```

---

### New Environment Variables
| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| GOOGLE_PLACES_API_KEY | (empty) | For geocoding | Google Places API key (enable Places API in Google Cloud Console) |

---

### Stage 3 Setup
1. Enable the Places API in your [Google Cloud Console](https://console.cloud.google.com/apis/library/places-backend.googleapis.com)
2. Create an API key and add `GOOGLE_PLACES_API_KEY=AIza...` to `.env`
3. Run `database/locations_schema.sql` in Supabase SQL Editor
4. Restart the server — health check will show `stage: 3`

---

### Stage 3 Architecture Notes
- **Graceful degradation**: If Google Places API key is missing, locations are still ranked by the LLM but not geocoded. The `geocoding_skipped` flag is set with a reason.
- **Location cleaning pipeline**: Raw candidate strings → prefilter (remove generic words, dedup) → Groq LLM ranking (confidence 0.0-1.0, type classification) → Google Places validation → enrichment
- **Three-level caching**: Metadata (`url_cache`), analysis (`url_analysis`), and locations (`url_locations`) are all cached independently. Same URL never re-processed.
- **Pipeline reuse**: Stage 2 pipeline is refactored into `_run_analysis_pipeline()` shared by both `/api/analyze` and `/api/locate` — no code duplication.
- **Leaflet.js map**: Interactive OpenStreetMap-based map with markers for all validated locations, popups with place names and addresses.
- **Nearby places**: Three categories (attractions, restaurants, stays) fetched concurrently via Google Places Nearby Search, rendered with tab switching UI.
- **Never 500**: Every stage wrapped in try/except — partial results are returned with explanatory flags rather than server errors.

---

---

## Stage 4: LangGraph Itinerary Planning Agent
**Status:** Complete
**Completed On:** 2026-03-01

---

### New Files Created
| File | Purpose |
|------|---------|
| backend/agent/__init__.py | Agent package marker |
| backend/agent/state.py | LangGraph TypedDict state definition (AgentState) |
| backend/agent/prompts.py | All LLM prompt templates for 4 LLM-calling nodes |
| backend/agent/nodes.py | 6 node functions (load_context, plan_days, enrich_activities, estimate_budget, add_travel_tips, finalize_itinerary) |
| backend/agent/graph.py | StateGraph build + compile + run_planning_agent() async wrapper |
| database/itineraries_schema.sql | Supabase `url_itineraries` cache table |

### Modified Files
| File | Changes |
|------|---------|
| backend/core/config.py | Added ENABLE_PLANNING, DEFAULT_TRIP_DAYS settings |
| backend/models/schemas.py | Appended 8 Stage 4 models (TimeSlot, DayPlan, BudgetBreakdown, TripBudget, TravelTip, ItineraryPlan, PlanRequest, PlanResponse) |
| backend/services/cache.py | Added get_cached_itinerary(), store_itinerary() for url_itineraries table |
| backend/main.py | Refactored Stage 3 into _run_location_pipeline() helper, added POST /api/plan route, updated health to stage=4 |
| frontend/index.html | Added progress step 7 (planning), itinerary card with day accordion + budget + tips sections |
| frontend/style.css | Appended Stage 4 styles (itinerary card, day accordion, time slots, budget breakdown, travel tips) |
| frontend/app.js | handleSubmit → /api/plan, added renderItinerary() with day accordion, budget, tips rendering |
| requirements.txt | Added langgraph, langchain-core |
| .env.example | Added ENABLE_PLANNING, DEFAULT_TRIP_DAYS |

---

### New API Endpoint
| Method | Path | Description |
|--------|------|-------------|
| POST | /api/plan | Full Stage 1+2+3+4 pipeline: metadata + analysis + location + itinerary planning |

**Pipeline flow:**
```
URL → Check itinerary cache (return if hit)
    → Stage 1 metadata extraction (from cache or yt-dlp)
    → Stage 2 analysis (from cache or run pipeline)
    → Stage 3 location validation (from cache or run pipeline)
    → LangGraph planning agent:
        load_context → plan_days (LLM) → enrich_activities (LLM)
        → estimate_budget (LLM) → add_travel_tips (LLM)
        → finalize_itinerary → ItineraryPlan
    → Cache itinerary → Return PlanResponse
```

---

### LangGraph Agent Architecture
- **6 nodes** in a linear StateGraph pipeline
- **4 LLM calls** using Groq SDK directly (llama-3.3-70b-versatile)
- **Synchronous graph.invoke()** wrapped in `run_in_executor` to avoid blocking FastAPI
- **TypedDict state** with `Annotated[list[str], operator.add]` for error accumulation
- **Groq client passed via config** (`config["configurable"]["groq_client"]`)
- **Auto trip duration**: 1-3 places → 1 day, 4-7 → 2 days, 8-12 → 3 days, 13+ → 4 days (cap)
- **Budget in INR**: Per-day min/max breakdown for accommodation, food, transport, entry fees
- **Travel tips**: 8-10 tips across 8 categories with importance levels

---

### New Environment Variables
| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| ENABLE_PLANNING | true | No | Enable/disable itinerary planning |
| DEFAULT_TRIP_DAYS | 2 | No | Default trip duration when auto-calculation not possible |

---

### Stage 4 Setup
1. Ensure `GROQ_API_KEY` is configured in `.env` (same key used for Stage 2)
2. Run `database/itineraries_schema.sql` in Supabase SQL Editor
3. `pip install -r requirements.txt` to install langgraph + langchain-core
4. Restart the server — health check will show `stage: 4`

---

### Stage 4 Architecture Notes
- **Pipeline reuse**: Stage 3 location pipeline extracted into `_run_location_pipeline()` shared by both `/api/locate` and `/api/plan` — same pattern as Stage 2's `_run_analysis_pipeline()`.
- **Graceful degradation**: If GROQ_API_KEY is missing or ENABLE_PLANNING is false, returns partial response with all Stage 1-3 data but `planning_skipped=True`.
- **Error resilience**: Every agent node wraps its body in try/except — catches all exceptions, appends to errors list, never raises. If plan_days fails, downstream nodes skip gracefully.
- **Three-tier caching**: Itinerary results cached in Supabase `url_itineraries` table (JSONB). Same URL returns instantly from cache on subsequent requests.
- **Frontend accordion**: Day plans rendered as collapsible accordion (Day 1 open by default). Budget shows total + per-category breakdown in INR. Tips displayed with category badges and importance levels.
