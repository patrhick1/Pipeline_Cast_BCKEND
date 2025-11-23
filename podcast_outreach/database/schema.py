# podcast_outreach/database/schema.py
 
import psycopg2
from psycopg2 import sql
from psycopg2.extras import DictCursor
import os
from dotenv import load_dotenv
 
# Load environment variables from .env file at the start
load_dotenv()
 
# --- Database Connection ---
def get_db_connection():
    """Establishes a connection to the PostgreSQL database."""
    try:
        conn = psycopg2.connect(
            dbname=os.environ.get("PGDATABASE"),
            user=os.environ.get("PGUSER"),
            password=os.environ.get("PGPASSWORD"),
            host=os.environ.get("PGHOST"),
            port=os.environ.get("PGPORT")
        )
        return conn
    except psycopg2.OperationalError as e:
        print(f"Error connecting to the database: {e}")
        print("Please ensure PostgreSQL is running and connection details are correct.")
        print("Ensure environment variables are set: PGDATABASE, PGUSER, PGPASSWORD, PGHOST, PGPORT")
        return None
 
# --- Utility Functions ---
def execute_sql(conn, sql_statement, params=None):
    """Executes a given SQL statement."""
    try:
        with conn.cursor() as cur:
            cur.execute(sql_statement, params)
        conn.commit()
    except psycopg2.Error as e:
        print(f"Error executing SQL: {e}")
        if conn:
            conn.rollback()
        raise # Re-raise the exception to be handled by the caller
 
def create_timestamp_update_trigger_function(conn):
    """Creates or replaces a function to update a timestamp column to NOW()."""
    trigger_func_sql = """
    CREATE OR REPLACE FUNCTION update_modified_column()
    RETURNS TRIGGER AS $
    BEGIN
       NEW.updated_at = NOW();
       RETURN NEW;
     END;
    $ language 'plpgsql';
    """
    try:
        execute_sql(conn, trigger_func_sql)
        print("Timestamp update function 'update_modified_column' created/ensured.")
    except psycopg2.Error as e:
        print(f"Error creating timestamp update function: {e}")
        # Do not close connection here, let main handler do it
 
 
def apply_timestamp_update_trigger(conn, table_name):
    """Applies the timestamp update trigger to the specified table's updated_at column."""
    trigger_name = f"trigger_update_{table_name}_updated_at"
    apply_trigger_sql = sql.SQL("""
    DROP TRIGGER IF EXISTS {trigger_name} ON {table_name};
    CREATE TRIGGER {trigger_name}
    BEFORE UPDATE ON {table_name}
    FOR EACH ROW
    EXECUTE FUNCTION update_modified_column();
    """).format(
        trigger_name=sql.Identifier(trigger_name),
        table_name=sql.Identifier(table_name)
    )
    try:
        execute_sql(conn, apply_trigger_sql)
        print(f"Timestamp update trigger applied to table '{table_name}'.")
    except psycopg2.Error as e:
        print(f"Error applying trigger to {table_name}: {e}")
 
 
# --- Table Creation Functions ---
 
def create_companies_table(conn):
    sql_statement = """
    CREATE TABLE companies (
        company_id SERIAL PRIMARY KEY,
        name TEXT,
        domain TEXT,
        description TEXT,
        category TEXT,
        primary_location TEXT,
        website_url TEXT,
        logo_url TEXT,
        employee_range INTEGER,
        est_arr NUMERIC,
        foundation_date DATE,
        twitter_handle TEXT,
        linkedin_url TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    """
    execute_sql(conn, sql_statement)
    print("Table COMPANIES created/ensured.")
 
def create_people_table(conn):
    sql_statement = """
    CREATE TABLE people (
        person_id                 SERIAL PRIMARY KEY,
        company_id                INTEGER    REFERENCES companies(company_id) ON DELETE SET NULL,
        full_name                 TEXT,
        email                     TEXT UNIQUE,
        linkedin_profile_url      TEXT,
        twitter_profile_url       TEXT,
        instagram_profile_url     TEXT,
        tiktok_profile_url        TEXT,
        dashboard_username        TEXT UNIQUE,
        dashboard_password_hash   TEXT,
        attio_contact_id          UUID,
        role                      VARCHAR(255),
        email_verified            BOOLEAN DEFAULT FALSE,
        email_verified_at         TIMESTAMPTZ,
        onboarding_completed      BOOLEAN DEFAULT FALSE,
        is_banned                 BOOLEAN DEFAULT FALSE NOT NULL,
        banned_at                 TIMESTAMPTZ,
        ban_reason                TEXT,
        created_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        bio                       TEXT,
        website                   TEXT,
        location                  TEXT,
        timezone                  VARCHAR(100),
        profile_image_url         TEXT,
        profile_banner_url        TEXT,
        notification_settings     JSONB DEFAULT '{}'::jsonb,
        privacy_settings          JSONB DEFAULT '{}'::jsonb,
        stripe_customer_id        VARCHAR(255) UNIQUE
    );

    """
    execute_sql(conn, sql_statement)
    print("Table PEOPLE created/ensured.")
    apply_timestamp_update_trigger(conn, "people")
 
def create_client_profiles_table(conn):
    sql_statement = """
    CREATE TABLE client_profiles (
        client_profile_id         SERIAL PRIMARY KEY,
        person_id                 INTEGER NOT NULL UNIQUE REFERENCES people(person_id) ON DELETE CASCADE,
        plan_type                 VARCHAR(50) DEFAULT 'free' NOT NULL, -- 'free' or 'paid_basic' or 'paid_premium'

        -- UNIFIED MATCH TRACKING (for both free and paid users)
        weekly_match_allowance    INTEGER NOT NULL, -- 50 for free, 200 for paid
        current_weekly_matches    INTEGER DEFAULT 0,  -- Current week's quality match count (vetting_score >= 50)
        last_weekly_match_reset   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, -- When match count was last reset
        last_auto_discovery_reset TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, -- Kept for backward compatibility

        -- MATCH NOTIFICATION PREFERENCES
        match_notification_enabled BOOLEAN DEFAULT TRUE, -- Whether to send match notifications
        match_notification_threshold INTEGER DEFAULT 30, -- Number of matches to trigger notification
        last_match_notification_sent TIMESTAMPTZ, -- When last notification was sent

        -- SUBSCRIPTION TRACKING
        subscription_provider_id  VARCHAR(255), -- e.g., Stripe subscription ID
        subscription_status       VARCHAR(50),  -- e.g., 'active', 'canceled', 'past_due'
        subscription_ends_at      TIMESTAMPTZ,

        -- PERFORMANCE PACKAGE SUPPORT
        payment_model             VARCHAR(50) DEFAULT 'subscription' CHECK (payment_model IN ('subscription', 'performance_package')),
        performance_package_active BOOLEAN DEFAULT FALSE,
        package_details           JSONB DEFAULT NULL,

        created_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_client_profiles_person_id ON client_profiles (person_id);
    CREATE INDEX IF NOT EXISTS idx_client_profiles_plan_type ON client_profiles (plan_type);
    CREATE INDEX IF NOT EXISTS idx_client_profiles_payment_model ON client_profiles (payment_model);
    CREATE INDEX IF NOT EXISTS idx_client_profiles_performance_active ON client_profiles (performance_package_active) WHERE performance_package_active = TRUE;

    -- Add comments for clarity
    COMMENT ON COLUMN client_profiles.current_weekly_matches IS
        'Unified tracking for quality matches (vetting_score >= 50). Limit: 50/week for free, 200/week for paid_basic, and 500/week for paid_premium.';
    COMMENT ON COLUMN client_profiles.weekly_match_allowance IS
        'Weekly limit for quality matches. Set to 50 for free, 200 for paid_basic, and 500 for paid_premium.';
    COMMENT ON COLUMN client_profiles.payment_model IS
        'How this client pays: subscription (recurring via Stripe) OR performance_package (one-time for guaranteed placements). MUTUALLY EXCLUSIVE - cannot be both.';
    COMMENT ON COLUMN client_profiles.performance_package_active IS
        'Whether client currently has an active performance-based package';
    COMMENT ON COLUMN client_profiles.package_details IS
        'JSON structure storing performance package details: {"amount_paid": 100000, "currency": "usd", "placements_guaranteed": 5, "placements_delivered": 0, "counted_placement_ids": [], "start_date": "2025-01-15T00:00:00Z", "deadline": "2025-07-15T00:00:00Z", "refund_policy": "Full refund if guarantee not met", "stripe_payment_intent_id": "pi_xxxxx", "stripe_charge_id": "ch_xxxxx", "status": "active", "created_by_admin": 123, "notes": "Special requirements", "refund_eligibility": "none", "refund_amount_cents": 0, "history": []}';
    """
    execute_sql(conn, sql_statement)
    print("Table CLIENT_PROFILES created/ensured.")
    apply_timestamp_update_trigger(conn, "client_profiles")

