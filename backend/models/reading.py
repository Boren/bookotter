"""Reading and listening history, imported from KOReader's statistics and Audiobookshelf."""

from sqlalchemy import Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class ReadingSession(Base):
    """One stretch of reading or listening in one book.

    Times are Unix seconds (UTC). `day` is the local day the session belongs to,
    which runs from 04:00 to 04:00 so that reading past midnight stays with the evening.
    """

    __tablename__ = "reading_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # "ereader" | "audiobook"
    external_id: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    author: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ended_at: Mapped[int] = mapped_column(Integer, nullable=False)
    seconds: Mapped[int] = mapped_column(Integer, nullable=False)  # time actually read or listened
    evening_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # of which 17:00-04:00
    day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0-1 through the book at the end

    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_reading_session"),)
