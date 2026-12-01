import json

from sqlalchemy import func, select

from migrations.bootstrap import migrate
from src.business.demo import demo_history_rows, demo_rows
from src.business.profile import PROFILE
from src.config.settings import Session, engine
from src.constants.workflow import Role
from src.models.account import Account
from src.models.dataset import Dataset
from src.models.scraper_history import ScraperHistory
from src.services.datasets import save_in
from src.services.scraper_history import save_in as save_history
from src.utils.csv_data import parse_csv, render_csv
from src.utils.passwords import hash_password

PASSWORD = "Yangfan-demo-2026"


def seed():
    columns = PROFILE["columns"]
    rows = parse_csv(render_csv(demo_rows(), [column["key"] for column in columns]), columns)
    with Session.begin() as db:
        for role in Role:
            email = f"{role.value}@demo.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
        db.flush()
        item, created = save_in(db, PROFILE["seed_name"], rows, "seed", audit=False)
        history_rows = parse_csv(
            render_csv(demo_history_rows(), [column["key"] for column in PROFILE["history_columns"]]),
            PROFILE["history_columns"], unique_key="receipt_id",
        )
        history, history_created = save_history(
            db, PROFILE["history_seed_name"], history_rows, "seed", audit=False,
        )
        return {
            "accounts": db.scalar(select(func.count()).select_from(Account)),
            "datasets": db.scalar(select(func.count()).select_from(Dataset)),
            "histories": db.scalar(select(func.count()).select_from(ScraperHistory)),
            "rows": len(item.rows), "checksum": item.checksum, "created": created,
            "history_rows": len(history.rows), "history_checksum": history.checksum,
            "history_created": history_created,
        }


if __name__ == "__main__":
    migrate(engine)
    print(json.dumps(seed(), ensure_ascii=False))