def create_media_table(conn):
    sql_statement = """
    CREATE TABLE IF NOT EXISTS media (
        media_id                  SERIAL PRIMARY KEY,
        company_id                INTEGER REFERENCES companies(company_id) ON DELETE SET NULL,
 
        -- existing core fields
        name                      TEXT,
        title                     TEXT,
        rss_url                   TEXT, -- UNIQUE (enforced by idx_media_rss_url_unique) - primary identifier for deduplication
        rss_feed_url              TEXT,
        category                  TEXT,
        language                  VARCHAR(50),
        image_url                 TEXT,
        avg_downloads             INTEGER,
        contact_email             TEXT,
        fetched_episodes          BOOLEAN,
        description               TEXT,
        ai_description            TEXT,
        episode_summaries_compiled TEXT,
        embedding                 VECTOR(1536),
        created_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at                TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, -- NEW: Add updated_at
        last_fetched_at           TIMESTAMPTZ,
        latest_episode_date       DATE, -- This will be updated by enrichment
 
        -- new profile_data fields from EnrichedPodcastProfile
        source_api                TEXT,
        api_id                    TEXT UNIQUE, -- NEW: Make api_id unique for easier lookup
        website                   TEXT,
        podcast_spotify_id        TEXT,
        itunes_id                 TEXT,
        total_episodes            INTEGER,
        last_posted_at            TIMESTAMPTZ, -- This is likely redundant with latest_episode_date, consider removing one
        listen_score              REAL,
        listen_score_global_rank  INTEGER,
        audience_size             INTEGER,
        itunes_rating_average     REAL,
        itunes_rating_count       INTEGER,
        spotify_rating_average    REAL,
        spotify_rating_count      INTEGER,
        podcast_twitter_url       TEXT,
        podcast_linkedin_url      TEXT,
        podcast_instagram_url     TEXT,
        podcast_facebook_url      TEXT,
        podcast_youtube_url       TEXT,
        podcast_tiktok_url        TEXT,
        podcast_other_social_url  TEXT,
        
        -- NEW ENRICHMENT FIELDS
        host_names                TEXT[], -- List of strings
        rss_owner_name            TEXT,
        rss_owner_email           TEXT,
        rss_explicit              BOOLEAN,
        rss_categories            TEXT[], -- List of strings
        twitter_followers         INTEGER,
        twitter_following         INTEGER,
        is_twitter_verified       BOOLEAN,
        linkedin_connections      INTEGER, -- Can be followers or connections
        instagram_followers       INTEGER,
        tiktok_followers          INTEGER,
        facebook_likes            INTEGER,
        youtube_subscribers       INTEGER,
        publishing_frequency_days REAL,
        last_enriched_timestamp   TIMESTAMPTZ, -- When was this record last enriched
        
        -- NEW: Total Reach - Combined audience and social followers
        total_reach               INTEGER, -- Sum of audience_size + all social media followers
        -- NEW: Data Provenance & Confidence Fields
        website_source            TEXT, -- e.g., 'api_listennotes', 'llm_discovery', 'manual'
        website_confidence        NUMERIC(3, 2), -- e.g., 1.00 for manual, 0.90 for API, 0.60 for LLM
        contact_email_source      TEXT,
        contact_email_confidence  NUMERIC(3, 2),
        host_names_source         TEXT,
        host_names_confidence     NUMERIC(3, 2),
        host_enrichment_attempts INTEGER DEFAULT 0,
        -- (Add more source/confidence pairs for other volatile fields like social URLs if needed)

        -- NEW: Manual Override Tracking
        last_manual_update_ts     TIMESTAMPTZ,

        -- NEW: Selective Enrichment Tracking
        social_stats_last_fetched_at TIMESTAMPTZ,

        -- NEW: Granular Quality Score Metrics
        quality_score             NUMERIC,     -- The final, weighted score
        quality_score_recency     NUMERIC,     -- Component score for recency
        quality_score_frequency   NUMERIC,     -- Component score for frequency
        quality_score_audience    NUMERIC,     -- Component score for audience metrics
        quality_score_social      NUMERIC,     -- Component score for social presence
        quality_score_last_calculated TIMESTAMPTZ, -- When the score was last calculated

        -- NEW: Quality Aggregate Metrics (Phase 2)
        average_guest_caliber     NUMERIC(5,2) CHECK (average_guest_caliber >= 0 AND average_guest_caliber <= 100),
        average_professionalism   NUMERIC(5,2) CHECK (average_professionalism >= 0 AND average_professionalism <= 100),
        content_depth             VARCHAR(20) CHECK (content_depth IN ('high', 'medium', 'low')),
        quality_sample_size       INTEGER CHECK (quality_sample_size >= 0),

        -- NEW FIELDS FOR ENRICHMENT SUPPORT
        first_episode_date        DATE,         -- When the podcast first published an episode
        
        -- NEW: Host name confidence tracking
        host_names_discovery_sources JSONB DEFAULT '[]'::jsonb, -- JSON array of sources where host names were discovered
        host_names_discovery_confidence JSONB DEFAULT '{}'::jsonb, -- JSON object mapping each host name to its confidence score
        host_names_last_verified TIMESTAMPTZ, -- Timestamp of last host name verification check

        -- NEW: Paid-to-play tracking
        is_paid_to_play BOOLEAN DEFAULT FALSE, -- Indicates whether this podcast requires payment for guest appearances
        -- Audit trail fields
        imported_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id)
    );
    COMMENT ON COLUMN media.host_enrichment_attempts IS
                'Number of times host name enrichment has been attempted. Max 2 attempts to prevent infinite loops.';
    COMMENT ON COLUMN media.is_paid_to_play IS
                'Indicates whether this podcast requires payment for guest appearances (paid-to-play model). NOTE: This is NOT related to placement "paid" status which means we paid to appear.';
    CREATE INDEX IF NOT EXISTS idx_media_company_id           ON media (company_id);
    CREATE INDEX IF NOT EXISTS idx_media_embedding_hnsw       ON media USING hnsw (embedding vector_cosine_ops);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_media_api_id        ON media (api_id);
    -- UNIQUE CONSTRAINT ON RSS URL to prevent duplicate podcasts
    CREATE UNIQUE INDEX IF NOT EXISTS idx_media_rss_url_unique ON media (rss_url) WHERE rss_url IS NOT NULL AND rss_url != '';
    -- NEW INDEXES
    CREATE INDEX IF NOT EXISTS idx_media_last_enriched_ts     ON media (last_enriched_timestamp);
    CREATE INDEX IF NOT EXISTS idx_media_social_stats_fetched ON media (social_stats_last_fetched_at);
    CREATE INDEX IF NOT EXISTS idx_media_host_names_last_verified ON media (host_names_last_verified);
    CREATE INDEX IF NOT EXISTS idx_media_host_enrichment_attempts
    ON media(host_enrichment_attempts)
    WHERE host_enrichment_attempts < 2;
    CREATE INDEX IF NOT EXISTS idx_media_is_paid_to_play
    ON media(is_paid_to_play)
    WHERE is_paid_to_play = TRUE;
    -- NEW: Quality aggregate indexes (Phase 2)
    CREATE INDEX IF NOT EXISTS idx_media_average_guest_caliber
    ON media(average_guest_caliber) WHERE average_guest_caliber IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_media_average_professionalism
    ON media(average_professionalism) WHERE average_professionalism IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_media_content_depth
    ON media(content_depth) WHERE content_depth IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_media_quality_aggregates
    ON media(average_guest_caliber, average_professionalism, content_depth)
    WHERE average_guest_caliber IS NOT NULL OR average_professionalism IS NOT NULL;
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_media_imported_by ON media (imported_by);
    CREATE INDEX IF NOT EXISTS idx_media_updated_by ON media (updated_by);
    COMMENT ON COLUMN media.imported_by IS 'Person ID who imported/created this media record (for audit trail)';
    COMMENT ON COLUMN media.updated_by IS 'Person ID who last updated this media record (for audit trail)';
    COMMENT ON COLUMN media.average_guest_caliber IS 'Average guest caliber score across analyzed episodes (0-100)';
    COMMENT ON COLUMN media.average_professionalism IS 'Average host professionalism score across analyzed episodes (0-100)';
    COMMENT ON COLUMN media.content_depth IS 'Content depth tier based on average guest caliber: high (>=75), medium (50-74), low (<50)';
    COMMENT ON COLUMN media.quality_sample_size IS 'Number of episodes used to calculate quality aggregates';
    """
    execute_sql(conn, sql_statement)
    print("Table MEDIA created/ensured with extended provenance and quality score columns.")
    apply_timestamp_update_trigger(conn, "media") # NEW: Apply trigger to media table
 
 
def create_media_people_table(conn):
    sql_statement = """
    CREATE TABLE media_people (
        media_id INTEGER REFERENCES media(media_id) ON DELETE CASCADE,
        person_id INTEGER REFERENCES people(person_id) ON DELETE CASCADE,
        show_role VARCHAR(255),
        host_confirmed BOOLEAN,
        linked_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (media_id, person_id)
    );
    """
    execute_sql(conn, sql_statement)
    print("Table MEDIA_PEOPLE created/ensured.")
 
