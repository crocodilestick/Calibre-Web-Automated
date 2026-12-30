CREATE TABLE IF NOT EXISTS cwa_enforcement(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, 
    timestamp TEXT NOT NULL,
    book_id INTEGER NOT NULL, 
    book_title TEXT NOT NULL,
    author TEXT NOT NULL, 
    file_path TEXT NOT NULL, 
    trigger_type TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cwa_import(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    timestamp TEXT NOT NULL,
    filename TEXT NOT NULL,
    original_backed_up TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cwa_conversions(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    timestamp TEXT NOT NULL,
    filename TEXT NOT NULL,
    original_format TEXT NOT NULL,
    original_backed_up TEXT NOT NULL,
    end_format TEXT DEFAULT "" NOT NULL
);
-- Library formats CWA produced by converting an ingested file, and the format they came from.
-- A book format with no row here was imported as-is (or predates this table).
CREATE TABLE IF NOT EXISTS cwa_format_origins(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    timestamp TEXT NOT NULL,
    book_id INTEGER NOT NULL,
    format TEXT NOT NULL,
    original_format TEXT NOT NULL,
    source_filename TEXT DEFAULT "" NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cwa_format_origins_book_format
    ON cwa_format_origins(book_id, format);
CREATE TABLE IF NOT EXISTS epub_fixes(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    timestamp TEXT NOT NULL,
    filename TEXT NOT NULL,
    manually_triggered TEXT NOT NULL,
    num_of_fixes_applied TEXT NOT NULL,
    original_backed_up TEXT NOT NULL,
    file_path TEXT NOT NULL,
    fixes_applied TEXT DEFAULT ""
);
CREATE TABLE IF NOT EXISTS cwa_settings(
    default_settings SMALLINT DEFAULT 1 NOT NULL,
    auto_backup_imports SMALLINT DEFAULT 1 NOT NULL,
    auto_backup_conversions SMALLINT DEFAULT 1 NOT NULL,
    auto_zip_backups SMALLINT DEFAULT 1 NOT NULL,
    backup_keep_days INTEGER DEFAULT 0 NOT NULL,  -- 0 keeps backups for good
    cwa_update_notifications SMALLINT DEFAULT 1 NOT NULL,
    contribute_translations_notifications SMALLINT DEFAULT 1 NOT NULL,
    auto_convert SMALLINT DEFAULT 1 NOT NULL,
    auto_convert_target_format TEXT DEFAULT "epub" NOT NULL,
    auto_convert_ignored_formats TEXT DEFAULT "pdf" NOT NULL,
    auto_ingest_ignored_formats TEXT DEFAULT "" NOT NULL,
    auto_convert_retained_formats TEXT DEFAULT "" NOT NULL,
    auto_ingest_automerge TEXT DEFAULT "new_record" NOT NULL,
    ingest_timeout_minutes INTEGER DEFAULT 15 NOT NULL,
    ingest_stale_temp_minutes INTEGER DEFAULT 120 NOT NULL,
    ingest_stale_temp_interval INTEGER DEFAULT 600 NOT NULL,
    auto_metadata_enforcement SMALLINT DEFAULT 1 NOT NULL,
    kindle_epub_fixer SMALLINT DEFAULT 1 NOT NULL,
    koreader_sync_enabled SMALLINT DEFAULT 0 NOT NULL,
    auto_backup_epub_fixes SMALLINT DEFAULT 1 NOT NULL,
    archived_cleanup_enabled SMALLINT DEFAULT 1 NOT NULL,
    archived_cleanup_schedule TEXT DEFAULT 'daily' NOT NULL,
    archived_cleanup_schedule_day TEXT DEFAULT 'sunday' NOT NULL,
    archived_cleanup_schedule_hour INTEGER DEFAULT 3 NOT NULL,
    enable_mobile_blur SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_fetch_enabled SMALLINT DEFAULT 0 NOT NULL,
    auto_metadata_smart_application SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_title SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_authors SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_description SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_publisher SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_tags SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_series SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_rating SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_published_date SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_identifiers SMALLINT DEFAULT 1 NOT NULL,
    auto_metadata_update_cover SMALLINT DEFAULT 1 NOT NULL,
    cover_download_max_mb INTEGER DEFAULT 15 NOT NULL,
    metadata_provider_hierarchy TEXT DEFAULT '["hardcover","ibdb","google"]' NOT NULL,
    metadata_providers_enabled TEXT DEFAULT '{}' NOT NULL,
    metadata_amazon_stores TEXT DEFAULT 'com' NOT NULL,
    metadata_kobo_stores TEXT DEFAULT '' NOT NULL,
    auto_metadata_ignore_sentinel TEXT DEFAULT '' NOT NULL,
    auto_send_delay_minutes INTEGER DEFAULT 5 NOT NULL,
    duplicate_detection_title SMALLINT DEFAULT 1 NOT NULL,
    duplicate_detection_author SMALLINT DEFAULT 1 NOT NULL,
    duplicate_detection_language SMALLINT DEFAULT 1 NOT NULL,
    duplicate_detection_series SMALLINT DEFAULT 0 NOT NULL,
    duplicate_detection_publisher SMALLINT DEFAULT 0 NOT NULL,
    duplicate_detection_format SMALLINT DEFAULT 0 NOT NULL,
    hardcover_auto_fetch_enabled SMALLINT DEFAULT 0 NOT NULL,
    hardcover_auto_fetch_schedule TEXT DEFAULT 'weekly' NOT NULL,
    hardcover_auto_fetch_schedule_day TEXT DEFAULT 'sunday' NOT NULL,
    hardcover_auto_fetch_schedule_hour INTEGER DEFAULT 2 NOT NULL,
    hardcover_auto_fetch_min_confidence REAL DEFAULT 0.85 NOT NULL,
    hardcover_auto_fetch_batch_size INTEGER DEFAULT 50 NOT NULL,
    hardcover_auto_fetch_rate_limit REAL DEFAULT 5.0 NOT NULL,
    -- Duplicate notification and auto-resolution settings
    duplicate_detection_enabled SMALLINT DEFAULT 1 NOT NULL,
    duplicate_notifications_enabled SMALLINT DEFAULT 1 NOT NULL,
    duplicate_auto_resolve_enabled SMALLINT DEFAULT 0 NOT NULL,
    duplicate_auto_resolve_strategy TEXT DEFAULT 'newest' NOT NULL,
    duplicate_auto_resolve_cooldown_minutes INTEGER DEFAULT 0 NOT NULL,  -- 0 = disabled, >0 = minutes between auto-resolutions
    duplicate_format_priority TEXT DEFAULT '{"EPUB":100,"KEPUB":95,"AZW3":90,"MOBI":80,"AZW":75,"PDF":60,"TXT":40,"CBZ":35,"CBR":35,"FB2":30,"DJVU":25,"HTML":20,"RTF":15,"DOC":10,"DOCX":10}' NOT NULL,
    duplicate_rank_converted_as_source SMALLINT DEFAULT 0 NOT NULL,  -- 1 = a format CWA converted ranks as the format it came from
    hold_new_books SMALLINT DEFAULT 0 NOT NULL,  -- 1 = books ingest adds stay hidden until approved on the Review page
    prevent_exact_duplicate_imports SMALLINT DEFAULT 0 NOT NULL,  -- 1 = skip an upload whose exact bytes (SHA-256) were imported before
    skip_same_hardcover_id SMALLINT DEFAULT 0 NOT NULL,  -- 1 = with automerge 'ignore', skip an EPUB whose hardcover-id a book in the same language has
    -- Duplicate scanning performance settings
    duplicate_detection_use_sql SMALLINT DEFAULT 1 NOT NULL, -- Enable SQL prefilter for hybrid by default
    duplicate_scan_method TEXT DEFAULT 'hybrid' NOT NULL, -- Use hybrid prefilter by default
    duplicate_scan_enabled SMALLINT DEFAULT 1 NOT NULL,
    duplicate_scan_frequency TEXT DEFAULT 'after_import' NOT NULL,
    duplicate_scan_cron TEXT DEFAULT '' NOT NULL,
    duplicate_scan_hour INTEGER DEFAULT 3 NOT NULL,
    duplicate_scan_chunk_size INTEGER DEFAULT 5000 NOT NULL,
    duplicate_scan_debounce_seconds INTEGER DEFAULT 60 NOT NULL
);

-- Persisted scheduled jobs (initial focus: auto-send). Rows remain until dispatched or manually cleared.
CREATE TABLE IF NOT EXISTS cwa_scheduled_jobs(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    job_type TEXT NOT NULL,                     -- e.g., 'auto_send'
    book_id INTEGER,
    user_id INTEGER,
    username TEXT,
    title TEXT,
    scheduler_job_id TEXT DEFAULT '',           -- APScheduler job id for cancellation
    run_at_utc TEXT NOT NULL,                  -- ISO8601 UTC timestamp
    created_at_utc TEXT NOT NULL,              -- ISO8601 UTC timestamp
    state TEXT NOT NULL DEFAULT 'scheduled',   -- 'scheduled' | 'dispatched' | 'cancelled'
    last_error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cwa_user_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    user_name TEXT,
    event_type TEXT,
    item_id INTEGER,
    item_title TEXT,
    extra_data TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_activity_user ON cwa_user_activity(user_id);
CREATE INDEX IF NOT EXISTS idx_activity_event ON cwa_user_activity(event_type);
CREATE INDEX IF NOT EXISTS idx_activity_time ON cwa_user_activity(timestamp);

-- Hardcover auto-fetch match queue for manual review of ambiguous matches
CREATE TABLE IF NOT EXISTS hardcover_match_queue(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    book_id INTEGER NOT NULL,
    book_title TEXT NOT NULL,
    book_authors TEXT NOT NULL,
    search_query TEXT NOT NULL,
    hardcover_results TEXT NOT NULL,              -- JSON array of MetaRecord candidates
    confidence_scores TEXT NOT NULL,              -- JSON array of [score, reason] tuples
    created_at TEXT NOT NULL,
    reviewed INTEGER DEFAULT 0 NOT NULL,          -- 0=pending, 1=reviewed
    selected_result_id TEXT DEFAULT NULL,         -- Hardcover ID if manually selected
    review_action TEXT DEFAULT NULL,              -- 'accept', 'reject', 'skip', 'auto', 'not_found'
    reviewed_at TEXT DEFAULT NULL,
    reviewed_by TEXT DEFAULT NULL
);
CREATE INDEX IF NOT EXISTS idx_hardcover_queue_book ON hardcover_match_queue(book_id);
CREATE INDEX IF NOT EXISTS idx_hardcover_queue_reviewed ON hardcover_match_queue(reviewed);

-- Stats for hardcover auto-fetch operations
CREATE TABLE IF NOT EXISTS hardcover_auto_fetch_stats(
    id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    timestamp TEXT NOT NULL,
    books_processed INTEGER DEFAULT 0 NOT NULL,
    auto_matched INTEGER DEFAULT 0 NOT NULL,
    queued_for_review INTEGER DEFAULT 0 NOT NULL,
    skipped_no_results INTEGER DEFAULT 0 NOT NULL,
    errors INTEGER DEFAULT 0 NOT NULL,
    avg_confidence REAL DEFAULT 0.0 NOT NULL
);

-- Duplicate detection cache table
CREATE TABLE IF NOT EXISTS cwa_duplicate_cache (
    id INTEGER PRIMARY KEY CHECK (id = 1),  -- Singleton table, only one row
    scan_timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    duplicate_groups_json TEXT,  -- JSON serialized duplicate groups
    total_count INTEGER DEFAULT 0,
    scan_pending INTEGER DEFAULT 1,  -- 1=needs scan, 0=cache valid
    last_scanned_book_id INTEGER DEFAULT 0,  -- Track last scanned book for incremental updates
    scan_duration_seconds REAL DEFAULT 0,  -- Performance tracking
    scan_method_used TEXT DEFAULT 'python'  -- Track which method was used: 'sql', 'python', 'hybrid'
);

-- Insert default row for cache table
INSERT OR IGNORE INTO cwa_duplicate_cache (id, scan_pending) VALUES (1, 1);

-- Persisted duplicate key index for bounded duplicate-cache maintenance.
CREATE TABLE IF NOT EXISTS cwa_duplicate_book_keys (
    book_id INTEGER PRIMARY KEY,
    normalized_title TEXT NOT NULL DEFAULT '',
    normalized_author TEXT NOT NULL DEFAULT '',
    normalized_language TEXT NOT NULL DEFAULT '',
    normalized_series TEXT NOT NULL DEFAULT '',
    normalized_publisher TEXT NOT NULL DEFAULT '',
    format_signature TEXT NOT NULL DEFAULT '',
    duplicate_key TEXT NOT NULL,
    criteria_fingerprint TEXT NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_cwa_duplicate_book_keys_key
    ON cwa_duplicate_book_keys(criteria_fingerprint, duplicate_key);

-- Auto-resolution audit log
CREATE TABLE IF NOT EXISTS cwa_duplicate_resolutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    group_hash TEXT NOT NULL,
    group_title TEXT,
    group_author TEXT,
    kept_book_id INTEGER NOT NULL,
    deleted_book_ids TEXT NOT NULL,  -- JSON array of deleted IDs
    strategy TEXT NOT NULL,  -- 'newest', 'highest_quality_format', 'most_metadata', 'largest_file_size'
    trigger_type TEXT NOT NULL,  -- 'manual', 'scheduled', 'automatic'
    backed_up INTEGER DEFAULT 1,  -- 1=yes, 0=no
    user_id INTEGER,  -- NULL for automatic, admin user ID for manual
    notes TEXT
);

CREATE INDEX IF NOT EXISTS idx_duplicate_resolutions_timestamp ON cwa_duplicate_resolutions(timestamp);
CREATE INDEX IF NOT EXISTS idx_duplicate_resolutions_group_hash ON cwa_duplicate_resolutions(group_hash);

-- What automatic metadata fetching did to each book, for the "Filled by" line, Undo and
-- skipping books already tried (cps/services/metadata_history.py).
CREATE TABLE IF NOT EXISTS cwa_metadata_fetches(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    book_uuid TEXT DEFAULT '' NOT NULL,
    title TEXT DEFAULT '' NOT NULL,
    fetched_at REAL NOT NULL,
    source TEXT DEFAULT 'import' NOT NULL,
    outcome TEXT NOT NULL,
    providers TEXT DEFAULT '[]' NOT NULL,
    changes TEXT DEFAULT '[]' NOT NULL,
    matches TEXT DEFAULT '[]' NOT NULL,
    closest TEXT,
    undone_at REAL
);
CREATE INDEX IF NOT EXISTS idx_cwa_metadata_fetches_book ON cwa_metadata_fetches(book_id, fetched_at);

-- Fetching metadata again for chosen books (cps/services/metadata_refresh.py): what was asked
-- for, and how each book went. A book without an outcome is still waiting.
CREATE TABLE IF NOT EXISTS cwa_metadata_refreshes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT DEFAULT '' NOT NULL,
    replaces INTEGER DEFAULT 0 NOT NULL,
    fields TEXT NOT NULL,
    stopped_at REAL
);
CREATE TABLE IF NOT EXISTS cwa_metadata_refresh_books(
    run_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    book_uuid TEXT DEFAULT '' NOT NULL,
    outcome TEXT,
    fetch_id INTEGER,
    tries INTEGER DEFAULT 0 NOT NULL,
    PRIMARY KEY (run_id, position)
);

-- Books the repair page lists, but an admin marked as correct. It counts while the book
-- has this title and these authors (JSON).
CREATE TABLE IF NOT EXISTS cwa_metadata_repair_kept(
    book_id INTEGER NOT NULL,
    book_uuid TEXT DEFAULT '' NOT NULL,
    named TEXT NOT NULL,
    PRIMARY KEY (book_id, book_uuid)
);

-- SHA-256 of each file ingest imported, taken before conversion or metadata
-- changes, and the book it became. Used by prevent_exact_duplicate_imports.
CREATE TABLE IF NOT EXISTS cwa_original_uploads(
    library_uuid TEXT NOT NULL,
    book_id INTEGER NOT NULL,
    book_uuid TEXT NOT NULL,
    format TEXT NOT NULL,
    original_sha256 TEXT NOT NULL,
    original_size INTEGER NOT NULL,
    filename TEXT DEFAULT "" NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(library_uuid, original_sha256, book_uuid, format)
);
CREATE INDEX IF NOT EXISTS idx_cwa_original_uploads_sha ON cwa_original_uploads(original_sha256);

-- Every file seen in the originals folder (scripts/kept_originals.py), so a file that
-- stays there is imported once. path is relative to that folder.
CREATE TABLE IF NOT EXISTS cwa_kept_originals(
    path TEXT PRIMARY KEY NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT DEFAULT "" NOT NULL,     -- of the content last imported, empty until a skipped file is hashed
    status TEXT NOT NULL,                -- 'imported' | 'failed' | 'skipped' | 'same' | 'changed' | 'again'
    copy_path TEXT DEFAULT "" NOT NULL,  -- the copy in the ingest folder until ingest has taken it
    seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_cwa_kept_originals_sha ON cwa_kept_originals(sha256);
CREATE INDEX IF NOT EXISTS idx_cwa_kept_originals_size ON cwa_kept_originals(size);
CREATE INDEX IF NOT EXISTS idx_cwa_kept_originals_status ON cwa_kept_originals(status);
CREATE INDEX IF NOT EXISTS idx_cwa_kept_originals_copy ON cwa_kept_originals(copy_path) WHERE copy_path != '';
-- What scripts/shared_originals.py made of the library's copy of each original, so that
-- each is looked at once.
CREATE TABLE IF NOT EXISTS cwa_shared_originals(
    sha256 TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL,                  -- 'clone' | 'hard' | 'none'
    size INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cwa_kept_originals_state(
    key TEXT PRIMARY KEY NOT NULL,
    value TEXT NOT NULL
);

-- What incoming tags, series, publishers and languages become (scripts/value_rules.py).
-- source_key is the name folded for comparing, targets a JSON list, empty to leave it out.
CREATE TABLE IF NOT EXISTS cwa_value_rules(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    field TEXT NOT NULL,
    source TEXT NOT NULL,
    source_key TEXT NOT NULL,
    targets TEXT DEFAULT '[]' NOT NULL,
    hits INTEGER DEFAULT 0 NOT NULL,     -- values it changed on import or lookup
    last_hit REAL,
    created_at REAL NOT NULL,
    created_by TEXT DEFAULT '' NOT NULL,
    UNIQUE(field, source_key)
);
CREATE TABLE IF NOT EXISTS cwa_value_options(
    field TEXT NOT NULL,
    name TEXT NOT NULL,                  -- 'split' | 'known_only'
    value INTEGER DEFAULT 0 NOT NULL,
    PRIMARY KEY (field, name)
);

-- Values "only tags the library already uses" left out, so they can be let in after all.
CREATE TABLE IF NOT EXISTS cwa_value_left_out(
    field TEXT NOT NULL,
    name_key TEXT NOT NULL,
    name TEXT NOT NULL,
    times INTEGER DEFAULT 0 NOT NULL,
    last_at REAL NOT NULL,
    PRIMARY KEY (field, name_key)
);

-- Merges, renames and deletions made across the library, with what undo needs (data is
-- compressed JSON).
CREATE TABLE IF NOT EXISTS cwa_value_changes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    field TEXT NOT NULL,
    kind TEXT NOT NULL,                  -- 'merge' | 'delete' | 'rules'
    summary TEXT DEFAULT '{}' NOT NULL,
    data BLOB NOT NULL,
    books INTEGER DEFAULT 0 NOT NULL,
    library_uuid TEXT DEFAULT '' NOT NULL,
    made_at REAL NOT NULL,
    made_by TEXT DEFAULT '' NOT NULL,
    undone_at REAL,
    undone_books INTEGER
);
CREATE INDEX IF NOT EXISTS idx_cwa_value_changes_library ON cwa_value_changes(library_uuid, field, id);
