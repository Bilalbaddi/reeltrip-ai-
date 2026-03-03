-- ReelTrip Stage 3: Location validation cache table
-- Run this in the Supabase SQL Editor after running analysis_schema.sql

CREATE TABLE IF NOT EXISTS url_locations (
    id BIGSERIAL PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    location_json JSONB NOT NULL,
    primary_place_name TEXT,
    primary_place_lat DOUBLE PRECISION,
    primary_place_lng DOUBLE PRECISION,
    candidate_count INTEGER DEFAULT 0,
    validated_count INTEGER DEFAULT 0,
    located_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_url_locations_url ON url_locations(url);
CREATE INDEX IF NOT EXISTS idx_url_locations_located_at ON url_locations(located_at DESC);

-- Enable Row Level Security (required by Supabase)
ALTER TABLE url_locations ENABLE ROW LEVEL SECURITY;

-- Allow anonymous reads and writes via the anon key
CREATE POLICY "Allow public read on url_locations" ON url_locations FOR SELECT USING (true);
CREATE POLICY "Allow public insert on url_locations" ON url_locations FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow public update on url_locations" ON url_locations FOR UPDATE USING (true);

COMMENT ON TABLE url_locations IS 'Cache for Stage 3 ReelTrip validated location results per video URL';