def create_campaigns_table(conn):
    sql_statement = """
    CREATE TABLE IF NOT EXISTS campaigns (
        campaign_id UUID PRIMARY KEY,
        person_id INTEGER REFERENCES people(person_id) ON DELETE RESTRICT,
        attio_client_id UUID,
        campaign_name TEXT,
        campaign_type TEXT,
        campaign_bio TEXT,
        campaign_angles TEXT,
        campaign_keywords TEXT[],
        discovered_keywords TEXT[],
        questionnaire_keywords TEXT[] NULL,
        gdoc_keywords TEXT[] NULL,
        compiled_social_posts TEXT,
        podcast_transcript_content TEXT,  -- Changed from podcast_transcript_link to store full content
        compiled_articles_content TEXT,   -- Changed from compiled_articles_link to store full content
        mock_interview_transcript TEXT,
        embedding VECTOR(1536),
        start_date DATE,
        end_date DATE,
        goal_note TEXT,
        media_kit_content TEXT,  -- Changed from media_kit_url to store full content
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        instantly_campaign_id TEXT,
        questionnaire_responses JSONB,
        ideal_podcast_description TEXT,  -- *** NEW FIELD ***
        -- *** AUTO-DISCOVERY FIELDS ***
        auto_discovery_enabled BOOLEAN DEFAULT TRUE,
        auto_discovery_last_run TIMESTAMPTZ,
        auto_discovery_status VARCHAR(50) DEFAULT 'pending',
        -- *** RELIABILITY FIELDS FROM MIGRATION ***
        auto_discovery_last_heartbeat TIMESTAMPTZ,
        auto_discovery_progress JSONB DEFAULT '{}',
        auto_discovery_error TEXT,
        -- Nylas fields (DEPRECATED - Use campaign_email_accounts table instead)
        nylas_grant_id VARCHAR(255),  -- DEPRECATED: Replaced by campaign_email_accounts.nylas_grant_id
        email_account VARCHAR(255),   -- DEPRECATED: Replaced by campaign_email_accounts.email_address
        email_provider VARCHAR(50) DEFAULT 'instantly',  -- DEPRECATED: Replaced by campaign_email_accounts.email_provider
        -- Smart Send fields
        smart_send_enabled BOOLEAN DEFAULT FALSE,
        smart_send_days INTEGER[],
        smart_send_start_time TIME,
        smart_send_end_time TIME,
        -- Audit trail fields
        created_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id)
    );
    CREATE INDEX IF NOT EXISTS idx_campaigns_person_id ON CAMPAIGNS (person_id);
    CREATE INDEX IF NOT EXISTS idx_campaigns_embedding_hnsw ON CAMPAIGNS USING hnsw (embedding vector_cosine_ops);
    -- AUTO-DISCOVERY INDEXES
    CREATE INDEX IF NOT EXISTS idx_campaigns_auto_discovery
        ON campaigns(auto_discovery_enabled, auto_discovery_status)
        WHERE auto_discovery_enabled = TRUE;
    CREATE INDEX IF NOT EXISTS idx_campaigns_ready_for_discovery
        ON campaigns(ideal_podcast_description, auto_discovery_enabled)
        WHERE ideal_podcast_description IS NOT NULL
        AND ideal_podcast_description != ''
        AND auto_discovery_enabled = TRUE;
    -- RELIABILITY INDEX
    CREATE INDEX IF NOT EXISTS idx_campaigns_auto_discovery_status_heartbeat
        ON campaigns(auto_discovery_status, auto_discovery_last_heartbeat)
        WHERE auto_discovery_status = 'running';
    -- SMART SEND INDEX
    CREATE INDEX IF NOT EXISTS idx_campaigns_smart_send_enabled
        ON public.campaigns (smart_send_enabled) WHERE smart_send_enabled = TRUE;
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_campaigns_created_by ON campaigns (created_by);
    CREATE INDEX IF NOT EXISTS idx_campaigns_updated_by ON campaigns (updated_by);
    COMMENT ON COLUMN campaigns.created_by IS 'Person ID who created this campaign (for audit trail)';
    COMMENT ON COLUMN campaigns.updated_by IS 'Person ID who last updated this campaign (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table CAMPAIGNS created/ensured.")
 
def create_episodes_table(conn):
    sql_statement = """
    CREATE TABLE episodes (
        episode_id SERIAL PRIMARY KEY,
        media_id INTEGER REFERENCES media(media_id) ON DELETE CASCADE,
        title TEXT,
        publish_date DATE,
        duration_sec INTEGER,
        episode_summary TEXT,
        ai_episode_summary TEXT,
        episode_url TEXT,
        direct_audio_url TEXT,
        transcript TEXT,
        embedding VECTOR(1536),
        transcribe BOOLEAN,
        downloaded BOOLEAN,
        guest_names TEXT,
        guest_contacts JSONB DEFAULT '[]'::jsonb,
        guest_enrichment_attempts INTEGER DEFAULT 0,
        guest_enrichment_status VARCHAR(50) DEFAULT 'pending',
        guest_enrichment_last_attempt TIMESTAMPTZ,
        guest_enrichment_error TEXT,
        host_names TEXT[],
        source_api TEXT,
        api_episode_id TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        -- NEW FIELDS FOR EPISODE ANALYSIS
        episode_themes TEXT[],
        episode_keywords TEXT[],
        ai_analysis_done BOOLEAN DEFAULT FALSE,

        -- NEW: Quality scoring fields (Phase 1)
        guest_caliber_score INTEGER CHECK (guest_caliber_score >= 0 AND guest_caliber_score <= 100),
        guest_caliber_rationale TEXT,
        host_professionalism_score INTEGER CHECK (host_professionalism_score >= 0 AND host_professionalism_score <= 100),
        host_professionalism_rationale TEXT,

        -- NEW: Failed URL tracking and batch transcription
        audio_url_status VARCHAR(50) DEFAULT 'available'
            CHECK (audio_url_status IN ('available', 'failed_404', 'failed_temp', 'expired', 'refreshed')),
        audio_url_last_checked TIMESTAMPTZ,
        audio_url_failure_count INTEGER DEFAULT 0,
        audio_url_last_error TEXT,
        transcription_batch_id UUID,
        transcription_batch_position INTEGER,

        -- NEW: Chunked embeddings tracking fields
        has_chunked_embeddings BOOLEAN DEFAULT FALSE,
        embedding_chunks_count INTEGER DEFAULT 0,
        embedding_last_updated TIMESTAMPTZ
    );
    CREATE INDEX IF NOT EXISTS idx_episodes_media_id ON episodes (media_id);
    CREATE INDEX IF NOT EXISTS idx_episodes_embedding_hnsw ON episodes USING hnsw (embedding vector_cosine_ops);
    CREATE INDEX IF NOT EXISTS idx_episodes_audio_url_status ON episodes (audio_url_status);
    CREATE INDEX IF NOT EXISTS idx_episodes_audio_url_last_checked ON episodes (audio_url_last_checked);
    CREATE INDEX IF NOT EXISTS idx_episodes_transcription_batch_id ON episodes (transcription_batch_id);
    CREATE INDEX IF NOT EXISTS idx_episodes_guest_enrichment_status ON episodes(guest_enrichment_status) WHERE guest_enrichment_status IN ('pending', 'in_progress');
    CREATE INDEX IF NOT EXISTS idx_episodes_guest_enrichment_attempts ON episodes(guest_enrichment_attempts) WHERE guest_enrichment_attempts < 2;
    -- NEW: Index for finding episodes needing embeddings (basic)
    CREATE INDEX IF NOT EXISTS idx_episodes_needs_embeddings
        ON episodes(has_chunked_embeddings)
        WHERE has_chunked_embeddings = FALSE
        AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL);
    -- OPTIMIZED: Composite index for fast embedding generation query (2025-10-26)
    -- This index dramatically speeds up the query in media_processing.py that finds
    -- episodes needing embeddings. Sorted by publish_date DESC for efficient LIMIT queries.
    CREATE INDEX IF NOT EXISTS idx_episodes_embedding_generation
        ON episodes(has_chunked_embeddings, publish_date DESC)
        WHERE has_chunked_embeddings = FALSE;

    -- NEW: Quality score indexes (Phase 1)
    CREATE INDEX IF NOT EXISTS idx_episodes_guest_caliber_score
        ON episodes(guest_caliber_score) WHERE guest_caliber_score IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_episodes_host_professionalism_score
        ON episodes(host_professionalism_score) WHERE host_professionalism_score IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_episodes_quality_scores
        ON episodes(media_id, guest_caliber_score, host_professionalism_score)
        WHERE guest_caliber_score IS NOT NULL OR host_professionalism_score IS NOT NULL;

    -- Add comments for new columns
    COMMENT ON COLUMN episodes.has_chunked_embeddings IS
        'Whether this episode has chunked embeddings in episode_embeddings table';
    COMMENT ON COLUMN episodes.embedding_chunks_count IS
        'Number of embedding chunks for this episode';
    COMMENT ON COLUMN episodes.embedding_last_updated IS
        'When embeddings were last generated or updated';
    """
    execute_sql(conn, sql_statement)
    print("Table EPISODES created/ensured.")
    apply_timestamp_update_trigger(conn, "episodes")

def create_episode_embeddings_table(conn):
    """Create the episode_embeddings table for storing chunked episode embeddings."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS episode_embeddings (
        embedding_id SERIAL PRIMARY KEY,
        episode_id INTEGER NOT NULL REFERENCES episodes(episode_id) ON DELETE CASCADE,
        chunk_index INTEGER NOT NULL DEFAULT 0, -- 0-based index of chunk within episode
        chunk_text TEXT NOT NULL, -- The text that was embedded
        chunk_tokens INTEGER, -- Number of tokens in this chunk
        embedding VECTOR(1536) NOT NULL, -- The embedding vector
        embedding_model VARCHAR(100) DEFAULT 'text-embedding-3-small', -- Model used (default: text-embedding-3-small)
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

        -- Ensure unique chunks per episode
        UNIQUE(episode_id, chunk_index)
    );

    -- Create indexes for efficient querying
    CREATE INDEX IF NOT EXISTS idx_episode_embeddings_episode_id
        ON episode_embeddings(episode_id);

    CREATE INDEX IF NOT EXISTS idx_episode_embeddings_chunk_index
        ON episode_embeddings(episode_id, chunk_index);

    -- Create HNSW index for vector similarity search
    CREATE INDEX IF NOT EXISTS idx_episode_embeddings_vector_hnsw
        ON episode_embeddings USING hnsw (embedding vector_cosine_ops);

    -- Add comments explaining the table
    COMMENT ON TABLE episode_embeddings IS
        'Stores chunked embeddings for episodes to enable semantic search without truncation';

    COMMENT ON COLUMN episode_embeddings.chunk_index IS
        'Sequential index of chunk within episode, starting from 0';

    COMMENT ON COLUMN episode_embeddings.chunk_text IS
        'The actual text content that was embedded in this chunk';

    COMMENT ON COLUMN episode_embeddings.chunk_tokens IS
        'Token count for this chunk, useful for managing API limits';
    """
    execute_sql(conn, sql_statement)
    print("Table EPISODE_EMBEDDINGS created/ensured.")
    apply_timestamp_update_trigger(conn, "episode_embeddings")

def create_transcription_jobs_table(conn):
    """Create the transcription_jobs table for tracking Google Cloud Run transcription jobs."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS transcription_jobs (
        job_id SERIAL PRIMARY KEY,
        episode_id INTEGER NOT NULL REFERENCES episodes(episode_id) ON DELETE CASCADE,
        status VARCHAR(20) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        started_at TIMESTAMPTZ,
        completed_at TIMESTAMPTZ,
        error_message TEXT,
        retry_count INTEGER NOT NULL DEFAULT 0
            CHECK (retry_count >= 0),
        cloud_run_instance_id VARCHAR(100)
    );

    -- Create indexes for efficient job queue queries
    CREATE INDEX IF NOT EXISTS idx_transcription_jobs_status
        ON transcription_jobs(status);

    CREATE INDEX IF NOT EXISTS idx_transcription_jobs_episode_id
        ON transcription_jobs(episode_id);

    CREATE INDEX IF NOT EXISTS idx_transcription_jobs_created_at
        ON transcription_jobs(created_at DESC);

    -- Composite index for Cloud Run job polling (status='pending' ORDER BY created_at)
    CREATE INDEX IF NOT EXISTS idx_transcription_jobs_status_created
        ON transcription_jobs(status, created_at DESC);

    -- Add comments explaining the table
    COMMENT ON TABLE transcription_jobs IS
        'Tracks transcription jobs processed by Google Cloud Run microservice';

    COMMENT ON COLUMN transcription_jobs.status IS
        'Job status: pending (queued), processing (in progress), completed (success), failed (error)';

    COMMENT ON COLUMN transcription_jobs.retry_count IS
        'Number of retry attempts for failed jobs';

    COMMENT ON COLUMN transcription_jobs.cloud_run_instance_id IS
        'Google Cloud Run instance ID that processed this job';
    """
    execute_sql(conn, sql_statement)
    print("Table TRANSCRIPTION_JOBS created/ensured.")

# In schema_creation_extended.py
def create_match_suggestions(conn):
    sql_statement = """
    CREATE TABLE IF NOT EXISTS match_suggestions (
        match_id SERIAL PRIMARY KEY,
        campaign_id UUID REFERENCES campaigns(campaign_id),
        media_id INTEGER REFERENCES media(media_id),
        match_score NUMERIC,
        matched_keywords TEXT[],
        ai_reasoning TEXT,
        client_approved BOOLEAN DEFAULT FALSE,
        approved_at TIMESTAMPTZ,
        status VARCHAR(50) DEFAULT 'pending',
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        best_matching_episode_id INTEGER REFERENCES episodes(episode_id) ON DELETE SET NULL,
        -- *** NEW VETTING FIELDS ***
        vetting_score NUMERIC,
        vetting_reasoning TEXT,
        vetting_checklist JSONB,
        last_vetted_at TIMESTAMPTZ,
        -- *** NEW CLIENT TRACKING FIELD ***
        created_by_client BOOLEAN DEFAULT FALSE,  -- Track if match was created by client discovery
        -- *** EMAIL VERIFICATION FIELD ***
        verified_recipient_emails TEXT,  -- Comma-separated, quality-sorted verified emails from Checkpoint #2
        -- Audit trail fields
        created_by INTEGER REFERENCES people(person_id),
        approved_by INTEGER REFERENCES people(person_id),
        rejected_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id)
    );
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_campaign_id ON match_suggestions (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_media_id ON match_suggestions (media_id);
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_best_episode_id ON match_suggestions (best_matching_episode_id);
    -- NEW: Client match tracking indexes
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_created_by_client
        ON match_suggestions(created_by_client)
        WHERE created_by_client = TRUE;
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_client_created_at
        ON match_suggestions(created_at, created_by_client)
        WHERE created_by_client = TRUE;
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_created_by ON match_suggestions (created_by);
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_approved_by ON match_suggestions (approved_by);
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_rejected_by ON match_suggestions (rejected_by);
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_updated_by ON match_suggestions (updated_by);
    -- Email verification index
    CREATE INDEX IF NOT EXISTS idx_match_suggestions_verified_emails ON match_suggestions (verified_recipient_emails) WHERE verified_recipient_emails IS NOT NULL;
    COMMENT ON COLUMN match_suggestions.created_by IS 'Person ID who created this match suggestion (for audit trail)';
    COMMENT ON COLUMN match_suggestions.approved_by IS 'Person ID who approved this match suggestion (for audit trail)';
    COMMENT ON COLUMN match_suggestions.rejected_by IS 'Person ID who rejected this match suggestion (for audit trail)';
    COMMENT ON COLUMN match_suggestions.updated_by IS 'Person ID who last updated this match suggestion (for audit trail)';
    COMMENT ON COLUMN match_suggestions.verified_recipient_emails IS 'Comma-separated list of verified deliverable emails, quality-sorted (best first). Populated by Checkpoint #2 during vetting. Legacy matches (created before EMAIL_VERIFICATION_ROLLOUT_DATE) may be NULL and fallback to media.contact_email. Format: "host1@podcast.com, host2@podcast.com"';
    """
    execute_sql(conn, sql_statement)
    print("Table MATCH_SUGGESTIONS created/ensured.")
    
    # Create match tracking functions and triggers
    create_match_tracking_functions_and_triggers(conn)
 
def create_match_tracking_functions_and_triggers(conn):
    """Create functions and triggers for unified match tracking system"""
    
    # Create the increment function
    increment_function_sql = """
    CREATE OR REPLACE FUNCTION increment_quality_match_counter()
    RETURNS TRIGGER AS $$
    DECLARE
        v_person_id INTEGER;
        v_plan_type TEXT;
        v_current_matches INTEGER;
        v_weekly_limit INTEGER;
    BEGIN
        -- Only count quality matches (score >= 50)
        IF NEW.vetting_score < 50 THEN
            RETURN NEW;
        END IF;
        
        -- Get user details
        SELECT c.person_id, cp.plan_type, cp.current_weekly_matches, cp.weekly_match_allowance
        INTO v_person_id, v_plan_type, v_current_matches, v_weekly_limit
        FROM campaigns c
        LEFT JOIN client_profiles cp ON c.person_id = cp.person_id
        WHERE c.campaign_id = NEW.campaign_id;
        
        IF v_person_id IS NULL THEN
            RETURN NEW;
        END IF;
        
        -- Check if limit would be exceeded (log only, don't block)
        IF v_weekly_limit IS NOT NULL AND v_current_matches >= v_weekly_limit THEN
            RAISE NOTICE 'User % has reached weekly match limit of %', v_person_id, v_weekly_limit;
        END IF;
        
        -- Increment counter for BOTH free and paid users
        UPDATE client_profiles
        SET current_weekly_matches = COALESCE(current_weekly_matches, 0) + 1,
            updated_at = NOW()
        WHERE person_id = v_person_id;
        
        RAISE NOTICE 'User % (%) match count incremented', v_person_id, v_plan_type;
        
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """
    execute_sql(conn, increment_function_sql)
    print("Function increment_quality_match_counter created/updated.")
    
    # Create the trigger on match_suggestions
    trigger_sql = """
    DROP TRIGGER IF EXISTS quality_match_counter ON match_suggestions;
    CREATE TRIGGER quality_match_counter
    AFTER INSERT ON match_suggestions
    FOR EACH ROW
    EXECUTE FUNCTION increment_quality_match_counter();
    """
    execute_sql(conn, trigger_sql)
    print("Trigger quality_match_counter created on match_suggestions.")
    
    # Create the weekly reset function (runs daily to reset any profile after 7 days)
    reset_function_sql = """
    CREATE OR REPLACE FUNCTION reset_all_weekly_counts()
    RETURNS TABLE(
        person_id INTEGER,
        plan_type VARCHAR,
        prev_weekly_matches INTEGER,
        prev_auto_discovery INTEGER,
        weekly_limit INTEGER
    ) AS $$
    BEGIN
        RETURN QUERY
        UPDATE client_profiles cp
        SET
            current_weekly_matches = 0,
            last_weekly_match_reset = NOW(),
            last_auto_discovery_reset = NOW(),
            updated_at = NOW()
        WHERE
            -- Reset if it's been 7 days or more since last reset
            (last_weekly_match_reset IS NULL
             OR last_weekly_match_reset <= NOW() - INTERVAL '7 days')
        RETURNING
            cp.person_id,
            cp.plan_type,
            cp.current_weekly_matches as prev_weekly_matches,
            0 as prev_auto_discovery,  -- Return 0 since auto_discovery_matches_this_week column no longer exists
            cp.weekly_match_allowance as weekly_limit;
    END;
    $$ LANGUAGE plpgsql;
    """
    execute_sql(conn, reset_function_sql)
    print("Function reset_all_weekly_counts created/updated.")
    
    # Create helper function to check if user can create matches
    helper_function_sql = """
    CREATE OR REPLACE FUNCTION can_create_quality_matches(
        p_person_id INTEGER,
        p_matches_to_create INTEGER DEFAULT 1
    ) RETURNS BOOLEAN AS $$
    DECLARE
        v_current_matches INTEGER;
        v_weekly_limit INTEGER;
        v_plan_type VARCHAR;
    BEGIN
        SELECT current_weekly_matches, weekly_match_allowance, plan_type
        INTO v_current_matches, v_weekly_limit, v_plan_type
        FROM client_profiles
        WHERE person_id = p_person_id;
        
        -- No profile = no limits (admin users)
        IF NOT FOUND THEN
            RETURN TRUE;
        END IF;
        
        -- Check against limit
        IF v_weekly_limit IS NULL THEN
            RETURN TRUE;  -- No limit set
        END IF;
        
        RETURN (v_current_matches + p_matches_to_create) <= v_weekly_limit;
    END;
    $$ LANGUAGE plpgsql;
    """
    execute_sql(conn, helper_function_sql)
    print("Function can_create_quality_matches created/updated.")
    
    # Create function to check limit before insert
    check_limit_function_sql = """
    CREATE OR REPLACE FUNCTION check_match_limit_before_insert(
        p_campaign_id UUID,
        p_vetting_score NUMERIC
    ) RETURNS BOOLEAN AS $$
    DECLARE
        v_person_id INTEGER;
        v_plan_type TEXT;
        v_current_matches INTEGER;
        v_weekly_limit INTEGER;
    BEGIN
        -- Only check for quality matches
        IF p_vetting_score < 50 THEN
            RETURN TRUE; -- Allow low-score matches
        END IF;
        
        -- Get user details
        SELECT c.person_id, cp.plan_type, cp.current_weekly_matches, cp.weekly_match_allowance
        INTO v_person_id, v_plan_type, v_current_matches, v_weekly_limit
        FROM campaigns c
        JOIN client_profiles cp ON c.person_id = cp.person_id
        WHERE c.campaign_id = p_campaign_id;
        
        -- No profile = admin/unlimited
        IF NOT FOUND THEN
            RETURN TRUE;
        END IF;
        
        -- Check limits
        IF v_weekly_limit IS NOT NULL AND v_current_matches >= v_weekly_limit THEN
            RAISE NOTICE 'User % has reached weekly limit of % matches', v_person_id, v_weekly_limit;
            RETURN FALSE;
        END IF;
        
        RETURN TRUE;
    END;
    $$ LANGUAGE plpgsql;
    """
    execute_sql(conn, check_limit_function_sql)
    print("Function check_match_limit_before_insert created/updated.")

def create_pitch_templates_table(conn):
    sql_statement = """
    CREATE TABLE pitch_templates (
        template_id TEXT PRIMARY KEY,
        media_type VARCHAR(100),
        template_type VARCHAR(50),
        target_media_type VARCHAR(100),
        language_code VARCHAR(10),
        tone VARCHAR(100),
        prompt_body TEXT,
        created_by INTEGER REFERENCES people(person_id),
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_pitch_templates_created_by ON pitch_templates (created_by);
    COMMENT ON COLUMN pitch_templates.template_type IS 'Defines the purpose of the template (e.g., AI Prompt, Pitch Template)';
    COMMENT ON COLUMN pitch_templates.created_by IS 'Person ID who created this pitch template (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table PITCH_TEMPLATES created/ensured.")
 
def create_pitch_generations_table(conn):
    sql_statement = """
    CREATE TABLE pitch_generations (
        pitch_gen_id SERIAL PRIMARY KEY,
        campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
        media_id INTEGER REFERENCES media(media_id) ON DELETE RESTRICT,
        template_id TEXT REFERENCES pitch_templates(template_id) ON DELETE RESTRICT,
        draft_text TEXT,
        ai_model_used TEXT,
        pitch_topic TEXT,
        temperature NUMERIC,
        generated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        reviewer_id TEXT,
        reviewed_at TIMESTAMPTZ,
        final_text TEXT,
        send_ready_bool BOOLEAN,
        generation_status VARCHAR(100),
        follow_up_delay_days INTEGER DEFAULT NULL,
        -- Audit trail fields
        generated_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id)
    );
    CREATE INDEX IF NOT EXISTS idx_pitch_generations_campaign_id ON pitch_generations (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_pitch_generations_media_id ON pitch_generations (media_id);
    CREATE INDEX IF NOT EXISTS idx_pitch_generations_template_id ON pitch_generations (template_id);
    CREATE INDEX IF NOT EXISTS idx_pitch_generations_generated_by ON pitch_generations (generated_by);
    CREATE INDEX IF NOT EXISTS idx_pitch_generations_updated_by ON pitch_generations (updated_by);
    COMMENT ON COLUMN public.pitch_generations.follow_up_delay_days IS 'The number of days to wait after the previous pitch is sent before this follow-up should be scheduled.';
    COMMENT ON COLUMN public.pitch_generations.generated_by IS 'Person ID who triggered the pitch generation (for audit trail)';
    COMMENT ON COLUMN public.pitch_generations.updated_by IS 'Person ID who last updated the pitch generation (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table PITCH_GENERATIONS created/ensured.")
 
def create_placements_table(conn): # Renamed from BOOKINGS
    sql_statement = """
    CREATE TABLE placements (
        placement_id SERIAL PRIMARY KEY,
        campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
        media_id INTEGER REFERENCES media(media_id) ON DELETE RESTRICT,
        pitch_id INTEGER REFERENCES pitches(pitch_id) ON DELETE SET NULL,
        current_status VARCHAR(100),
        status_ts TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        meeting_date TIMESTAMPTZ,
        call_date TIMESTAMPTZ,
        outreach_topic TEXT,
        recording_date TIMESTAMPTZ,
        go_live_date TIMESTAMPTZ,
        follow_up_date TIMESTAMPTZ,
        episode_link TEXT,
        notes TEXT,
        system_messages JSONB DEFAULT '[]'::jsonb,
        email_thread JSONB DEFAULT '[]'::jsonb,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        -- Audit trail fields
        created_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id)
    );
    CREATE INDEX IF NOT EXISTS idx_placements_campaign_id ON placements (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_placements_media_id ON placements (media_id);
    CREATE INDEX IF NOT EXISTS idx_placements_pitch_id ON placements (pitch_id);
    CREATE INDEX IF NOT EXISTS idx_placements_email_thread ON placements USING gin (email_thread);
    CREATE INDEX IF NOT EXISTS idx_placements_system_messages ON placements USING gin (system_messages);
    CREATE INDEX IF NOT EXISTS idx_placements_follow_up_date ON placements (follow_up_date) WHERE follow_up_date IS NOT NULL;
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_placements_created_by ON placements (created_by);
    CREATE INDEX IF NOT EXISTS idx_placements_updated_by ON placements (updated_by);
    COMMENT ON COLUMN placements.meeting_date IS
    'Pre-interview or prep call date and time with timezone. Used for scheduling initial discussions before recording.';
    COMMENT ON COLUMN placements.call_date IS
    'Separate call date and time if needed (different from meeting_date). Useful for follow-up calls or additional discussions.';
    COMMENT ON COLUMN placements.recording_date IS
    'Actual podcast recording date and time with timezone. Critical for scheduling the main interview.';
    COMMENT ON COLUMN placements.go_live_date IS
    'Episode publication date and time with timezone. When the recorded episode will be publicly available.';
    COMMENT ON COLUMN placements.follow_up_date IS
    'Scheduled date and time for follow-up contact after initial placement discussion. Used to track when to check in with podcast host about recording status, episode publication, or other updates.';
    COMMENT ON COLUMN placements.notes IS
    'User-editable notes field for adding context or information about the placement. For system-generated messages, use system_messages field.';
    COMMENT ON COLUMN placements.system_messages IS
    'System-generated activity log stored as JSONB array. Each element contains: timestamp, event, message, source. This is read-only for users and separate from user notes.';
    COMMENT ON COLUMN placements.email_thread IS
    'Stores the full email conversation thread as JSONB array. Each element contains:
    timestamp, direction (sent/received), from, to, subject, body_text, body_html, message_id, instantly_data';
    COMMENT ON COLUMN placements.created_by IS 'Person ID who created this placement (for audit trail)';
    COMMENT ON COLUMN placements.updated_by IS 'Person ID who last updated this placement (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table PLACEMENTS created/ensured.")
 
def create_pitches_table(conn):
    sql_statement = """
    CREATE TABLE pitches (
        pitch_id SERIAL PRIMARY KEY,
        campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
        media_id INTEGER REFERENCES media(media_id) ON DELETE RESTRICT,
        attempt_no INTEGER,
        match_score NUMERIC,
        matched_keywords TEXT[],
        score_evaluated_at TIMESTAMPTZ,
        outreach_type VARCHAR(100),
        recipient_email TEXT,
        subject_line TEXT,
        body_snippet TEXT,
        send_ts TIMESTAMPTZ,
        reply_bool BOOLEAN,
        reply_ts TIMESTAMPTZ,
        instantly_lead_id TEXT, -- New column for Instantly Lead ID
        pitch_gen_id INTEGER REFERENCES pitch_generations(pitch_gen_id) ON DELETE SET NULL,
        placement_id INTEGER REFERENCES placements(placement_id) ON DELETE SET NULL, -- Renamed from booking_id
        pitch_state VARCHAR(100),
        client_approval_status VARCHAR(100),
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        -- Audit trail fields
        created_by INTEGER REFERENCES people(person_id),
        updated_by INTEGER REFERENCES people(person_id),
        -- Nylas fields
        nylas_message_id VARCHAR(255),
        nylas_thread_id VARCHAR(255),
        nylas_draft_id VARCHAR(255),
        email_provider VARCHAR(50) DEFAULT 'nylas',
        opened_ts TIMESTAMPTZ,
        clicked_ts TIMESTAMPTZ,
        bounce_type VARCHAR(50),
        bounce_reason TEXT,
        bounced_ts TIMESTAMPTZ,
        -- Enhanced tracking fields from implementation plan
        tracking_label VARCHAR(255),
        open_count INTEGER DEFAULT 0,
        click_count INTEGER DEFAULT 0,
        scheduled_send_at TIMESTAMPTZ,
        send_status VARCHAR(50) DEFAULT 'pending',
        sequence_status VARCHAR(50) DEFAULT 'active',
        -- Retry mechanism fields
        retry_count INTEGER DEFAULT 0,
        last_retry_at TIMESTAMPTZ,
        -- Multi-recipient thread tracking
        additional_threads JSONB DEFAULT '[]'::jsonb
    );
    CREATE INDEX IF NOT EXISTS idx_pitches_campaign_id ON pitches (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_pitches_media_id ON pitches (media_id);
    CREATE INDEX IF NOT EXISTS idx_pitches_pitch_gen_id ON pitches (pitch_gen_id);
    CREATE INDEX IF NOT EXISTS idx_pitches_placement_id ON pitches (placement_id);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_pitches_instantly_lead_id ON pitches (instantly_lead_id) WHERE instantly_lead_id IS NOT NULL; -- Ensure uniqueness
    -- Nylas indexes
    CREATE INDEX IF NOT EXISTS idx_pitches_nylas_message_id ON pitches(nylas_message_id) WHERE nylas_message_id IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_pitches_nylas_thread_id ON pitches(nylas_thread_id) WHERE nylas_thread_id IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_pitches_email_provider ON pitches(email_provider);
    -- Scheduler indexes
    CREATE INDEX IF NOT EXISTS idx_pitches_sequence_status ON public.pitches (sequence_status);
    CREATE INDEX IF NOT EXISTS idx_pitches_scheduled_sends ON public.pitches (pitch_state, scheduled_send_at) WHERE pitch_state = 'scheduled';
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_pitches_created_by ON pitches (created_by);
    CREATE INDEX IF NOT EXISTS idx_pitches_updated_by ON pitches (updated_by);
    -- Multi-recipient thread tracking index
    CREATE INDEX IF NOT EXISTS idx_pitches_additional_threads ON pitches USING gin (additional_threads);
    COMMENT ON COLUMN public.pitches.sequence_status IS 'The status of the entire pitch sequence (thread). Values: active, replied, completed.';
    COMMENT ON COLUMN public.pitches.created_by IS 'Person ID who created this pitch (for audit trail)';
    COMMENT ON COLUMN public.pitches.updated_by IS 'Person ID who last updated this pitch (for audit trail)';
    COMMENT ON COLUMN public.pitches.additional_threads IS 'Array of {email, thread_id, message_id} for additional recipients when sending to multiple emails. Primary recipient stored in nylas_thread_id. Format: [{"email": "host2@podcast.com", "thread_id": "nylas_thread_123", "message_id": "msg_456"}]';
    """
    execute_sql(conn, sql_statement)
    print("Table PITCHES created/ensured.")
 
def create_status_history_table(conn):
    sql_statement = """
    CREATE TABLE status_history (
        status_history_id SERIAL PRIMARY KEY,
        placement_id INTEGER REFERENCES placements(placement_id) ON DELETE CASCADE, -- Renamed from booking_id
        old_status VARCHAR(100),
        new_status VARCHAR(100),
        changed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        changed_by TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_status_history_placement_id ON status_history (placement_id);
    """
    execute_sql(conn, sql_statement)
    print("Table STATUS_HISTORY created/ensured.")

def create_placement_status_history_trigger(conn):
    """Creates a trigger to automatically log initial status_history when a placement is created."""

    # Create the trigger function
    trigger_function_sql = """
    CREATE OR REPLACE FUNCTION log_initial_placement_status()
    RETURNS TRIGGER AS $$
    BEGIN
        -- Insert initial status history record
        INSERT INTO status_history (
            placement_id,
            old_status,
            new_status,
            changed_at,
            changed_by
        ) VALUES (
            NEW.placement_id,
            NULL,  -- old_status is NULL for initial entry
            NEW.current_status,
            NEW.created_at,
            'system'
        );
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """

    # Create the trigger
    trigger_sql = """
    DROP TRIGGER IF EXISTS placement_initial_status_log ON placements;
    CREATE TRIGGER placement_initial_status_log
    AFTER INSERT ON placements
    FOR EACH ROW
    EXECUTE FUNCTION log_initial_placement_status();
    """

    try:
        execute_sql(conn, trigger_function_sql)
        print("Function log_initial_placement_status() created/ensured.")
        execute_sql(conn, trigger_sql)
        print("Trigger placement_initial_status_log created on placements table.")
    except Exception as e:
        print(f"Error creating placement status history trigger: {e}")

def create_review_tasks(conn):
    sql_statement = """
    CREATE TABLE review_tasks (
        review_task_id SERIAL PRIMARY KEY,
        task_type VARCHAR(50) NOT NULL,
        related_id INTEGER NOT NULL,
        campaign_id UUID REFERENCES campaigns(campaign_id),
        assigned_to INTEGER REFERENCES people(person_id),
        status VARCHAR(50) DEFAULT 'pending',
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        completed_at TIMESTAMPTZ,
        notes TEXT,
        reject_reason TEXT, -- Optional reason provided when rejecting a match
        -- Audit trail fields
        created_by INTEGER REFERENCES people(person_id),
        completed_by INTEGER REFERENCES people(person_id)
    );
    CREATE INDEX IF NOT EXISTS idx_review_tasks_campaign_id ON review_tasks (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_review_tasks_assigned_to ON review_tasks (assigned_to);
    CREATE INDEX IF NOT EXISTS idx_review_tasks_created_by ON review_tasks (created_by);
    CREATE INDEX IF NOT EXISTS idx_review_tasks_completed_by ON review_tasks (completed_by);
    COMMENT ON COLUMN review_tasks.created_by IS 'Person ID who created this review task (for audit trail)';
    COMMENT ON COLUMN review_tasks.completed_by IS 'Person ID who completed/resolved this review task (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table REVIEW_TASKS created/ensured.")
 
def create_ai_usage_logs_table(conn):
    sql_statement = """
    CREATE TABLE ai_usage_logs (
        log_id SERIAL PRIMARY KEY,
        timestamp TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        workflow TEXT NOT NULL,
        model TEXT NOT NULL,
        tokens_in INTEGER NOT NULL,
        tokens_out INTEGER NOT NULL,
        total_tokens INTEGER NOT NULL,
        cost NUMERIC(10, 6) NOT NULL, -- Cost in USD, up to 6 decimal places
        execution_time_sec NUMERIC(10, 3), -- Execution time in seconds, up to 3 decimal places
        endpoint TEXT,
        related_pitch_gen_id INTEGER REFERENCES pitch_generations(pitch_gen_id) ON DELETE SET NULL, -- Link to pitch generation
        related_campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE SET NULL, -- Link to campaign
        related_media_id INTEGER REFERENCES media(media_id) ON DELETE SET NULL -- Link to media
    );
    CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_workflow ON ai_usage_logs (workflow);
    CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_model ON ai_usage_logs (model);
    CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_pitch_gen_id ON ai_usage_logs (related_pitch_gen_id);
    CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_campaign_id ON ai_usage_logs (related_campaign_id);
    CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_timestamp ON ai_usage_logs (timestamp);
    """
    execute_sql(conn, sql_statement)
    print("Table AI_USAGE_LOGS created/ensured.")

def create_media_kits_table(conn): # NEW FUNCTION
    """Creates the media_kits table."""
    sql_statement = """
    CREATE TABLE media_kits (
        media_kit_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), -- Using UUID as primary key
        campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE CASCADE NOT NULL,
        person_id INTEGER REFERENCES people(person_id) ON DELETE CASCADE NOT NULL,
        title TEXT,
        slug TEXT UNIQUE NOT NULL,
        is_public BOOLEAN DEFAULT TRUE NOT NULL,
        theme_preference TEXT DEFAULT 'modern',
        headline TEXT,
        tagline TEXT,
        introduction TEXT,
        full_bio_content TEXT,
        summary_bio_content TEXT,
        short_bio_content TEXT,
        bio_source TEXT,
        keywords TEXT[],
        talking_points JSONB DEFAULT '[]'::jsonb, -- Default to empty JSON array
        angles_source TEXT,
        sample_questions JSONB DEFAULT '[]'::jsonb,
        key_achievements JSONB DEFAULT '[]'::jsonb, -- Default to empty JSON array
        previous_appearances JSONB DEFAULT '[]'::jsonb, -- Default to empty JSON array
        person_social_links JSONB DEFAULT '{}'::jsonb, -- NEW: For client's own social media links
        social_media_stats JSONB DEFAULT '{}'::jsonb, -- Default to empty JSON object (for follower counts etc)
        testimonials_section TEXT,
        headshot_image_url TEXT,
        logo_image_url TEXT,
        call_to_action_text TEXT,
        call_to_action_url TEXT,
        show_contact_form BOOLEAN DEFAULT TRUE,
        contact_information_for_booking TEXT, -- General contact, email, phone, website from contactInfo
        custom_sections JSONB DEFAULT '[]'::jsonb, -- Default to empty JSON array
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_media_kits_campaign_id ON media_kits (campaign_id);
    CREATE INDEX IF NOT EXISTS idx_media_kits_person_id ON media_kits (person_id);
    CREATE INDEX IF NOT EXISTS idx_media_kits_slug ON media_kits (slug);
    CREATE INDEX IF NOT EXISTS idx_media_kits_is_public ON media_kits (is_public);
    """
    execute_sql(conn, sql_statement)
    print("Table MEDIA_KITS created/ensured.")
    apply_timestamp_update_trigger(conn, "media_kits")

def create_campaign_media_discoveries(conn):
    """Create enhanced campaign_media_discoveries table to track discovery, enrichment, and vetting workflow"""
    print("Creating campaign_media_discoveries table...")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS campaign_media_discoveries (
            id SERIAL PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
            media_id INTEGER NOT NULL REFERENCES media(media_id) ON DELETE CASCADE,
            discovery_keyword TEXT NOT NULL,
            discovered_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            
            -- ENRICHMENT TRACKING
            enrichment_status TEXT DEFAULT 'pending' CHECK (enrichment_status IN ('pending', 'in_progress', 'completed', 'failed')),
            enrichment_completed_at TIMESTAMP WITH TIME ZONE,
            enrichment_error TEXT,
            
            -- VETTING TRACKING  
            vetting_status TEXT DEFAULT 'pending' CHECK (vetting_status IN ('pending', 'in_progress', 'completed', 'failed')),
            vetting_score NUMERIC(4,2),
            vetting_reasoning TEXT,
            vetting_criteria_met JSONB,
            topic_match_analysis TEXT,
            vetting_criteria_scores JSONB,
            client_expertise_matched TEXT[],
            vetted_at TIMESTAMP WITH TIME ZONE,
            vetting_error TEXT,
            
            -- MATCH CREATION TRACKING
            match_created BOOLEAN DEFAULT FALSE,
            match_suggestion_id INTEGER REFERENCES match_suggestions(match_id),
            match_created_at TIMESTAMP WITH TIME ZONE,
            
            -- REVIEW TRACKING
            review_task_created BOOLEAN DEFAULT FALSE,
            review_task_id INTEGER,
            review_status TEXT DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected')),
            reviewed_at TIMESTAMP WITH TIME ZONE,
            
            CONSTRAINT unique_campaign_media UNIQUE(campaign_id, media_id)
        );
    """)
    
    # Create indexes for better performance
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_campaign_id 
        ON campaign_media_discoveries(campaign_id);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_media_id 
        ON campaign_media_discoveries(media_id);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_discovered_at 
        ON campaign_media_discoveries(discovered_at);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_enrichment_status 
        ON campaign_media_discoveries(enrichment_status);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_vetting_status 
        ON campaign_media_discoveries(vetting_status);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_vetting_score 
        ON campaign_media_discoveries(vetting_score);
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_campaign_media_discoveries_review_status
        ON campaign_media_discoveries(review_status);
    """)
    # Composite index for health checker query optimization
    # Speeds up queries filtering by enrichment_status and updated_at together
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_cmd_enrichment_updated
        ON campaign_media_discoveries(enrichment_status, updated_at DESC)
        WHERE enrichment_status IN ('pending', 'in_progress');
    """)

    print("Campaign media discoveries table created successfully.")

def create_password_reset_tokens_table(conn):
    """Create password_reset_tokens table"""
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id SERIAL PRIMARY KEY,
            person_id INTEGER NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
            token VARCHAR(255) NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL,
            used_at TIMESTAMP NULL,
            is_active BOOLEAN DEFAULT TRUE,
            created_by_ip VARCHAR(45)
        );
        
        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_token 
        ON password_reset_tokens(token);
        
        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_person_id 
        ON password_reset_tokens(person_id);
        
        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_expires_at 
        ON password_reset_tokens(expires_at);
    """)

def create_admin_sending_accounts_table(conn):
    """Creates the admin_sending_accounts table for shared Nylas accounts."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS admin_sending_accounts (
        id SERIAL PRIMARY KEY,
        email_address VARCHAR(255) UNIQUE NOT NULL,
        sending_name VARCHAR(255) NOT NULL,
        nylas_grant_id VARCHAR(255) UNIQUE NOT NULL,
        is_active BOOLEAN DEFAULT TRUE,
        daily_send_limit INTEGER DEFAULT 25,
        sends_today INTEGER DEFAULT 0,
        last_used_at TIMESTAMPTZ,
        last_reset_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        notes TEXT,
        provider_info JSONB DEFAULT '{}'::jsonb
    );

    CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_active
        ON admin_sending_accounts(is_active)
        WHERE is_active = TRUE;

    CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_usage
        ON admin_sending_accounts(sends_today, daily_send_limit, is_active)
        WHERE is_active = TRUE;

    CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_last_used
        ON admin_sending_accounts(last_used_at)
        WHERE is_active = TRUE;

    CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_reset
        ON admin_sending_accounts(last_reset_at);

    COMMENT ON TABLE admin_sending_accounts IS 'Manages shared Nylas email accounts for admin/staff pitch sending';
    COMMENT ON COLUMN admin_sending_accounts.email_address IS 'Email address of the shared sending account';
    COMMENT ON COLUMN admin_sending_accounts.sending_name IS 'Display name for email signature';
    COMMENT ON COLUMN admin_sending_accounts.nylas_grant_id IS 'Nylas API grant ID for authentication';
    COMMENT ON COLUMN admin_sending_accounts.daily_send_limit IS 'Maximum emails this account can send per day';
    COMMENT ON COLUMN admin_sending_accounts.sends_today IS 'Number of emails sent today (reset daily)';
    """
    execute_sql(conn, sql_statement)
    print("Table ADMIN_SENDING_ACCOUNTS created/ensured.")
    apply_timestamp_update_trigger(conn, "admin_sending_accounts")

def create_subscription_history_table(conn):
    """Create subscription_history table for tracking subscription changes"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS subscription_history (
        id SERIAL PRIMARY KEY,
        client_profile_id INTEGER REFERENCES client_profiles(client_profile_id) ON DELETE CASCADE,
        stripe_subscription_id VARCHAR(255) NOT NULL,
        stripe_price_id VARCHAR(255) NOT NULL,
        stripe_product_id VARCHAR(255),
        plan_type VARCHAR(50) NOT NULL,
        status VARCHAR(50) NOT NULL,
        current_period_start TIMESTAMPTZ NOT NULL,
        current_period_end TIMESTAMPTZ NOT NULL,
        cancel_at_period_end BOOLEAN DEFAULT FALSE,
        canceled_at TIMESTAMPTZ,
        ended_at TIMESTAMPTZ,
        trial_start TIMESTAMPTZ,
        trial_end TIMESTAMPTZ,
        metadata JSONB DEFAULT '{}',
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_subscription_history_client_profile_id ON subscription_history(client_profile_id);
    CREATE INDEX IF NOT EXISTS idx_subscription_history_stripe_subscription_id ON subscription_history(stripe_subscription_id);
    CREATE INDEX IF NOT EXISTS idx_subscription_history_status ON subscription_history(status);
    """
    execute_sql(conn, sql_statement)
    print("Table SUBSCRIPTION_HISTORY created/ensured.")
    apply_timestamp_update_trigger(conn, "subscription_history")

def create_price_products_table(conn):
    """Create price_products table for storing Stripe product/price information"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS price_products (
        id SERIAL PRIMARY KEY,
        stripe_product_id VARCHAR(255) NOT NULL,
        stripe_price_id VARCHAR(255) UNIQUE NOT NULL,
        plan_type VARCHAR(50) NOT NULL,
        billing_period VARCHAR(20) NOT NULL,
        amount INTEGER NOT NULL,
        currency VARCHAR(3) NOT NULL,
        active BOOLEAN DEFAULT TRUE,
        features JSONB DEFAULT '{}',
        metadata JSONB DEFAULT '{}',
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_price_products_active ON price_products(active);
    CREATE INDEX IF NOT EXISTS idx_price_products_plan_type ON price_products(plan_type);
    """
    execute_sql(conn, sql_statement)
    print("Table PRICE_PRODUCTS created/ensured.")
    apply_timestamp_update_trigger(conn, "price_products")

def create_webhook_events_table(conn):
    """Create webhook_events table for Stripe webhook idempotency"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS webhook_events (
        id SERIAL PRIMARY KEY,
        stripe_event_id VARCHAR(255) UNIQUE NOT NULL,
        event_type VARCHAR(100) NOT NULL,
        processed BOOLEAN DEFAULT FALSE,
        error_message TEXT,
        payload JSONB NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        processed_at TIMESTAMPTZ
    );
    CREATE INDEX IF NOT EXISTS idx_webhook_events_stripe_event_id ON webhook_events(stripe_event_id);
    CREATE INDEX IF NOT EXISTS idx_webhook_events_processed ON webhook_events(processed);
    """
    execute_sql(conn, sql_statement)
    print("Table WEBHOOK_EVENTS created/ensured.")

def create_email_sync_status_table(conn):
    """Create table to track email sync status and processing."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS email_sync_status (
        sync_id SERIAL PRIMARY KEY,
        grant_id VARCHAR(255) NOT NULL,
        last_sync_timestamp TIMESTAMPTZ,
        last_message_timestamp TIMESTAMPTZ,
        sync_cursor VARCHAR(500),
        messages_processed INTEGER DEFAULT 0,
        sync_status VARCHAR(50) DEFAULT 'active',
        error_count INTEGER DEFAULT 0,
        last_error TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    
    CREATE INDEX IF NOT EXISTS idx_email_sync_grant_id ON email_sync_status(grant_id);
    CREATE INDEX IF NOT EXISTS idx_email_sync_status ON email_sync_status(sync_status);
    """
    execute_sql(conn, sql_statement)
    print("Table EMAIL_SYNC_STATUS created/ensured.")
    apply_timestamp_update_trigger(conn, "email_sync_status")

def create_processed_emails_table(conn):
    """Create table to track processed email messages."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS processed_emails (
        id SERIAL PRIMARY KEY,
        message_id VARCHAR(255) UNIQUE NOT NULL,
        thread_id VARCHAR(255),
        grant_id VARCHAR(255),
        processed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        processing_type VARCHAR(50), -- 'reply', 'bounce', 'opened', etc.
        pitch_id INTEGER REFERENCES pitches(pitch_id),
        placement_id INTEGER REFERENCES placements(placement_id),
        metadata JSONB DEFAULT '{}'::jsonb
    );
    
    CREATE INDEX IF NOT EXISTS idx_processed_emails_message_id ON processed_emails(message_id);
    CREATE INDEX IF NOT EXISTS idx_processed_emails_thread_id ON processed_emails(thread_id);
    CREATE INDEX IF NOT EXISTS idx_processed_emails_grant_id ON processed_emails(grant_id);
    CREATE INDEX IF NOT EXISTS idx_processed_emails_processed_at ON processed_emails(processed_at);
    """
    execute_sql(conn, sql_statement)
    print("Table PROCESSED_EMAILS created/ensured.")

def create_email_threads_table(conn):
    """Create email_threads table to track entire conversations."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS email_threads (
        thread_id SERIAL PRIMARY KEY,
        nylas_thread_id VARCHAR(255) UNIQUE NOT NULL,
        pitch_id INTEGER REFERENCES pitches(pitch_id),
        placement_id INTEGER REFERENCES placements(placement_id),
        campaign_id UUID REFERENCES campaigns(campaign_id),
        media_id INTEGER REFERENCES media(media_id),
        
        -- Thread metadata
        subject TEXT,
        participant_emails TEXT[], -- All email addresses in thread
        message_count INTEGER DEFAULT 0,
        last_message_at TIMESTAMPTZ,
        thread_status VARCHAR(50), -- active, completed, stale
        
        -- Tracking
        first_reply_at TIMESTAMPTZ,
        last_reply_at TIMESTAMPTZ,
        client_last_sent_at TIMESTAMPTZ,
        host_last_sent_at TIMESTAMPTZ,

        -- AI Classification
        classification VARCHAR(100), -- AI-generated classification from booking assistant

        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_email_threads_nylas_thread_id ON email_threads(nylas_thread_id);
    CREATE INDEX IF NOT EXISTS idx_email_threads_pitch_id ON email_threads(pitch_id);
    CREATE INDEX IF NOT EXISTS idx_email_threads_placement_id ON email_threads(placement_id);
    CREATE INDEX IF NOT EXISTS idx_email_threads_campaign_id ON email_threads(campaign_id);
    CREATE INDEX IF NOT EXISTS idx_email_threads_classification ON email_threads(classification) WHERE classification IS NOT NULL;

    COMMENT ON COLUMN email_threads.classification IS
        'AI-generated classification from booking assistant based on conversation content. Values: Accepted, Conditional, No Guests, Identity-based rejection, Topic-based rejection, Qualification-based rejection, Pay-to-Play, Others';
    """
    execute_sql(conn, sql_statement)
    print("Table EMAIL_THREADS created/ensured.")
    apply_timestamp_update_trigger(conn, "email_threads")

def create_email_messages_table(conn):
    """Create email_messages table to store individual messages and drafts."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS email_messages (
        message_id SERIAL PRIMARY KEY,
        nylas_message_id VARCHAR(255) UNIQUE,
        thread_id INTEGER REFERENCES email_threads(thread_id) ON DELETE CASCADE,

        -- Message details
        sender_email TEXT,
        sender_name TEXT,
        recipient_emails TEXT[],
        cc_emails TEXT[],
        bcc_emails TEXT[],

        subject TEXT,
        body_text TEXT,
        body_html TEXT,
        snippet TEXT,

        -- Metadata
        message_date TIMESTAMPTZ,
        direction VARCHAR(20), -- inbound, outbound
        is_reply BOOLEAN DEFAULT FALSE,
        is_forward BOOLEAN DEFAULT FALSE,

        -- Tracking
        opened_at TIMESTAMPTZ,
        clicked_at TIMESTAMPTZ,
        replied_at TIMESTAMPTZ,

        -- Inbox-specific fields for unified system
        folder VARCHAR(50) DEFAULT 'inbox', -- inbox, sent, archive, trash, spam, drafts
        starred BOOLEAN DEFAULT FALSE,
        unread BOOLEAN DEFAULT TRUE,
        labels TEXT[],
        grant_id VARCHAR(255), -- Nylas grant ID for multi-account support

        -- Draft and scheduling fields
        message_status VARCHAR(50) DEFAULT 'sent' CHECK (message_status IN ('draft', 'scheduled', 'sent', 'failed')),
        scheduled_send_at TIMESTAMPTZ,
        created_by INTEGER REFERENCES people(person_id),
        last_edited_at TIMESTAMPTZ,
        -- Audit trail fields
        edited_by INTEGER REFERENCES people(person_id),

        -- Raw data
        raw_message JSONB,

        created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_email_messages_nylas_message_id ON email_messages(nylas_message_id);
    CREATE INDEX IF NOT EXISTS idx_email_messages_thread_id ON email_messages(thread_id);
    CREATE INDEX IF NOT EXISTS idx_email_messages_sender_email ON email_messages(sender_email);
    CREATE INDEX IF NOT EXISTS idx_email_messages_message_date ON email_messages(message_date DESC);
    CREATE INDEX IF NOT EXISTS idx_email_messages_status ON email_messages(message_status) WHERE message_status IN ('draft', 'scheduled');
    CREATE INDEX IF NOT EXISTS idx_email_messages_scheduled_send ON email_messages(scheduled_send_at) WHERE message_status = 'scheduled';
    -- Audit trail indexes
    CREATE INDEX IF NOT EXISTS idx_email_messages_edited_by ON email_messages (edited_by);

    COMMENT ON COLUMN email_messages.message_status IS 'Status of the message: draft (unsent), scheduled (queued for send), sent (delivered), failed (send error)';
    COMMENT ON COLUMN email_messages.scheduled_send_at IS 'When a scheduled draft should be sent';
    COMMENT ON COLUMN email_messages.created_by IS 'Person who created this draft/message';
    COMMENT ON COLUMN email_messages.last_edited_at IS 'Last time a draft was edited';
    COMMENT ON COLUMN email_messages.edited_by IS 'Person ID who last edited this message (for audit trail)';
    """
    execute_sql(conn, sql_statement)
    print("Table EMAIL_MESSAGES created/ensured.")

def create_thread_participants_table(conn):
    """Create thread_participants table for tracking all participants."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS thread_participants (
        participant_id SERIAL PRIMARY KEY,
        thread_id INTEGER REFERENCES email_threads(thread_id) ON DELETE CASCADE,
        email TEXT NOT NULL,
        name TEXT,
        role VARCHAR(50), -- client, host, cc_participant
        first_message_at TIMESTAMPTZ,
        last_message_at TIMESTAMPTZ,
        message_count INTEGER DEFAULT 0,
        
        UNIQUE(thread_id, email)
    );
    
    CREATE INDEX IF NOT EXISTS idx_thread_participants_thread_id ON thread_participants(thread_id);
    CREATE INDEX IF NOT EXISTS idx_thread_participants_email ON thread_participants(email);
    """
    execute_sql(conn, sql_statement)
    print("Table THREAD_PARTICIPANTS created/ensured.")

def create_message_events_table(conn):
    """Create message_events table for comprehensive event tracking."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS message_events (
        event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        message_id VARCHAR(255) NOT NULL,
        pitch_id INTEGER REFERENCES pitches(pitch_id),
        event_type VARCHAR(50) NOT NULL, -- opened, clicked, bounced, replied, send_success, send_failed
        timestamp TIMESTAMPTZ NOT NULL,
        payload_json JSONB,
        ip_address INET,
        user_agent TEXT,
        link_url TEXT,
        is_duplicate BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_message_events_message_id ON message_events(message_id);
    CREATE INDEX IF NOT EXISTS idx_message_events_pitch_id ON message_events(pitch_id);
    CREATE INDEX IF NOT EXISTS idx_message_events_type_timestamp ON message_events(event_type, timestamp);
    """
    execute_sql(conn, sql_statement)
    print("Table MESSAGE_EVENTS created/ensured.")

def create_contact_status_table(conn):
    """Create contact_status table for email deliverability management."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS contact_status (
        email VARCHAR(255) PRIMARY KEY,
        status VARCHAR(50) DEFAULT 'active', -- active, bounced, cleaned, do_not_contact
        last_bounce_reason TEXT,
        bounce_count INTEGER DEFAULT 0,
        hard_bounce_count INTEGER DEFAULT 0,
        soft_bounce_count INTEGER DEFAULT 0,
        do_not_contact BOOLEAN DEFAULT FALSE,
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_contact_status_status ON contact_status(status);
    CREATE INDEX IF NOT EXISTS idx_contact_status_do_not_contact ON contact_status(do_not_contact);
    """
    execute_sql(conn, sql_statement)
    print("Table CONTACT_STATUS created/ensured.")
    apply_timestamp_update_trigger(conn, "contact_status")

def create_send_queue_table(conn):
    """Create send_queue table for throttling and scheduled sends."""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS send_queue (
        queue_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        pitch_id INTEGER REFERENCES pitches(pitch_id),
        grant_id VARCHAR(255) NOT NULL,
        scheduled_for TIMESTAMPTZ NOT NULL,
        priority INTEGER DEFAULT 5,
        attempts INTEGER DEFAULT 0,
        last_attempt_at TIMESTAMPTZ,
        status VARCHAR(50) DEFAULT 'pending', -- pending, processing, sent, failed
        error_message TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_send_queue_status_scheduled ON send_queue(status, scheduled_for);
    CREATE INDEX IF NOT EXISTS idx_send_queue_grant_id ON send_queue(grant_id);
    """
    execute_sql(conn, sql_statement)
    print("Table SEND_QUEUE created/ensured.")

