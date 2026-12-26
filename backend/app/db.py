"""SQLite via SQLModel, stored in the per-user data dir (survives restarts)."""
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from .appdirs import DATA_DIR

DB_PATH = DATA_DIR / "grabtube.db"
engine = create_engine(
    f"sqlite:///{DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False, "timeout": 15},
)


@event.listens_for(engine, "connect")
def _pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


_MIGRATIONS = {
    "clip_start": "FLOAT",
    "clip_end": "FLOAT",
    "saved_path": "VARCHAR NOT NULL DEFAULT ''",
    "video_only": "BOOLEAN NOT NULL DEFAULT 0",
}


def init_db() -> None:
    from . import models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(job)").fetchall()}
        for name, ddl in _MIGRATIONS.items():
            if name not in cols:
                conn.exec_driver_sql(f"ALTER TABLE job ADD COLUMN {name} {ddl}")


def session() -> Session:
    return Session(engine)
