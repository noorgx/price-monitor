"""Postgres access shared by the pipeline, scheduler, alert worker and API."""

import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import DATABASE_URL

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


def connect(autocommit: bool = True) -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, autocommit=autocommit, row_factory=dict_row)


def migrate() -> None:
    with connect() as c:
        c.execute(SCHEMA.read_text(encoding="utf-8"))


def record(conn: psycopg.Connection, batch: list[dict]) -> list[dict]:
    """Stores observations; returns the price and stock changes they revealed."""
    if not batch:
        return []
    return conn.execute("SELECT * FROM record_observations(%s::jsonb)", (json.dumps(batch),)).fetchall()


if __name__ == "__main__":
    migrate()
    print("schema applied")