def create_chatbot_conversations_table(conn):
    """Create chatbot_conversations table for storing chatbot conversation sessions"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS chatbot_conversations (
        conversation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        campaign_id UUID REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
        person_id INTEGER REFERENCES people(person_id) ON DELETE CASCADE,
        status VARCHAR(50) DEFAULT 'active' CHECK (status IN ('active', 'paused', 'completed', 'abandoned')),
        conversation_phase VARCHAR(50) DEFAULT 'introduction',
        messages JSONB DEFAULT '[]'::jsonb,
        extracted_data JSONB DEFAULT '{}'::jsonb,
        conversation_metadata JSONB DEFAULT '{}'::jsonb,
        progress INTEGER DEFAULT 0,
        started_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        last_activity_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        completed_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_chatbot_conversations_campaign_id ON chatbot_conversations(campaign_id);
    CREATE INDEX IF NOT EXISTS idx_chatbot_conversations_person_id ON chatbot_conversations(person_id);
    CREATE INDEX IF NOT EXISTS idx_chatbot_conversations_status ON chatbot_conversations(status);
    CREATE INDEX IF NOT EXISTS idx_chatbot_conversations_last_activity ON chatbot_conversations(last_activity_at);
    """
    execute_sql(conn, sql_statement)
    print("Table CHATBOT_CONVERSATIONS created/ensured.")
    apply_timestamp_update_trigger(conn, "chatbot_conversations")

