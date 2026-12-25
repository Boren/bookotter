# Changelog

All notable changes to BookOtter will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- `transfer.cleanup_sdr_folders` is now off by default: removing a book from the e-reader keeps its reading position and highlights
- **BREAKING**: renamed all Kindle-branded naming to vendor-agnostic "ereader" — API routes (`/api/ereaders`), config keys (`ereaders`, `ereader_sync`, `pipeline.ereader_sync_on_import`), DB columns (`ereader_*`), failure categories (`ereader_unreachable` etc.). Existing installs must run `python -m backend.cli migrate-to-ereader` once (see `docs/specs/2026-08-07-ereader-rename-design.md`); the app refuses to start on unmigrated data. Backups are written as `bookotter.db.bak-ereader` / `config.yaml.bak-ereader`.

### Added
- feat: reading history — minutes read from KOReader's statistics and listened from Audiobookshelf, at `/api/reading/summary` and `/api/reading/days` (off until `reading.enabled` is set)
- feat: automatic Kindle sync — a Settings toggle with interval dropdown (hourly / every 6 hours / daily) replaces the cron-based Schedule page
  - Scheduled runs probe the Kindle first and skip cheaply when it's offline
  - Toggling the setting takes effect immediately, no restart needed
  - Scheduled and manual syncs now share the same concurrency guard

### Removed
- The Schedule page and `/api/schedules` cron CRUD; existing `schedules:` entries in config.yaml are ignored and removed on the next settings save
- feat: pipeline self-heal stage — automatic template renames and EPUB metadata backfill
  - Scanner-linked books now get template filenames and embedded metadata automatically
  - Verify-before-rewrite: EPUBs whose embedded metadata already matches the DB are left untouched
  - New `epub_meta_state` book column tracks synced / drm / failed; bounded retry on failures
  - Renamed or rewritten mirror-set books re-deliver to the Kindle in the same pipeline run
- feat: search UX uplift — interactive search, status badges, wanted page, blocklist
  - Fixed WebSocket broadcasting: all 11 pipeline events now fire in real time
  - Interactive search table with sortable columns (Age, Title, Indexer, Size, Peers, Rejections)
  - Structured rejection system: audiobook, no-seeder, size bounds, blocklist, format checks
  - Automatic Search vs Interactive Search buttons on book detail pages
  - `MISSING` book status for new books from Hardcover sync
  - Wanted page listing all missing books with bulk Search All action
  - Global blocklist: permanently reject releases from search results
  - StatusBadge component showing pipeline state on library cards and book detail
  - Startup backfill converting idle WANTED books to MISSING status

## [0.1.0] - 2025-12-31

### Added
- Web UI with real-time sync progress via WebSocket
- Multi-Kindle device support with individual sync settings
- Scheduled sync support (cron-based)
- Auto-add feature to automatically add books to Readarr
- Docker support with multi-stage builds
- Unraid Community Applications template
- SQLite database for sync history tracking
- Path mapping for containerized Readarr instances

### Features
- **Hardcover Integration**: Sync books from "Want to Read", "Currently Reading", or "Read" lists
- **Readarr Integration**: Two-phase matching (ISBN first, fuzzy title/author fallback)
- **Kindle Transfer**: SFTP transfer over Tailscale with duplicate detection
- **Rich CLI**: Colorful terminal output with progress bars
- **Dual Logging**: Console (simplified) and file (detailed) logging

### Technical
- FastAPI backend with async support
- Vue 3 frontend with Tailwind CSS
- uv package manager for faster Docker builds
- Configurable fuzzy matching threshold
