"""record_observations and claim_due against the compose Postgres (skipped when it is not running)."""

import uuid

import psycopg
import pytest

from monitor import db


@pytest.fixture
def conn():
    try:
        c = db.connect()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running (docker compose up -d db migrate)")
    db.migrate()
    yield c
    c.execute(
        "DELETE FROM alert_outbox WHERE change_id IN (SELECT c.id FROM changes c JOIN products p ON p.id = c.product_id WHERE p.url LIKE 'test://%%')"
    )
    c.execute("DELETE FROM changes WHERE product_id IN (SELECT id FROM products WHERE url LIKE 'test://%%')")
    c.execute("DELETE FROM observations WHERE product_id IN (SELECT id FROM products WHERE url LIKE 'test://%%')")
    c.execute("DELETE FROM products WHERE url LIKE 'test://%%'")
    c.close()


def obs(url, price, stock=True):
    return {
        "url": url,
        "site": "northgate",
        "title": "T",
        "price_cents": price,
        "in_stock": stock,
        "source": "rust",
        "http_status": 200,
        "ms": 5,
    }


def product(conn, url):
    return conn.execute("SELECT * FROM products WHERE url = %s", (url,)).fetchone()


def test_first_sight_and_same_price_are_not_changes(conn):
    u = f"test://{uuid.uuid4()}"
    assert db.record(conn, [obs(u, 1000)]) == []
    assert db.record(conn, [obs(u, 1000)]) == []
    assert product(conn, u)["fetch_count"] == 2


def test_price_and_stock_change_with_an_alert_each(conn):
    u = f"test://{uuid.uuid4()}"
    db.record(conn, [obs(u, 1000, True)])
    before = product(conn, u)["interval_seconds"]
    changes = db.record(conn, [obs(u, 900, False)])
    assert sorted((c["kind"], c["old_value"], c["new_value"]) for c in changes) == [
        ("price", "1000", "900"),
        ("stock", "true", "false"),
    ]
    p = product(conn, u)
    assert p["price_cents"] == 900 and p["in_stock"] is False and p["change_count"] == 1
    assert p["interval_seconds"] == max(60, before // 2), "a change halves the revisit interval"
    n = conn.execute(
        "SELECT count(*) AS n FROM alert_outbox o JOIN changes c ON c.id = o.change_id WHERE c.product_id = %s",
        (p["id"],),
    ).fetchone()["n"]
    assert n == 2


def test_a_missing_price_is_never_a_change(conn):
    u = f"test://{uuid.uuid4()}"
    db.record(conn, [obs(u, 1000)])
    interval = product(conn, u)["interval_seconds"]
    assert db.record(conn, [obs(u, None, None)]) == []
    p = product(conn, u)
    assert p["price_cents"] == 1000, "the last good price is kept"
    assert p["interval_seconds"] == interval


def test_unchanged_pages_are_visited_less_often(conn):
    u = f"test://{uuid.uuid4()}"
    db.record(conn, [obs(u, 1000)])
    first = product(conn, u)["interval_seconds"]
    db.record(conn, [obs(u, 1000)])
    assert product(conn, u)["interval_seconds"] == min(21600, first * 3 // 2)


def test_claim_due_hands_out_each_product_once(conn):
    u = f"test://{uuid.uuid4()}"
    db.record(conn, [obs(u, 1000)])
    conn.execute("UPDATE products SET next_due_at = now() - interval '1 second' WHERE url = %s", (u,))
    other = db.connect()
    try:
        with conn.transaction():
            mine = [r["url"] for r in conn.execute("SELECT * FROM claim_due(100000)").fetchall()]
            theirs = [r["url"] for r in other.execute("SELECT * FROM claim_due(100000)").fetchall()]
        assert u in mine and u not in theirs
    finally:
        other.close()