def create_conversation_insights_table(conn):
    """Create conversation_insights table for storing extracted insights from chatbot conversations"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS conversation_insights (
        insight_id SERIAL PRIMARY KEY,
        conversation_id UUID REFERENCES chatbot_conversations(conversation_id) ON DELETE CASCADE,
        insight_type VARCHAR(100), -- 'keyword', 'story', 'angle', 'achievement'
        content JSONB NOT NULL,
        confidence_score NUMERIC(3,2),
        extracted_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_conversation_insights_conversation_id ON conversation_insights(conversation_id);
    CREATE INDEX IF NOT EXISTS idx_conversation_insights_type ON conversation_insights(insight_type);
    CREATE INDEX IF NOT EXISTS idx_conversation_insights_confidence ON conversation_insights(confidence_score);
    """
    execute_sql(conn, sql_statement)
    print("Table CONVERSATION_INSIGHTS created/ensured.")

def create_match_notification_log_table(conn):
    """Creates MATCH_NOTIFICATION_LOG table for tracking match notification emails sent to clients"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS match_notification_log (
        notification_id     SERIAL PRIMARY KEY,
        campaign_id         UUID NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
        person_id           INTEGER NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
        match_count         INTEGER NOT NULL, -- Number of matches at time of notification
        sent_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        created_at          TIMESTAMPTZ DEFAULT NOW()
    );

    -- Index for checking when we last sent notification for a campaign
    CREATE INDEX IF NOT EXISTS idx_notification_log_campaign_sent
        ON match_notification_log(campaign_id, sent_at DESC);
    CREATE INDEX IF NOT EXISTS idx_notification_log_person
        ON match_notification_log(person_id, sent_at DESC);
    """
    execute_sql(conn, sql_statement)
    print("Table MATCH_NOTIFICATION_LOG created/ensured.")

