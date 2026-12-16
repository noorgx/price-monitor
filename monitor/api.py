"""Read API for the dashboard: summary, changes feed, products with price history, crawl runs."""

import redis
from fastapi import FastAPI, HTTPException, Query
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import BROWSER_QUEUE, DATABASE_URL, QUEUE, REDIS_URL

app = FastAPI(title="Price monitor API", version="0.1.0")
pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=8, kwargs={"row_factory": dict_row}, open=False)
r = redis.Redis.from_url(REDIS_URL)


@app.on_event("startup")
def _open() -> None:
    pool.open()


def q(sql: str, *args) -> list[dict]:
    with pool.connection() as c:
        return c.execute(sql, args).fetchall()


@app.get("/api/summary")
def summary() -> dict:
    sites = q(
        """SELECT s.name, count(p.id) AS products, count(p.last_seen_at) AS seen,
                  count(*) FILTER (WHERE p.last_seen_at > now() - interval '1 hour') AS fresh_1h
           FROM sites s LEFT JOIN products p ON p.site_id = s.id GROUP BY s.name ORDER BY s.name"""
    )
    counts = q(
        """SELECT (SELECT count(*) FROM changes WHERE observed_at > now() - interval '1 hour') AS changes_1h,
                  (SELECT count(*) FROM changes WHERE kind = 'price' AND observed_at > now() - interval '1 hour') AS price_1h,
                  (SELECT count(*) FROM changes WHERE kind = 'stock' AND observed_at > now() - interval '1 hour') AS stock_1h,
                  (SELECT count(*) FROM observations WHERE observed_at > now() - interval '5 minutes') AS pages_5m,
                  (SELECT count(*) FROM alert_outbox WHERE status = 'sent') AS alerts_sent,
                  (SELECT count(*) FROM alert_outbox WHERE status = 'pending') AS alerts_pending,
                  (SELECT count(*) FROM alert_outbox WHERE status = 'dead') AS alerts_dead,
                  (SELECT count(*) FROM products WHERE next_due_at <= now()) AS due_now"""
    )[0]
    per_min = q(
        """SELECT date_trunc('minute', observed_at) AS minute, count(*) AS pages,
                  count(*) FILTER (WHERE price_cents IS NULL) AS no_price
           FROM observations WHERE observed_at > now() - interval '30 minutes' GROUP BY 1 ORDER BY 1"""
    )
    queues = {
        "fetch": r.llen(QUEUE),
        "retry": r.zcard("fetch:retry"),
        "dead": r.llen("fetch:dead"),
        "browser": r.llen(BROWSER_QUEUE),
    }
    return {"sites": sites, **counts, "queues": queues, "pages_per_minute": per_min}


@app.get("/api/changes")
def changes(limit: int = Query(50, le=500), kind: str | None = None, site: str | None = None) -> list[dict]:
    return q(
        """SELECT c.id, c.kind, c.old_value, c.new_value, c.observed_at, p.id AS product_id, p.title, p.url, s.name AS site,
                  o.status AS alert
           FROM changes c JOIN products p ON p.id = c.product_id JOIN sites s ON s.id = p.site_id
           LEFT JOIN alert_outbox o ON o.change_id = c.id
           WHERE (%s::text IS NULL OR c.kind = %s) AND (%s::text IS NULL OR s.name = %s)
           ORDER BY c.observed_at DESC, c.id DESC LIMIT %s""",
        kind,
        kind,
        site,
        site,
        limit,
    )


@app.get("/api/products")
def products(search: str | None = None, site: str | None = None, limit: int = Query(50, le=500)) -> list[dict]:
    return q(
        """SELECT p.id, p.title, p.url, p.sku, s.name AS site, p.price_cents, p.in_stock, p.last_seen_at,
                  p.interval_seconds, p.fetch_count, p.change_count, p.needs_browser
           FROM products p JOIN sites s ON s.id = p.site_id
           WHERE (%s::text IS NULL OR p.title ILIKE '%%' || %s || '%%') AND (%s::text IS NULL OR s.name = %s)
           ORDER BY p.change_count DESC, p.id LIMIT %s""",
        search,
        search,
        site,
        site,
        limit,
    )


@app.get("/api/products/{pid}")
def product(pid: int) -> dict:
    rows = q("""SELECT p.*, s.name AS site FROM products p JOIN sites s ON s.id = p.site_id WHERE p.id = %s""", pid)
    if not rows:
        raise HTTPException(404, "product not found")
    history = q(
        """SELECT observed_at, price_cents, in_stock, source, ms FROM observations
           WHERE product_id = %s ORDER BY observed_at DESC LIMIT 500""",
        pid,
    )
    ch = q(
        "SELECT kind, old_value, new_value, observed_at FROM changes WHERE product_id = %s ORDER BY observed_at DESC LIMIT 100",
        pid,
    )
    return {**rows[0], "history": history[::-1], "changes": ch}


@app.get("/api/runs")
def runs(limit: int = Query(50, le=500)) -> list[dict]:
    return q(
        """SELECT id, crawler, started_at, finished_at, pages, items, errors, monitors_ok, failures, alerted_at
           FROM crawl_runs ORDER BY started_at DESC LIMIT %s""",
        limit,
    )


@app.get("/health")
def health() -> dict:
    q("SELECT 1")
    r.ping()
    return {"ok": True}
