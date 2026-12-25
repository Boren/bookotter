"""
Reading history: imports KOReader's statistics from the e-reader and listening
sessions from Audiobookshelf, and sums them up for the API.

KOReader keeps the time spent on every page in statistics.sqlite3, so an e-reader
that has been asleep for days only delays the history; nothing is lost.
"""

import logging
import os
import sqlite3
import tempfile
import time
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from backend.clients.audiobookshelf_client import AudiobookshelfClient
from backend.clients.ereader_client import EreaderClient
from backend.config import get_first_real_ereader, load_config
from backend.constants import (
    READING_AUDIOBOOK_INTERVAL_SECONDS,
    READING_CURRENT_DAYS,
    READING_DAY_START_HOUR,
    READING_EVENING_MIN_SECONDS,
    READING_EVENING_START_HOUR,
    READING_SESSION_GAP_SECONDS,
)
from backend.database import SessionLocal
from backend.models.book import Book
from backend.models.reading import ReadingSession
from backend.utils.similarity import author_surname_match, normalize_for_match

logger = logging.getLogger(__name__)

EREADER = "ereader"
AUDIOBOOK = "audiobook"
FINISHED = 0.98  # the last pages are often notes and adverts

PageRow = tuple[str, str | None, str | None, int, int, int, int]


def local_tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TZ") or "UTC")


def reading_day(ts: float, tz: ZoneInfo) -> date:
    """The day a moment belongs to: before 04:00 it is still the evening before."""
    local = datetime.fromtimestamp(ts, tz)
    return local.date() - timedelta(days=1) if local.hour < READING_DAY_START_HOUR else local.date()


def is_evening(ts: float, tz: ZoneInfo) -> bool:
    hour = datetime.fromtimestamp(ts, tz).hour
    return hour >= READING_EVENING_START_HOUR or hour < READING_DAY_START_HOUR


# ─── Import ───────────────────────────────────────────────────────────────────


def read_statistics(path: str) -> list[PageRow]:
    """Read page timings from a copy of KOReader's statistics.sqlite3. Raises if the copy is damaged."""
    conn = sqlite3.connect(path)
    try:
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("the copied statistics file is damaged")
        return conn.execute(
            """SELECT b.title, b.authors, b.md5, p.page, p.start_time, p.duration, p.total_pages
               FROM page_stat_data p JOIN book b ON b.id = p.id_book
               WHERE p.duration > 0 AND p.start_time > 0
               ORDER BY p.start_time"""
        ).fetchall()
    finally:
        conn.close()


def sessions_from_pages(rows: Iterable[PageRow], tz: ZoneInfo) -> list[ReadingSession]:
    """Join page timings (oldest first) into sessions: same book, same day, no long pause."""
    sessions: list[ReadingSession] = []
    book_key = None
    for title, authors, md5, page, start, duration, total_pages in rows:
        key = (title, authors, md5)
        day = reading_day(start, tz).isoformat()
        current = sessions[-1] if sessions else None
        if (
            current is None
            or key != book_key
            or day != current.day
            or start - current.ended_at > READING_SESSION_GAP_SECONDS
        ):
            author = ", ".join(a.strip() for a in (authors or "").split("\n") if a.strip())
            current = ReadingSession(
                source=EREADER,
                external_id=f"{start}:{md5 or title}"[:100],
                title=(title or "Unknown")[:500],
                author=author[:500] if author and author != "N/A" else None,
                started_at=start,
                ended_at=start,
                seconds=0,
                evening_seconds=0,
                day=day,
            )
            sessions.append(current)
            book_key = key
        current.ended_at = max(current.ended_at, start + duration)
        current.seconds += duration
        if is_evening(start, tz):
            current.evening_seconds += duration
        if total_pages:
            current.progress = min(1.0, page / total_pages)
    return sessions


def store_ereader_sessions(db: Session, sessions: list[ReadingSession]) -> int:
    """Replace e-reader history from the first imported session on.

    Older rows stay, so history survives a KOReader reset or a new e-reader.
    """
    if not sessions:
        return 0
    first = min(s.started_at for s in sessions)
    db.query(ReadingSession).filter(ReadingSession.source == EREADER, ReadingSession.started_at >= first).delete()
    db.add_all(sessions)
    db.commit()
    return len(sessions)


