"""Initial schema and small additive upgrades for an existing Compose volume."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.models.scraper_history import ScraperHistory

SCHEMA = (Account, Dataset, ScraperHistory, Run, Review, Event)


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    _add_missing_columns(engine)


def _add_missing_columns(engine):
    """Add columns introduced after a volume was first created."""
    inspector = inspect(engine)
    if "runs" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("runs")}
    if "history_id" in columns:
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE runs ADD COLUMN history_id VARCHAR(36) NULL"))
        connection.execute(text("CREATE INDEX ix_runs_history_id ON runs (history_id)"))
