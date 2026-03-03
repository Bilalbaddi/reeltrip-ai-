-- ReelTrip — Supabase Schema
-- Run this in the Supabase SQL Editor to create the cache table.

CREATE TABLE IF NOT EXISTS url_cache (
    url TEXT PRIMARY KEY,
    metadata_json JSONB NOT NULL,
    cached_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Enable Row Level Security (required by Supabase)
ALTER TABLE url_cache ENABLE ROW LEVEL SECURITY;

-- Allow anonymous reads and inserts via the anon key
CREATE POLICY "Allow public read" ON url_cache FOR SELECT USING (true);
CREATE POLICY "Allow public insert" ON url_cache FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow public update" ON url_cache FOR UPDATE USING (true);
