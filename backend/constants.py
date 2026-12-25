"""
Pipeline constants — retry/timeout/threshold values.

By design, these are CODE CONSTANTS only (not configuration file fields).
All retry/timeout/threshold values live here; importing services use these.
"""

from typing import Final

# ─── Hardcover API ─────────────────────────────────────────────────────────────
HARDCOVER_RETRY_ATTEMPTS: Final[int] = 3
HARDCOVER_TIMEOUT: Final[int] = 30  # seconds
HARDCOVER_RATE_LIMIT_DELAY: Final[float] = 1.0  # seconds between requests

# ─── Prowlarr ──────────────────────────────────────────────────────────────────
PROWLARR_RETRY_ATTEMPTS: Final[int] = 3
PROWLARR_TIMEOUT: Final[int] = 30  # seconds

# ─── qBittorrent ───────────────────────────────────────────────────────────────
QBIT_RETRY_ATTEMPTS: Final[int] = 3
QBIT_TIMEOUT: Final[int] = 30  # seconds

# ─── E-reader / SSH ──────────────────────────────────────────────────────────────
EREADER_RETRY_ATTEMPTS: Final[int] = 3
EREADER_SSH_TIMEOUT: Final[int] = 10  # seconds — connection timeout
EREADER_PROBE_TIMEOUT: Final[int] = 3  # seconds — cheap TCP reachability probe
EREADER_TRANSFER_TIMEOUT: Final[int] = 300  # seconds — 5 min for large EPUBs
EREADER_DELIVERY_TIMEOUT_DAYS: Final[int] = 14  # days before marking SKIPPED

# ─── Reading history ──────────────────────────────────────────────────────────────
READING_POLL_INTERVAL_SECONDS: Final[int] = 60  # e-readers are awake for minutes at a time
READING_AUDIOBOOK_INTERVAL_SECONDS: Final[int] = 600
READING_SESSION_GAP_SECONDS: Final[int] = 600  # a longer pause starts a new session
READING_DAY_START_HOUR: Final[int] = 4  # reading before 04:00 belongs to the evening before
READING_EVENING_START_HOUR: Final[int] = 17
READING_EVENING_MIN_SECONDS: Final[int] = 600  # 10 minutes make a reading evening
READING_CURRENT_DAYS: Final[int] = 60  # a book untouched for longer isn't current

# ─── Download / Stall ──────────────────────────────────────────────────────────
DOWNLOAD_STALL_THRESHOLD_MIN: Final[int] = 30  # minutes without progress
DOWNLOAD_TOTAL_TIMEOUT_HOURS: Final[int] = 24  # hard ceiling for any download

# ─── Pipeline / Retry ──────────────────────────────────────────────────────────
PIPELINE_AUTO_RETRY_ATTEMPTS: Final[int] = 3  # max auto-retries before PERMANENT_FAILED
RETRY_BASE_DELAY: Final[float] = 2.0  # seconds — first backoff interval
RETRY_MAX_DELAY: Final[float] = 60.0  # seconds — backoff ceiling

# ─── Reconciliation ────────────────────────────────────────────────────────────
RECONCILE_INTERVAL_MIN: Final[int] = 15  # minutes between reconciliation runs
PIPELINE_LOCK_STALE_THRESHOLD_HOURS: Final[int] = 1  # hours before stale lock is cleared

# ─── EPUB / Content Verification ───────────────────────────────────────────────
EPUB_TITLE_SIMILARITY_THRESHOLD: Final[float] = 0.75  # below this → low_confidence
EPUB_AUTHOR_MATCH_REQUIRED: Final[bool] = False  # if True, author match alone triggers accept

# ─── Import / Filesystem ───────────────────────────────────────────────────────
MAX_FILENAME_LENGTH: Final[int] = 200  # characters — truncate longer filenames
TMP_FILE_MAX_AGE_HOURS: Final[int] = 1  # hours — delete orphan .tmp files older than this
MAX_COLLISION_ATTEMPTS: Final[int] = 99  # max versioned suffix: (1), (2), ..., (99)

# ─── Search / Filtering ────────────────────────────────────────────────────────
SEARCH_MIN_SIZE_MB: Final[int] = 1  # MB — reject results smaller than this
SEARCH_MAX_SIZE_MB: Final[int] = 500  # MB — reject results larger than this

# ─── RSS Sync ──────────────────────────────────────────────────────────────────
RSS_DEFAULT_MAX_AGE_DAYS: Final[int] = 3  # Newznab ?maxage=N parameter
RSS_DEFAULT_LIMIT: Final[int] = 100  # Newznab ?limit=N parameter
RSS_CAPS_CACHE_SECONDS: Final[int] = 3600  # caps cache TTL (1 hour)
RSS_CLEANUP_RETENTION_DAYS: Final[int] = 60  # delete rss_seen_item rows older than this
RSS_HTTP_TIMEOUT_SECONDS: Final[int] = 30  # HTTP request timeout
RSS_DEFAULT_CRON: Final[str] = "*/15 * * * *"  # default polling interval

# ─── Self-Heal (library rename + metadata backfill) ────────────────────────────
SELF_HEAL_INTERVAL_SECONDS: Final[int] = 300  # min seconds between self-heal scans
SELF_HEAL_META_BATCH_SIZE: Final[int] = 50  # max EPUB verify/rewrites per run
SELF_HEAL_META_MAX_ATTEMPTS: Final[int] = 3  # failed writes before state="failed"