def create_admin_global_settings_table(conn):
    """Creates ADMIN_GLOBAL_SETTINGS table for storing global system settings"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS admin_global_settings (
        setting_key VARCHAR(100) PRIMARY KEY,
        setting_value JSONB NOT NULL,
        description TEXT,
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        updated_by INTEGER REFERENCES people(person_id) ON DELETE SET NULL
    );

    -- Index for faster lookups
    CREATE INDEX IF NOT EXISTS idx_admin_global_settings_updated_at
        ON admin_global_settings(updated_at DESC);

    -- Insert default smart send global schedule if not exists
    INSERT INTO admin_global_settings (setting_key, setting_value, description)
    VALUES (
        'smart_send_global_schedule',
        '{"days": [0, 1, 2, 3, 4], "start_time": "09:00", "end_time": "17:00", "timezone": "UTC"}'::jsonb,
        'Global schedule for DFY (paid_premium) smart send campaigns. Days: 0=Mon, 6=Sun. Times in HH:MM format.'
    )
    ON CONFLICT (setting_key) DO NOTHING;
    """
    execute_sql(conn, sql_statement)
    print("Table ADMIN_GLOBAL_SETTINGS created/ensured with default smart send schedule.")
    apply_timestamp_update_trigger(conn, "admin_global_settings")

