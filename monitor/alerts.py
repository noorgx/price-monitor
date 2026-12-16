"""Delivers price/stock changes and unhealthy crawls as signed webhooks. Claims outbox rows with
SKIP LOCKED; a failed delivery retries with backoff (10 s doubling) and after 6 attempts is marked
dead. The receiver checks x-monitor-signature: "t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>." + body)>", and
rejects a timestamp older than 5 minutes (no replays)."""

import hashlib
import hmac
import json
import logging
import os
import time

import httpx
from prometheus_client import Counter, start_http_server

from . import db
from .config import WEBHOOK_SECRET, WEBHOOK_URL

log = logging.getLogger("alerts")
SENT = Counter("alerts_total", "Webhook deliveries", ["kind", "outcome"])
MAX_ATTEMPTS = 6


def sign(body: bytes, t: int | None = None, secret: str = WEBHOOK_SECRET) -> str:
    t = int(time.time()) if t is None else t
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def post(client: httpx.Client, event: dict) -> None:
    body = json.dumps(event, default=str, separators=(",", ":")).encode()
    r = client.post(
        WEBHOOK_URL,
        content=body,
        headers={"content-type": "application/json", "x-monitor-signature": sign(body), "x-monitor-event": event["id"]},
    )
    r.raise_for_status()


def deliver_changes(conn, client: httpx.Client, limit: int = 200) -> int:
    with conn.transaction():
        rows = conn.execute(
            """SELECT o.change_id, o.attempts, c.kind, c.old_value, c.new_value, c.observed_at,
                      p.id AS product_id, p.url, p.title, p.sku, s.name AS site
               FROM alert_outbox o JOIN changes c ON c.id = o.change_id
               JOIN products p ON p.id = c.product_id JOIN sites s ON s.id = p.site_id
               WHERE o.status = 'pending' AND o.next_attempt_at <= now()
               ORDER BY o.next_attempt_at LIMIT %s FOR UPDATE OF o SKIP LOCKED""",
            (limit,),
        ).fetchall()
        for r in rows:
            event = {
                "id": f"change-{r['change_id']}",
                "type": f"{r['kind']}.changed",
                **{k: r[k] for k in r if k != "attempts"},
            }
            try:
                post(client, event)
            except httpx.HTTPError as e:
                n = r["attempts"] + 1
                conn.execute(
                    "UPDATE alert_outbox SET attempts = %s, last_error = %s, status = %s,"
                    " next_attempt_at = now() + make_interval(secs => %s) WHERE change_id = %s",
                    (n, str(e)[:300], "dead" if n >= MAX_ATTEMPTS else "pending", 10 * 2 ** (n - 1), r["change_id"]),
                )
                SENT.labels(r["kind"], "failed").inc()
            else:
                conn.execute(
                    "UPDATE alert_outbox SET status = 'sent', sent_at = now() WHERE change_id = %s", (r["change_id"],)
                )
                SENT.labels(r["kind"], "sent").inc()
    return len(rows)


def run_event(run: dict) -> dict:
    """The event for a failed crawl. The event id is a string; the run's own id moves to run_id."""
    return {
        **{k: v for k, v in run.items() if k != "id"},
        "run_id": run["id"],
        "id": f"run-{run['id']}",
        "type": "crawl.unhealthy",
    }


def deliver_unhealthy(conn, client: httpx.Client) -> int:
    with conn.transaction():
        rows = conn.execute(
            """SELECT id, crawler, started_at, pages, items, errors, failures FROM crawl_runs
               WHERE monitors_ok = false AND alerted_at IS NULL ORDER BY id LIMIT 20 FOR UPDATE SKIP LOCKED"""
        ).fetchall()
        for r in rows:
            try:
                post(client, run_event(r))
            except httpx.HTTPError:
                SENT.labels("health", "failed").inc()
                continue
            conn.execute("UPDATE crawl_runs SET alerted_at = now() WHERE id = %s", (r["id"],))
            SENT.labels("health", "sent").inc()
    return len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per webhook is noise; metrics count them
    start_http_server(int(os.environ.get("METRICS_PORT", "9302")))
    with db.connect() as conn, httpx.Client(timeout=5) as client:
        while True:
            n = deliver_changes(conn, client) + deliver_unhealthy(conn, client)
            time.sleep(0.2 if n else 1)


if __name__ == "__main__":
    main()
