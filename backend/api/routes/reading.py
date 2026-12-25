"""Reading history API: read-only, for dashboards and other apps."""

import time
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.config import load_config
from backend.database import get_db
from backend.services.reading_service import build_summary, day_totals, local_tz, reading_day

router = APIRouter()

MAX_DAYS = 800


def _today() -> date:
    return reading_day(time.time(), local_tz())


@router.get("/summary")
def get_summary(day: date | None = None, db: Session = Depends(get_db)):
    """One day (today by default; days run 04:00-04:00), its week, the current books and what's next."""
    reading = load_config().get("reading", {})
    if not reading.get("enabled"):
        raise HTTPException(status_code=404, detail="Reading history is turned off")
    return build_summary(db, day or _today(), reading.get("evenings_per_week", 4))


@router.get("/days")
def get_days(first: date | None = None, last: date | None = None, db: Session = Depends(get_db)):
    """Minutes read and listened per day, the last 30 days by default."""
    last = last or _today()
    first = first or last - timedelta(days=29)
    if not 0 <= (last - first).days < MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"Ask for 1 to {MAX_DAYS} days, first to last")
    return {"days": day_totals(db, first, last)}