def store_audiobook_sessions(db: Session, raw: list[dict], tz: ZoneInfo) -> int:
    """Add or update Audiobookshelf sessions. A session grows while he listens, so known ones are updated."""
    known = {s.external_id: s for s in db.query(ReadingSession).filter(ReadingSession.source == AUDIOBOOK)}
    stored = 0
    for item in raw:
        seconds = int(item.get("timeListening") or 0)
        started_ms = item.get("startedAt")
        if not item.get("id") or not started_ms or seconds <= 0 or item.get("mediaType", "book") != "book":
            continue
        started = int(started_ms / 1000)
        row = known.get(item["id"])
        if row is None:
            row = ReadingSession(source=AUDIOBOOK, external_id=item["id"], evening_seconds=0)
            known[item["id"]] = row
            db.add(row)
        duration = item.get("duration") or 0
        row.title = (item.get("displayTitle") or "Unknown")[:500]
        row.author = (item.get("displayAuthor") or None) and item["displayAuthor"][:500]
        row.started_at = started
        # When the player last checked in, which can be hours after he stopped.
        row.ended_at = max(started, int((item.get("updatedAt") or started_ms) / 1000))
        row.seconds = seconds
        row.day = reading_day(started, tz).isoformat()
        row.progress = min(1.0, (item.get("currentTime") or 0) / duration) if duration else None
        stored += 1
    db.commit()
    return stored


class ReadingSync:
    """Scheduled import. Every run is cheap when the e-reader sleeps or nothing has changed."""

    def __init__(self):
        self._seen: tuple[int, int] | None = None
        self._audiobooks_checked = 0.0
        self.ereader_synced_at: int | None = None
        self.audiobooks_synced_at: int | None = None
        self._failing: set[str] = set()

    def run(self) -> None:
        config = load_config()
        reading = config.get("reading", {})
        if not reading.get("enabled"):
            return
        self._guard(EREADER, lambda: self._sync_ereader(config))
        if time.monotonic() - self._audiobooks_checked >= READING_AUDIOBOOK_INTERVAL_SECONDS or (
            not self._audiobooks_checked
        ):
            self._audiobooks_checked = time.monotonic()
            self._guard(AUDIOBOOK, lambda: self._sync_audiobooks(reading.get("audiobookshelf", {})))

    def _guard(self, source: str, sync) -> None:
        """One source failing doesn't stop the other, and is logged once, not every minute."""
        try:
            sync()
        except Exception as exc:
            log = logger.debug if source in self._failing else logger.warning
            log("Reading sync (%s) failed: %s", source, exc)
            self._failing.add(source)
        else:
            self._failing.discard(source)

    def _sync_ereader(self, config: dict) -> None:
        ereader = get_first_real_ereader(config)
        if ereader is None:
            return
        client = EreaderClient.from_config(ereader)
        if not client.is_reachable():
            return
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "statistics.sqlite3")
            seen = client.copy_file_if_changed(config["reading"]["statistics_path"], local, self._seen)
            if seen != self._seen:
                sessions = sessions_from_pages(read_statistics(local), local_tz())
                with SessionLocal() as db:
                    count = store_ereader_sessions(db, sessions)
                self._seen = seen
                logger.info("Reading sync: %d reading sessions from the e-reader", count)
        self.ereader_synced_at = int(time.time())

    def _sync_audiobooks(self, cfg: dict) -> None:
        if not cfg.get("base_url") or not cfg.get("api_key"):
            return
        client = AudiobookshelfClient(cfg["base_url"], cfg["api_key"])
        with SessionLocal() as db:
            first_time = db.query(ReadingSession.id).filter(ReadingSession.source == AUDIOBOOK).first() is None
            store_audiobook_sessions(db, client.get_listening_sessions(all_pages=first_time), local_tz())
        self.audiobooks_synced_at = int(time.time())


reading_sync = ReadingSync()


# ─── Summary ──────────────────────────────────────────────────────────────────


def _minutes(seconds: int) -> int:
    return round(seconds / 60)


def day_totals(db: Session, first: date, last: date) -> list[dict]:
    """Minutes per day, first to last. Only reading makes a reading evening; listening is shown beside it."""
    rows = (
        db.query(ReadingSession)
        .filter(ReadingSession.day >= first.isoformat(), ReadingSession.day <= last.isoformat())
        .all()
    )
    out = []
    for offset in range((last - first).days + 1):
        day = (first + timedelta(days=offset)).isoformat()
        read = [s for s in rows if s.day == day and s.source == EREADER]
        evening = sum(s.evening_seconds for s in read)
        out.append(
            {
                "day": day,
                "read_minutes": _minutes(sum(s.seconds for s in read)),
                "listened_minutes": _minutes(sum(s.seconds for s in rows if s.day == day and s.source == AUDIOBOOK)),
                "evening_minutes": _minutes(evening),
                "reading_evening": evening >= READING_EVENING_MIN_SECONDS,
            }
        )
    return out


