"""Tests for the reading history: import from KOReader and Audiobookshelf, and the summary."""

import os
import sqlite3
from datetime import date, datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.services.reading_service as reading
from backend.clients.audiobookshelf_client import AudiobookshelfClient
from backend.clients.ereader_client import EreaderClient
from backend.database import Base, get_db
from backend.main import app
from backend.models.book import Author, Book
from backend.models.reading import ReadingSession

OSLO = ZoneInfo("Europe/Oslo")
SUNDAY = date(2026, 12, 20)


def ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=OSLO).timestamp())


def pages(
    start: str, count: int, title="The Blade Itself", author="Joe Abercrombie", first=100, seconds=60, total=1000
):
    return [(title, author, "md5", first + i, ts(start) + i * seconds, seconds, total) for i in range(count)]


def audio(id="a1", start="2026-12-20T13:00", seconds=1500, **over):
    return {
        "id": id,
        "mediaType": "book",
        "displayTitle": "This Inevitable Ruin",
        "displayAuthor": "Matt Dinniman",
        "startedAt": ts(start) * 1000,
        "updatedAt": (ts(start) + 9000) * 1000,
        "timeListening": seconds,
        "duration": 100_000,
        "currentTime": 70_000,
        **over,
    }


def add_book(db, title, author="Joe Abercrombie", **over):
    row = db.query(Author).filter(Author.name == author).first() or Author(name=author)
    book = Book(title=title, author=row, hardcover_id=f"hc-{title}", status="imported", **over)
    db.add(book)
    db.commit()
    return book


