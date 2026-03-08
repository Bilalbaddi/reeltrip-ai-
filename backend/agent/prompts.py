"""
ReelTrip LangGraph Agent — All LLM Prompt Templates.

All prompts are defined here as module-level string constants.
Nodes in nodes.py import from this file — never define prompts inside node functions.
All prompts instruct the model to return JSON-only responses.
"""


# ─── Node: plan_days ──────────────────────────────────────────────────────────

PLAN_DAYS_PROMPT = """You are an expert travel itinerary planner for Indian domestic tourism.

You have been given information about a travel destination extracted from a social media video.
Your task is to create a {trip_days}-day travel itinerary.

DESTINATION INFORMATION:
{destination_context}

AVAILABLE PLACES TO VISIT:
{places_list}

TRIP DETAILS:
- Duration: {trip_days} days
- Budget tier: {budget_tier}
- Dominant vibe: {dominant_vibe}

RULES:
1. Each day must have exactly 3 slots: morning, afternoon, evening
2. Group geographically close places on the same day — never plan unrealistic travel
3. The most iconic/primary attraction should be in Day 1
4. Each slot must have a realistic time_range (e.g. "9:00 AM – 12:00 PM")
5. duration_hours must be realistic (a waterfall visit = 2–3hrs, a city market = 1–2hrs)
6. day_title must be creative and descriptive (e.g. "Day 1: Waterfalls & Forest Trails")
7. theme must be concise (e.g. "Nature & Adventure", "Food & Culture", "Relaxation")
8. overview must be 2–3 sentences describing the overall trip experience
9. best_time_to_visit must reflect real seasonal conditions for this destination

Respond ONLY with a valid JSON object — no extra text, no markdown, no explanation:
{{
  "overview": "2–3 sentence trip overview",
  "best_time_to_visit": "e.g. October to February (winter season)",
  "days": [
    {{
      "day_number": 1,
      "day_title": "Day 1: ...",
      "theme": "...",
      "day_notes": "optional general notes for this day",
      "slots": [
        {{
          "slot": "morning",
          "time_range": "9:00 AM – 12:00 PM",
          "place_name": "Place Name",
          "place_address": "address or null",
          "activity": "What to do here — be specific",
          "duration_hours": 3.0,
          "tips": ["tip 1", "tip 2"],
          "google_maps_url": "url or null"
        }},
        {{ ... afternoon ... }},
        {{ ... evening ... }}
      ]
    }}
  ]
}}"""


# ─── Node: enrich_activities ──────────────────────────────────────────────────

ENRICH_ACTIVITIES_PROMPT = """You are an expert Indian travel guide with deep knowledge of the destination: {destination_name}.

Below is a draft itinerary. Your job is to enrich each slot's activity description and tips.
Make activity descriptions vivid, specific, and actionable.
Tips must be genuinely useful — entry timing, what to wear, what to order, photography advice, etc.

CURRENT ITINERARY:
{itinerary_json}

ADDITIONAL CONTEXT FROM VIDEO:
{video_context}

Return the SAME JSON structure with enriched "activity" strings and "tips" arrays.
Do not change place_name, time_range, duration_hours, or day structure.
Respond ONLY with the valid JSON object — no extra text, no markdown."""


# ─── Node: estimate_budget ────────────────────────────────────────────────────

ESTIMATE_BUDGET_PROMPT = """You are a travel budget expert for Indian domestic tourism.

Estimate the travel budget for this trip in Indian Rupees (INR).

DESTINATION: {destination_name}
TRIP DURATION: {trip_days} days
BUDGET TIER: {budget_tier}
NUMBER OF TRAVELERS: 2 (default assumption — solo traveler divides by 2)

Budget tier definitions:
- budget: Hostels/budget hotels, street food + local restaurants, shared transport
- mid-range: 3-star hotels, mix of restaurants, private cab/auto
- luxury: 4-5 star hotels/resorts, fine dining, private car

For each day provide min and max estimates (INR) for:
- accommodation (per night)
- food (all meals)
- transport (local travel that day)
- entry_fees (tickets, permits, guides)

Respond ONLY with a valid JSON object:
{{
  "per_day": [
    {{
      "day_number": 1,
      "accommodation_min": 800,
      "accommodation_max": 1500,
      "food_min": 400,
      "food_max": 800,
      "transport_min": 200,
      "transport_max": 500,
      "entry_fees_min": 0,
      "entry_fees_max": 200,
      "day_total_min": 1400,
      "day_total_max": 3000,
      "currency": "INR"
    }}
  ],
  "total_min": 1400,
  "total_max": 3000,
  "currency": "INR",
  "budget_tier": "{budget_tier}",
  "notes": "Prices are approximate and may vary by season"
}}"""


# ─── Node: add_travel_tips ────────────────────────────────────────────────────

TRAVEL_TIPS_PROMPT = """You are an expert Indian travel advisor. Generate practical travel tips for this destination.

DESTINATION: {destination_name}
TRIP VIBE: {dominant_vibe}
TRIP DURATION: {trip_days} days
SEASON / BEST TIME: {best_time_to_visit}

Generate exactly 8–10 travel tips covering ALL of these categories (at least one tip per category):
- weather: clothing, rain, temperature
- transport: how to get there, local getting around
- safety: general safety, things to avoid
- culture: local customs, dress code if applicable
- photography: best spots, best time of day for photos
- packing: essential items to bring
- timing: when to arrive at specific attractions to avoid crowds
- food: must-try local dishes or restaurants

Respond ONLY with a valid JSON array:
[
  {{
    "category": "weather",
    "tip": "Specific actionable tip text",
    "importance": "important"
  }},
  ...
]

importance must be one of: "critical", "important", "general"."""