def find_book(books: list[Book], title: str, author: str | None) -> Book | None:
    """The library book for a title from KOReader or Audiobookshelf, where a subtitle may be missing on one side."""

    def forms(text: str) -> tuple[str, str]:
        return normalize_for_match(text), normalize_for_match(text.split(":")[0])

    full, short = forms(title)
    candidates = []
    for book in books:
        book_full, book_short = forms(book.title)
        if not full or not book_full or not (full == book_full or full == book_short or short == book_full):
            continue
        if author and book.author and not author_surname_match(author.split(", "), [book.author.name]):
            # "Last, First" can't be told from two authors, so try it whole as well
            if not author_surname_match([author], [book.author.name]):
                continue
        candidates.append((full != book_full, book.hardcover_status is None, book.id, book))
    return min(candidates)[-1] if candidates else None


def _book_info(book: Book) -> dict:
    return {
        "title": book.title,
        "author": book.author.name if book.author else None,
        "cover_url": book.cover_url,
        "series": book.series_name,
        "series_position": book.series_position,
    }


def build_summary(db: Session, day: date, evenings_goal: int) -> dict:
    """What was read and listened to on a day, how its week stands, the current books and what's next."""
    monday = day - timedelta(days=day.weekday())
    week = day_totals(db, monday, day)
    sessions = (
        db.query(ReadingSession).filter(ReadingSession.day == day.isoformat()).order_by(ReadingSession.started_at).all()
    )
    current, matched = _current_books(db, day)
    return {
        "day": {
            **week[-1],
            "sessions": [
                {
                    "kind": "read" if s.source == EREADER else "listen",
                    "title": s.title,
                    "author": s.author,
                    "start": s.started_at * 1000,
                    "end": s.ended_at * 1000,
                    "minutes": _minutes(s.seconds),
                    "progress": s.progress,
                }
                for s in sessions
            ],
        },
        "week": {
            "evenings": sum(d["reading_evening"] for d in week),
            "goal": evenings_goal,
            "read_minutes": sum(d["read_minutes"] for d in week),
            "listened_minutes": sum(d["listened_minutes"] for d in week),
        },
        "current": current,
        "next": _next_books(db, matched),
        "synced": {"ereader": reading_sync.ereader_synced_at, "audiobooks": reading_sync.audiobooks_synced_at},
    }


def _current_books(db: Session, day: date) -> tuple[list[dict], list[Book]]:
    """Unfinished books opened lately, the latest first, with the library books they match."""
    since = (day - timedelta(days=READING_CURRENT_DAYS)).isoformat()
    rows = (
        db.query(ReadingSession)
        .filter(ReadingSession.day >= since, ReadingSession.day <= day.isoformat())
        .order_by(ReadingSession.started_at.desc())
        .all()
    )
    library = db.query(Book).all()
    current, matched, seen = [], [], set()
    for latest in rows:
        key = (latest.source, latest.title)
        if key in seen:
            continue
        seen.add(key)
        seconds = sum(s.seconds for s in rows if (s.source, s.title) == key)
        book = find_book(library, latest.title, latest.author)
        # A glance at a book or a file that isn't one doesn't make it current.
        if seconds < READING_EVENING_MIN_SECONDS or (latest.progress or 0) >= FINISHED:
            continue
        if book is not None and book.hardcover_status == "read":
            continue
        info = _book_info(book) if book else {"title": latest.title, "author": latest.author, "cover_url": None}
        current.append(
            {
                **info,
                "kind": "read" if latest.source == EREADER else "listen",
                "progress": latest.progress,
                "last_at": latest.ended_at * 1000,
            }
        )
        if book is not None:
            matched.append(book)
    return current[:4], matched


def _next_books(db: Session, current: list[Book], limit: int = 5) -> list[dict]:
    """The next book in each series he is in, then the newest on the want-to-read shelf."""
    current_ids = {b.id for b in current}
    wanted = [
        b
        for b in db.query(Book).filter(Book.hardcover_status == "want_to_read").order_by(Book.created_at.desc())
        if b.id not in current_ids
    ]
    picks: list[Book] = []
    for book in current:
        if not book.series_name or book.series_position is None:
            continue
        later = [
            b for b in wanted if b.series_name == book.series_name and (b.series_position or 0) > book.series_position
        ]
        if later:
            picks.append(min(later, key=lambda b: b.series_position or 0))
    picks += [b for b in wanted if b not in picks]
    return [_book_info(b) for b in dict.fromkeys(picks)][:limit]
