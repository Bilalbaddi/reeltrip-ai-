-- ReelTrip Stage 2: Analysis cache table
-- Run this in the Supabase SQL Editor after running schema.sql from Stage 1

CREATE TABLE IF NOT EXISTS url_analysis (
    id BIGSERIAL PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    platform TEXT,
    transcript_text TEXT,
    transcript_language TEXT,
    transcript_provider TEXT,
    frame_observations JSONB DEFAULT '[]'::jsonb,
    caption_text TEXT,
    hashtags TEXT[] DEFAULT ARRAY[]::TEXT[],
    candidate_locations TEXT[] DEFAULT ARRAY[]::TEXT[],
    dominant_vibe TEXT,
    content_summary TEXT,
    transcription_skipped BOOLEAN DEFAULT FALSE,
    vision_skipped BOOLEAN DEFAULT FALSE,
    fusion_skipped BOOLEAN DEFAULT FALSE,
    analyzed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_url_analysis_url ON url_analysis(url);
CREATE INDEX IF NOT EXISTS idx_url_analysis_analyzed_at ON url_analysis(analyzed_at DESC);

-- Enable Row Level Security (required by Supabase)
ALTER TABLE url_analysis ENABLE ROW LEVEL SECURITY;

-- Allow anonymous reads and writes via the anon key
CREATE POLICY "Allow public read on url_analysis" ON url_analysis FOR SELECT USING (true);
CREATE POLICY "Allow public insert on url_analysis" ON url_analysis FOR INSERT WITH CHECK (true);
CREATE POLICY "Allow public update on url_analysis" ON url_analysis FOR UPDATE USING (true);

COMMENT ON TABLE url_analysis IS 'Cache for Stage 2 ReelTrip AI analysis results per video URL';