@pytest.fixture(autouse=True)
def oslo(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Oslo")


class TestSessions:
    def test_a_long_pause_another_book_or_a_new_day_starts_a_session(self):
        rows = (
            pages("2026-12-20T20:00", 5)
            + pages("2026-12-20T20:10", 5, first=105)  # five minutes later: the same session
            + pages("2026-12-20T21:00", 2, first=110)
            + pages("2026-12-20T21:02", 2, title="Other")
            + pages("2026-12-21T03:59", 2, first=112)
        )
        sessions = reading.sessions_from_pages(rows, OSLO)
        assert [(s.title, s.seconds, s.day) for s in sessions] == [
            ("The Blade Itself", 600, "2026-12-20"),
            ("The Blade Itself", 120, "2026-12-20"),
            ("Other", 120, "2026-12-20"),
            ("The Blade Itself", 60, "2026-12-20"),  # 03:59 is still the evening before
            ("The Blade Itself", 60, "2026-12-21"),
        ]
        assert sessions[0].progress == pytest.approx(0.109)

    def test_only_time_from_17_to_04_counts_towards_the_evening(self):
        [session] = reading.sessions_from_pages(pages("2026-12-20T16:55", 10), OSLO)
        assert (session.seconds, session.evening_seconds) == (600, 300)

    def test_the_clock_change_keeps_a_night_together(self):
        # 25 October 2026: 02:59 is followed by 02:00
        sessions = reading.sessions_from_pages(pages("2026-10-25T01:50", 90), OSLO)
        assert [s.day for s in sessions] == ["2026-10-24"]
        assert sessions[0].evening_seconds == 5400


class TestStore:
    def test_importing_again_changes_nothing_and_older_history_survives_a_reset(self, db_session):
        old, new = pages("2026-11-01T20:00", 3), pages("2026-12-20T20:00", 3)
        for _ in range(2):
            reading.store_ereader_sessions(db_session, reading.sessions_from_pages(old + new, OSLO))
        assert db_session.query(ReadingSession).count() == 2
        reading.store_ereader_sessions(db_session, reading.sessions_from_pages(pages("2026-12-20T20:00", 9), OSLO))
        assert [s.seconds for s in db_session.query(ReadingSession).order_by(ReadingSession.started_at)] == [180, 540]
        reading.store_ereader_sessions(db_session, [])
        assert db_session.query(ReadingSession).count() == 2

    def test_a_listening_session_that_grew_is_updated(self, db_session):
        reading.store_audiobook_sessions(db_session, [audio(seconds=100), audio("empty", seconds=0)], OSLO)
        reading.store_audiobook_sessions(db_session, [audio(seconds=1500), audio("pod", mediaType="podcast")], OSLO)
        [row] = db_session.query(ReadingSession).all()
        assert (row.seconds, row.day, row.progress) == (1500, "2026-12-20", 0.7)


class TestSummary:
    def test_listening_is_shown_but_never_makes_a_reading_evening(self, db_session):
        rows = pages("2026-12-18T23:00", 25) + pages("2026-12-19T20:00", 9) + pages("2026-12-20T09:00", 30)
        reading.store_ereader_sessions(db_session, reading.sessions_from_pages(rows, OSLO))
        reading.store_audiobook_sessions(db_session, [audio(start="2026-12-20T20:00", seconds=3600)], OSLO)
        summary = reading.build_summary(db_session, SUNDAY, 4)
        assert summary["week"] == {"evenings": 1, "goal": 4, "read_minutes": 64, "listened_minutes": 60}
        assert summary["day"]["reading_evening"] is False
        assert (summary["day"]["read_minutes"], summary["day"]["listened_minutes"]) == (30, 60)
        assert [(s["kind"], s["minutes"]) for s in summary["day"]["sessions"]] == [("read", 30), ("listen", 60)]

    def test_current_books_and_the_next_in_the_series(self, db_session):
        add_book(
            db_session,
            "The Blade Itself",
            hardcover_status="currently_reading",
            series_name="First Law",
            series_position=1,
        )
        add_book(
            db_session, "Last Argument", hardcover_status="want_to_read", series_name="First Law", series_position=3
        )
        add_book(
            db_session,
            "Before They Are Hanged",
            hardcover_status="want_to_read",
            series_name="First Law",
            series_position=2,
        )
        add_book(db_session, "Foundation", "Isaac Asimov", hardcover_status="want_to_read")
        add_book(db_session, "Morning Star", "Pierce Brown", hardcover_status="read")
        rows = (
            pages("2026-12-01T20:00", 20, title="Morning Star: Book III", author="Pierce Brown")
            + pages("2026-12-02T20:00", 20, title="Done", first=980)
            + pages("2026-12-03T20:00", 2, title="A README", author="N/A")
            + pages("2026-12-20T20:00", 20)
        )
        reading.store_ereader_sessions(db_session, reading.sessions_from_pages(rows, OSLO))
        summary = reading.build_summary(db_session, SUNDAY, 4)
        assert [b["title"] for b in summary["current"]] == ["The Blade Itself"]
        assert [b["title"] for b in summary["next"]] == ["Before They Are Hanged", "Foundation", "Last Argument"]

    def test_find_book_allows_a_missing_subtitle_but_not_a_shared_series_prefix(self, db_session):
        arthas = add_book(db_session, "World of Warcraft: Arthas", "Christie Golden")
        sleep = add_book(db_session, "Why We Sleep: Unlocking the Power", "Matthew Walker")
        books = [arthas, sleep]
        assert reading.find_book(books, "Why We Sleep", "Walker, Matthew") is sleep
        assert reading.find_book(books, "World of Warcraft: Illidan", "Christie Golden") is None
        assert reading.find_book(books, "Why We Sleep", "Someone Else") is None


class TestSync:
    def config(self, **reading_config):
        return {
            "ereaders": [{"id": "k", "hostname": "kindle"}],
            "reading": {"enabled": True, "statistics_path": "/stats", "audiobookshelf": {}, **reading_config},
        }

    @pytest.fixture
    def sync(self, db_session):
        with patch.object(reading, "SessionLocal", sessionmaker(bind=db_session.get_bind())):
            yield reading.ReadingSync()

    def copy(self, remote, local, seen=None):
        conn = sqlite3.connect(local)
        conn.execute("CREATE TABLE book (id INTEGER PRIMARY KEY, title, authors, md5)")
        conn.execute("CREATE TABLE page_stat_data (id_book, page, start_time, duration, total_pages)")
        conn.execute("INSERT INTO book VALUES (1, 'The Blade Itself', 'Joe Abercrombie', 'md5')")
        conn.execute("INSERT INTO page_stat_data VALUES (1, 5, ?, 60, 100)", (ts("2026-12-20T20:00"),))
        conn.commit()
        conn.close()
        return (1, 2)

    def test_off_by_default_nothing_is_contacted(self, sync):
        with (
            patch.object(reading, "load_config", return_value={**self.config(enabled=False)}),
            patch.object(EreaderClient, "is_reachable") as reachable,
        ):
            sync.run()
        reachable.assert_not_called()

    def test_imports_when_awake_and_skips_an_unchanged_file(self, sync, db_session):
        with (
            patch.object(reading, "load_config", return_value=self.config()),
            patch.object(EreaderClient, "is_reachable", return_value=True),
            patch.object(EreaderClient, "copy_file_if_changed", side_effect=self.copy) as copy,
        ):
            sync.run()
            assert db_session.query(ReadingSession).count() == 1
            copy.side_effect = lambda remote, local, seen: seen
            sync.run()
        assert copy.call_args.args[2] == (1, 2)
        assert sync.ereader_synced_at

    def test_a_damaged_copy_is_not_stored_and_is_tried_again(self, sync, db_session):
        def damaged(remote, local, seen=None):
            with open(local, "wb") as f:
                f.write(b"SQLite format 3\x00" + os.urandom(4000))
            return (1, 2)

        with (
            patch.object(reading, "load_config", return_value=self.config()),
            patch.object(EreaderClient, "is_reachable", return_value=True),
            patch.object(EreaderClient, "copy_file_if_changed", side_effect=damaged) as copy,
        ):
            sync.run()
            assert sync.ereader_synced_at is None
            copy.side_effect = self.copy
            sync.run()
        assert db_session.query(ReadingSession).count() == 1

    def test_audiobooks_are_read_even_when_the_ereader_fails(self, sync, db_session):
        config = self.config(audiobookshelf={"base_url": "http://abs", "api_key": "k"})
        with (
            patch.object(reading, "load_config", return_value=config),
            patch.object(EreaderClient, "is_reachable", side_effect=OSError("boom")),
            patch.object(AudiobookshelfClient, "get_listening_sessions", return_value=[audio()]) as get,
        ):
            sync.run()
            sync.run()
        get.assert_called_once_with(all_pages=True)
        assert db_session.query(ReadingSession).one().source == "audiobook"


class TestAudiobookshelfClient:
    @pytest.mark.parametrize(("all_pages", "expected"), [(False, ["a"]), (True, ["a", "b"])])
    def test_reads_the_latest_page_or_all_of_them(self, all_pages, expected):
        def get(session, url, params, timeout):
            assert url == "http://abs/api/me/listening-sessions"
            assert session.headers["Authorization"] == "Bearer key"
            return MagicMock(json=lambda: {"numPages": 2, "sessions": [{"id": "ab"[params["page"]]}]})

        with patch("requests.Session.get", autospec=True, side_effect=get):
            sessions = AudiobookshelfClient("http://abs/", "key").get_listening_sessions(all_pages=all_pages)
        assert [s["id"] for s in sessions] == expected


class TestCopyFile:
    def client_with(self, versions):
        client = EreaderClient("kindle")
        ssh = MagicMock()
        sftp = ssh.open_sftp.return_value.__enter__.return_value
        sftp.stat.side_effect = [MagicMock(st_mtime=m, st_size=s) for m, s in versions]
        client._create_ssh_client = MagicMock(return_value=ssh)
        return client, sftp, ssh

    def test_copies_once_and_not_again_while_unchanged(self):
        client, sftp, ssh = self.client_with([(1, 10), (1, 10), (1, 10)])
        seen = client.copy_file_if_changed("/r", "/l")
        assert client.copy_file_if_changed("/r", "/l", seen) == (1, 10)
        sftp.get.assert_called_once_with("/r", "/l")
        assert ssh.close.call_count == 2

    def test_refuses_a_file_that_changed_during_the_copy(self):
        client, _, ssh = self.client_with([(1, 10), (2, 11)])
        with pytest.raises(OSError, match="changed"):
            client.copy_file_if_changed("/r", "/l")
        ssh.close.assert_called_once()


class TestRoutes:
    @pytest.fixture
    def db_session(self):
        # One shared connection: the routes run in other threads, and each would get its own empty database.
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        with sessionmaker(bind=engine)() as session:
            yield session
        engine.dispose()

    @pytest.fixture
    def client(self, db_session):
        app.dependency_overrides[get_db] = lambda: db_session
        yield TestClient(app)
        app.dependency_overrides.pop(get_db)

    def test_summary_and_days(self, client, db_session):
        reading.store_ereader_sessions(db_session, reading.sessions_from_pages(pages("2026-12-20T20:00", 12), OSLO))
        config = {"reading": {"enabled": True, "evenings_per_week": 4}}
        with patch("backend.api.routes.reading.load_config", return_value=config):
            body = client.get("/api/reading/summary?day=2026-12-20").json()
        assert body["day"]["reading_evening"] is True
        assert body["day"]["sessions"][0]["start"] == ts("2026-12-20T20:00") * 1000
        days = client.get("/api/reading/days?first=2026-12-19&last=2026-12-20").json()["days"]
        assert [d["read_minutes"] for d in days] == [0, 12]
        assert client.get("/api/reading/days?first=2026-12-21&last=2026-12-20").status_code == 422

    def test_summary_is_404_while_turned_off(self, client):
        with patch("backend.api.routes.reading.load_config", return_value={"reading": {"enabled": False}}):
            assert client.get("/api/reading/summary").status_code == 404
