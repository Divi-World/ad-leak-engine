"""SQLite persistence layer via SQLModel for Ad-Leak-Engine [SEED: 2399]."""
from __future__ import annotations

import os
from pathlib import Path

from sqlmodel import SQLModel, create_engine

from ..orchestrator.config import get_settings

_settings = get_settings()

_DB_PATH_ENV = os.getenv("DB_PATH")

if _DB_PATH_ENV:
    DB_PATH = _DB_PATH_ENV
    DB_URL = f"sqlite:///{DB_PATH}"
else:
    DB_URL = _settings.db_url
    if DB_URL.startswith("sqlite:///"):
        DB_PATH = DB_URL.removeprefix("sqlite:///")
    else:
        DB_PATH = "data/db/adleak.db"

Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(DB_URL, echo=False)


def init_db() -> None:
    from . import models  # noqa: F401  register tables with SQLModel.metadata
    SQLModel.metadata.create_all(engine)