def create_email_thread_examples_table(conn):
    """Create email_thread_examples table for storing example email threads for AI training"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS email_thread_examples (
        example_id SERIAL PRIMARY KEY,
        classification VARCHAR(50), -- 'Accepted', 'Conditional', 'Rejection', 'general'
        thread_description TEXT NOT NULL,
        example_response TEXT NOT NULL,
        outcome TEXT,
        success_rating INTEGER CHECK (success_rating >= 1 AND success_rating <= 5), -- 1-5 rating
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        created_by INTEGER REFERENCES people(person_id) ON DELETE SET NULL
    );

    CREATE INDEX IF NOT EXISTS idx_email_thread_examples_classification
        ON email_thread_examples(classification);
    CREATE INDEX IF NOT EXISTS idx_email_thread_examples_success_rating
        ON email_thread_examples(success_rating DESC);
    CREATE INDEX IF NOT EXISTS idx_email_thread_examples_created_at
        ON email_thread_examples(created_at DESC);

    COMMENT ON TABLE email_thread_examples IS
        'Stores example successful email responses for AI to learn from when generating drafts';
    COMMENT ON COLUMN email_thread_examples.classification IS
        'Email classification category (Accepted, Conditional, Rejection types, or general)';
    COMMENT ON COLUMN email_thread_examples.thread_description IS
        'Brief description of the email scenario';
    COMMENT ON COLUMN email_thread_examples.example_response IS
        'The actual response text that was successful';
    COMMENT ON COLUMN email_thread_examples.outcome IS
        'What happened as a result of this response';
    COMMENT ON COLUMN email_thread_examples.success_rating IS
        'Rating from 1-5 indicating how successful this example was';
    """
    execute_sql(conn, sql_statement)
    print("Table EMAIL_THREAD_EXAMPLES created/ensured.")
    apply_timestamp_update_trigger(conn, "email_thread_examples")

def create_prompt_templates_table(conn):
    """Create prompt_templates table for storing and versioning AI prompts"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS prompt_templates (
        template_id SERIAL PRIMARY KEY,
        template_name VARCHAR(100) UNIQUE NOT NULL,
        template_content TEXT NOT NULL,
        version INTEGER DEFAULT 1,
        is_active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        created_by INTEGER REFERENCES people(person_id) ON DELETE SET NULL,
        notes TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_prompt_templates_name
        ON prompt_templates(template_name);
    CREATE INDEX IF NOT EXISTS idx_prompt_templates_active
        ON prompt_templates(is_active) WHERE is_active = TRUE;
    CREATE INDEX IF NOT EXISTS idx_prompt_templates_version
        ON prompt_templates(template_name, version DESC);

    COMMENT ON TABLE prompt_templates IS
        'Stores AI prompt templates with version control for draft generation';
    COMMENT ON COLUMN prompt_templates.template_name IS
        'Unique identifier for the prompt (e.g., draft_generation_prompt, rejection_strategy_prompt)';
    COMMENT ON COLUMN prompt_templates.version IS
        'Version number for tracking prompt iterations';
    COMMENT ON COLUMN prompt_templates.is_active IS
        'Whether this version is currently active for use';
    """
    execute_sql(conn, sql_statement)
    print("Table PROMPT_TEMPLATES created/ensured.")
    apply_timestamp_update_trigger(conn, "prompt_templates")

