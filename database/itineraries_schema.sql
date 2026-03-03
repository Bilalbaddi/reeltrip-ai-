-- ReelTrip Stage 4: Itinerary planning cache table
-- Run this in the Supabase SQL Editor after running locations_schema.sql

CREATE TABLE IF NOT EXISTS url_itineraries (
    id BIGSERIAL PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    itinerary_json JSONB NOT NULL,
    destination_name TEXT,
    trip_days INTEGER DEFAULT 2,
    budget_tier TEXT,
    planned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for fast URL lookups
CREATE INDEX IF NOT EXISTS idx_url_itineraries_url ON url_itineraries(url);

-- Index for querying recent plans
CREATE INDEX IF NOT EXISTS idx_url_itineraries_planned_at ON url_itineraries(planned_at DESC);

-- Enable Row Level Security (required by Supabase)
ALTER TABLE url_itineraries ENABLE ROW LEVEL SECURITY;

-- Allow anonymous reads and writes via the anon key
CREATE POLICY "Allow public read on url_itineraries"
    ON url_itineraries FOR SELECT USING (true);

CREATE POLICY "Allow public insert on url_itineraries"
    ON url_itineraries FOR INSERT WITH CHECK (true);

CREATE POLICY "Allow public update on url_itineraries"
    ON url_itineraries FOR UPDATE USING (true);

COMMENT ON TABLE url_itineraries IS 'Cache for Stage 4 ReelTrip itinerary plans per video URL';