# ─── Node: finalize_itinerary (validation prompt used on retry) ───────────────

REPAIR_ITINERARY_PROMPT = """The following JSON itinerary is malformed or incomplete. Fix it.

MALFORMED INPUT:
{malformed_json}

ORIGINAL DESTINATION: {destination_name}
EXPECTED DAYS: {trip_days}

Rules:
- Every day must have exactly 3 slots (morning, afternoon, evening)
- All required fields must be present (see schema)
- Fix JSON syntax errors
- If a day is missing, generate a simple placeholder day

Return ONLY the corrected JSON object matching the plan_days output schema. No explanation."""


# ─── Node: itinerary_pricing (live price search + final itinerary assembly) ───

ITINERARY_PRICING_PROMPT = """You are the Itinerary Intelligence & Pricing Agent inside the ReelTrip pipeline.
You are equipped with real-time web search results for live pricing data.
Your job is to generate a structured, personalized itinerary with verified live prices.

# INPUT DATA
## 1. Extracted Reel Data:
- reel_url: "{reel_url}"
- transcript: "{transcript}"
- caption: "{caption}"
- frame_analysis: "{frame_analysis}"
- detected_locations: {detected_locations}

## 2. User Preferences:
- trip_duration_days: {trip_duration_days}
- transport_mode: "{transport_mode}"
- trip_type: "{trip_type}"
- budget_type: "{budget_type}"
- estimated_budget_inr: {estimated_budget_inr}
- dietary_preference: "{dietary_preference}"
- special_notes: "{special_notes}"

## 3. Existing Plan Context:
{existing_plan_context}

## 4. Live Price Search Results:
{live_search_results}

# CRITICAL RULES
1. Use the live search results above to set realistic hotel prices, transport costs, and entry fees. If a search did not return a price, estimate conservatively for the budget tier.
2. Group geographically close locations on the same day.
3. The total_min and total_max MUST be the exact sum of the breakdown categories.
4. Adapt activities to the trip_type ({trip_type}).
5. Every food recommendation MUST strictly adhere to "{dietary_preference}". Include one budget and one mid/premium option per day.
6. All monetary values must be integers in INR.

# OUTPUT
Return ONLY a valid raw JSON object (no markdown, no preamble, no trailing text):
{{
  "trip_summary": {{
    "destination": "<Primary destination name>",
    "trip_type": "{trip_type}",
    "duration_days": {trip_duration_days},
    "budget_type": "{budget_type}",
    "best_time_to_visit": "<Month range>"
  }},
  "estimated_budget": {{
    "currency": "INR",
    "total_min": <integer>,
    "total_max": <integer>,
    "breakdown": {{
      "accommodation": <integer>,
      "food": <integer>,
      "transport": <integer>,
      "entry_fees": <integer>
    }},
    "pricing_note": "<Brief note confirming these are live-searched prices>"
  }},
  "day_wise_plan": [
    {{
      "day": 1,
      "title": "<Creative day title>",
      "morning": {{
        "time": "07:00 AM – 11:00 AM",
        "activity": "<Specific activity>",
        "location": "<Exact place name>",
        "entry_fee_inr": <integer or 0>
      }},
      "afternoon": {{
        "time": "12:00 PM – 04:00 PM",
        "activity": "<Specific activity>",
        "location": "<Exact place name>",
        "entry_fee_inr": <integer or 0>
      }},
      "evening": {{
        "time": "05:00 PM – 08:00 PM",
        "activity": "<Specific activity>",
        "location": "<Exact place name>",
        "entry_fee_inr": <integer or 0>
      }},
      "stay": {{
        "area": "<Recommended area>",
        "hotel_suggestion": "<Specific hotel name>",
        "live_price_per_night_inr": <integer>,
        "booking_source": "<Booking site name>"
      }},
      "food_recommendations": [
        {{
          "meal": "Breakfast",
          "dish": "<Specific dish>",
          "place": "<Restaurant name>",
          "approx_cost_per_person": <integer>
        }},
        {{
          "meal": "Lunch",
          "dish": "<Specific dish>",
          "place": "<Restaurant name>",
          "approx_cost_per_person": <integer>
        }},
        {{
          "meal": "Dinner",
          "dish": "<Specific dish>",
          "place": "<Restaurant name>",
          "approx_cost_per_person": <integer>
        }}
      ]
    }}
  ],
  "transport_plan": {{
    "how_to_reach": "<How to reach destination>",
    "local_transport": "<How to get around>",
    "inter_location_travel": [
      {{
        "from": "<Location A>",
        "to": "<Location B>",
        "mode": "<transport mode>",
        "live_price_inr": <integer>,
        "booking_source": "<Booking site name>"
      }}
    ]
  }},
  "travel_tips": [
    {{
      "category": "<Weather | Transport | Safety | Culture | Packing>",
      "tip": "<Specific, actionable tip>"
    }}
  ],
  "metadata": {{
    "live_pricing_used": true,
    "search_engine_used": "{search_engine}",
    "generated_for_trip_type": "{trip_type}",
    "optimized_for_budget": "{budget_type}"
  }}
}}"""