def create_banned_ips_table(conn):
    """Create banned_ips table for IP ban management"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS banned_ips (
        ip_address VARCHAR(45) PRIMARY KEY,  -- Supports both IPv4 and IPv6
        reason TEXT,
        banned_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
        banned_by INTEGER REFERENCES people(person_id) ON DELETE SET NULL,
        expires_at TIMESTAMPTZ,  -- NULL = permanent ban
        ban_type VARCHAR(20) DEFAULT 'permanent' CHECK (ban_type IN ('permanent', 'temporary')),
        is_active BOOLEAN DEFAULT TRUE,
        metadata JSONB DEFAULT '{}'::jsonb,  -- For additional context (user agent, attack type, etc.)
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW()
    );

    -- Index for fast active ban lookups (used by middleware on every request)
    CREATE INDEX IF NOT EXISTS idx_banned_ips_active
        ON banned_ips(is_active, expires_at)
        WHERE is_active = TRUE;

    -- Index for finding expired bans to clean up
    CREATE INDEX IF NOT EXISTS idx_banned_ips_expired
        ON banned_ips(expires_at)
        WHERE expires_at IS NOT NULL AND is_active = TRUE;

    -- Audit trail index
    CREATE INDEX IF NOT EXISTS idx_banned_ips_banned_by
        ON banned_ips(banned_by);

    COMMENT ON TABLE banned_ips IS
        'Manages IP bans for security and abuse prevention. Used by IPBanMiddleware.';
    COMMENT ON COLUMN banned_ips.ip_address IS
        'IP address to ban (IPv4 or IPv6). Future: Could support CIDR ranges.';
    COMMENT ON COLUMN banned_ips.reason IS
        'Admin-provided reason for ban (e.g., "Bot attack", "Registration spam", "API abuse")';
    COMMENT ON COLUMN banned_ips.ban_type IS
        'permanent: Never expires. temporary: Expires at expires_at timestamp.';
    COMMENT ON COLUMN banned_ips.is_active IS
        'Whether ban is currently active. Set to false to lift ban without deleting record.';
    COMMENT ON COLUMN banned_ips.expires_at IS
        'When temporary ban expires. NULL for permanent bans. Ban auto-lifts after this time.';
    COMMENT ON COLUMN banned_ips.metadata IS
        'JSON metadata: {"attack_type": "registration_spam", "request_count": 1000, "user_agent": "..."}';
    """
    execute_sql(conn, sql_statement)
    print("Table BANNED_IPS created/ensured.")
    apply_timestamp_update_trigger(conn, "banned_ips")

def create_contact_submissions_table(conn):
    """Create contact_submissions table for public contact form"""
    sql_statement = """
    CREATE TABLE IF NOT EXISTS contact_submissions (
        id SERIAL PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        email VARCHAR(255) NOT NULL,
        category VARCHAR(100) NOT NULL,  -- e.g., 'General Inquiry', 'Technical Support', 'Billing', etc.
        subject VARCHAR(500) NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
        status VARCHAR(50) DEFAULT 'new' NOT NULL CHECK (status IN ('new', 'in_progress', 'resolved', 'closed')),
        metadata JSONB DEFAULT '{}'::jsonb,  -- For IP address, referrer, user agent, etc.
        updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL
    );

    -- Index for email lookups (support team searching by submitter)
    CREATE INDEX IF NOT EXISTS idx_contact_submissions_email
        ON contact_submissions(email);

    -- Index for chronological sorting (most recent first)
    CREATE INDEX IF NOT EXISTS idx_contact_submissions_created_at
        ON contact_submissions(created_at DESC);

    -- Index for filtering by status
    CREATE INDEX IF NOT EXISTS idx_contact_submissions_status
        ON contact_submissions(status);

    -- Index for category analytics
    CREATE INDEX IF NOT EXISTS idx_contact_submissions_category
        ON contact_submissions(category);

    COMMENT ON TABLE contact_submissions IS
        'Stores contact form submissions from the public website. Used for customer support and inquiries.';
    COMMENT ON COLUMN contact_submissions.category IS
        'Type of inquiry: General Inquiry, Technical Support, Billing, Partnership, Feature Request, Bug Report, Other';
    COMMENT ON COLUMN contact_submissions.status IS
        'Processing status: new (unread), in_progress (being handled), resolved (issue fixed), closed (completed)';
    COMMENT ON COLUMN contact_submissions.metadata IS
        'JSON metadata: {"ip": "192.168.1.1", "user_agent": "...", "referrer": "...", "submitted_from": "contact_page"}';
    """
    execute_sql(conn, sql_statement)
    print("Table CONTACT_SUBMISSIONS created/ensured.")
    apply_timestamp_update_trigger(conn, "contact_submissions")

def drop_all_tables(conn):
    """Drops all known tables in the database, in an order suitable for dependencies if CASCADE is not fully effective."""
    # Order for dropping: from tables that are referenced by others to tables that are not, 
    # or essentially reverse of creation order. CASCADE should make the order less critical, but explicit order can help.
    table_names_in_drop_order = [
        "PROMPT_TEMPLATES",   # FK to PEOPLE (optional)
        "EMAIL_THREAD_EXAMPLES", # FK to PEOPLE (optional)
        "THREAD_PARTICIPANTS", # FK to EMAIL_THREADS
        "EMAIL_MESSAGES",     # FK to EMAIL_THREADS
        "EMAIL_THREADS",      # FKs to PITCHES, PLACEMENTS, CAMPAIGNS, MEDIA
        "CONVERSATION_INSIGHTS", # FK to CHATBOT_CONVERSATIONS
        "CHATBOT_CONVERSATIONS", # FKs to CAMPAIGNS, PEOPLE
        "MATCH_NOTIFICATION_LOG", # FKs to CAMPAIGNS, PEOPLE
        "SEND_QUEUE",         # FK to PITCHES
        "MESSAGE_EVENTS",     # FK to PITCHES
        "PROCESSED_EMAILS",   # FKs to PITCHES, PLACEMENTS
        "CONTACT_STATUS",     # No FKs
        "EMAIL_SYNC_STATUS",  # No FKs
        "WEBHOOK_EVENTS",     # No FKs, drop first
        "INVOICES",           # FK to PEOPLE
        "SUBSCRIPTION_HISTORY", # FK to CLIENT_PROFILES
        "PAYMENT_METHODS",    # FK to PEOPLE
        "PRICE_PRODUCTS",     # No FKs
        "PASSWORD_RESET_TOKENS", # FK to PEOPLE
        "CAMPAIGN_MEDIA_DISCOVERIES", # FKs to CAMPAIGNS, MEDIA, MATCH_SUGGESTIONS
        "AI_USAGE_LOGS",      # New table, drop first if it references others
        "STATUS_HISTORY",     # FK to PLACEMENTS
        "PITCHES",            # FKs to CAMPAIGNS, MEDIA, PITCH_GENERATIONS, PLACEMENTS
        "PITCH_GENERATIONS",  # FKs to CAMPAIGNS, MEDIA, PITCH_TEMPLATES
        "PLACEMENTS",         # FKs to CAMPAIGNS, MEDIA
        "MEDIA_KITS",         # ADDED to drop order
        "MATCH_SUGGESTIONS",  # FKs to CAMPAIGNS, MEDIA
        "PITCH_TEMPLATES",
        "EPISODE_EMBEDDINGS", # FK to EPISODES
        "EPISODES",           # FK to MEDIA
        "MEDIA_PEOPLE",       # FKs to MEDIA, PEOPLE
        "REVIEW_TASKS",       # FKs to CAMPAIGNS, PEOPLE
        "CAMPAIGNS",          # FK to PEOPLE
        "MEDIA",              # FK to COMPANIES
        "CLIENT_PROFILES",    # FK to PEOPLE
        "PEOPLE",             # FK to COMPANIES
        "COMPANIES"           # Base table - should be last or rely entirely on CASCADE from dependents
    ]
 
    print("Attempting to drop tables...")
    all_drops_attempted_successfully = True
    try:
        with conn.cursor() as cur:
            for table_name in table_names_in_drop_order:
                try:
                    print(f"  Executing: DROP TABLE IF EXISTS {table_name} CASCADE;")
                    cur.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE;").format(sql.Identifier(table_name)))
                    print(f"  Command executed for: {table_name}")
                except psycopg2.Error as e:
                    print(f"  ERROR explicitly trying to drop table {table_name}: {e}")
                    all_drops_attempted_successfully = False
            
            if all_drops_attempted_successfully:
                conn.commit()
                print("All table drop commands executed and transaction committed.")
            else:
                conn.rollback()
                print("Errors occurred during table drop commands. Transaction rolled back.")
                raise Exception("Failed to execute all DROP TABLE commands cleanly. Aborting schema creation.") 
 
    except psycopg2.Error as e: 
        print(f"A database error occurred during the drop_all_tables operation: {e}")
        if conn and not conn.closed:
            try: conn.rollback()
            except psycopg2.Error as rb_e: print(f"Further error during rollback: {rb_e}")
        raise 
    except Exception as e: 
        print(f"An unexpected Python error occurred in drop_all_tables: {e}")
        if conn and not conn.closed:
            try: conn.rollback()
            except psycopg2.Error as rb_e: print(f"Further error during rollback: {rb_e}")
        if not isinstance(e, psycopg2.Error): 
             raise 
 
# --- Main Execution ---
def create_all_tables():
    """Creates all defined tables in the correct order."""
    conn = get_db_connection()
    if not conn:
        print("Database connection failed. Aborting table creation.")
        return
 
    try:
        # Drop all tables first to ensure a clean slate
        # Uncomment the line below if you want to drop tables before creating them
        # drop_all_tables(conn)
 
        # Create helper function for triggers first
        create_timestamp_update_trigger_function(conn)
 
        # Create tables in order of dependency
        create_companies_table(conn)
        create_people_table(conn) # Depends on COMPANIES (indirectly via trigger), applies trigger
        create_client_profiles_table(conn) # Depends on PEOPLE
        create_media_table(conn) # Depends on COMPANIES
        create_media_people_table(conn) # Depends on MEDIA, PEOPLE
        create_campaigns_table(conn) # Depends on PEOPLE
        create_episodes_table(conn) # Depends on MEDIA
        create_episode_embeddings_table(conn) # Depends on EPISODES
        create_transcription_jobs_table(conn) # Depends on EPISODES
        create_pitch_templates_table(conn)
        create_match_suggestions(conn) # Depends on CAMPAIGNS, MEDIA
        create_review_tasks(conn) # Depends on CAMPAIGNS, PEOPLE
        create_pitch_generations_table(conn) # Depends on CAMPAIGNS, MEDIA, PITCH_TEMPLATES
        create_placements_table(conn) # Depends on CAMPAIGNS, MEDIA
        create_pitches_table(conn) # Depends on CAMPAIGNS, MEDIA, PITCH_GENERATIONS, PLACEMENTS
        create_status_history_table(conn) # Depends on PLACEMENTS
        create_placement_status_history_trigger(conn) # Trigger to auto-log initial placement status
        create_ai_usage_logs_table(conn) # NEW: Depends on PITCH_GENERATIONS, CAMPAIGNS, MEDIA
        create_media_kits_table(conn) # ADDED: Depends on CAMPAIGNS, PEOPLE
        create_campaign_media_discoveries(conn) # WORKFLOW OPTIMIZATION: Depends on CAMPAIGNS, MEDIA
        create_password_reset_tokens_table(conn)
        # Create admin sending accounts table
        create_admin_sending_accounts_table(conn)
        # Create Stripe-related tables
        create_subscription_history_table(conn)
        create_price_products_table(conn)
        create_webhook_events_table(conn)
        # Create Nylas-related tables
        create_email_sync_status_table(conn)
        create_processed_emails_table(conn) # Depends on PITCHES, PLACEMENTS
        
        # Create email thread tracking tables
        create_email_threads_table(conn) # Depends on PITCHES, PLACEMENTS, CAMPAIGNS, MEDIA
        create_email_messages_table(conn) # Depends on EMAIL_THREADS
        create_thread_participants_table(conn) # Depends on EMAIL_THREADS
        
        create_message_events_table(conn) # Depends on PITCHES
        create_contact_status_table(conn)
        create_send_queue_table(conn) # Depends on PITCHES
        # Create chatbot-related tables
        create_chatbot_conversations_table(conn) # Depends on CAMPAIGNS, PEOPLE
        create_conversation_insights_table(conn) # Depends on CHATBOT_CONVERSATIONS
        # Create notification tracking table
        create_match_notification_log_table(conn) # Depends on CAMPAIGNS, PEOPLE
        # Create admin global settings table
        create_admin_global_settings_table(conn) # Depends on PEOPLE (optional FK)
        # Create booking assistant tables
        create_email_thread_examples_table(conn) # For AI training examples
        create_prompt_templates_table(conn) # For prompt versioning
        # Create security tables
        create_banned_ips_table(conn) # For IP ban management
        # Create contact form table
        create_contact_submissions_table(conn) # For public contact form submissions

        print("All tables checked/created successfully.")
    except psycopg2.Error as e:
        print(f"A database error occurred during table creation: {e}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
    finally:
        if conn:
            conn.close()
            print("Database connection closed.")
 
if __name__ == "__main__":
    print("Starting database schema creation process...")
    create_all_tables()
    print("Schema creation process finished.")
 