from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.config.settings import Session
from src.models.scraper_history import ScraperHistory
from src.schemas.resources import history_view
from src.services.audit import record
from src.utils.csv_data import digest, parse_csv


def require(db, history_id):
    history = db.get(ScraperHistory, history_id)
    if history is None:
        raise HTTPException(404, "已签刮程回执版本不存在。")
    return history


def list_histories():
    with Session() as db:
        return [history_view(row) for row in db.scalars(
            select(ScraperHistory).order_by(ScraperHistory.created_at.desc(), ScraperHistory.id.desc())
        )]


def save_in(db, name, rows, author, audit=True):
    checksum = digest(rows)
    existing = db.scalar(select(ScraperHistory).where(ScraperHistory.checksum == checksum))
    if existing is not None:
        return existing, False
    item = ScraperHistory(name=name, checksum=checksum, rows=rows, author=author)
    try:
        with db.begin_nested():
            db.add(item)
            db.flush()
    except IntegrityError:
        existing = db.scalar(
            select(ScraperHistory).where(ScraperHistory.checksum == checksum).with_for_update()
        )
        if existing is None:
            raise
        return existing, False
    if audit:
        record(db, author, "scraper_history_imported", item.id)
    return item, True


def ingest(name, contents, author):
    try:
        rows = parse_csv(contents, PROFILE["history_columns"], unique_key="receipt_id")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with Session.begin() as db:
        item, created = save_in(db, name, rows, author)
        return {**history_view(item), "created": created}
