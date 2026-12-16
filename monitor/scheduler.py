"""Hands due products to the crawlers: plain pages to the Rust fetcher, JavaScript pages to the
browser spider. Claims use SKIP LOCKED with a 10 minute lease, so several schedulers can run and a
lost job comes back on its own. Holds back when the fetch queue is already deep."""

import json
import logging
import os
import time

import redis
from prometheus_client import Counter, Gauge, start_http_server

from . import db
from .config import BROWSER_QUEUE, QUEUE, REDIS_URL

log = logging.getLogger("scheduler")
CLAIMED = Counter("scheduler_claimed_total", "Products handed to crawlers", ["target"])
DEPTH = Gauge("scheduler_queue_depth", "Jobs waiting", ["queue"])
MAX_DEPTH = int(os.environ.get("SCHEDULER_MAX_DEPTH", "20000"))
BATCH = int(os.environ.get("SCHEDULER_BATCH", "5000"))


def tick(conn, r: redis.Redis) -> int:
    depth = r.llen(QUEUE)
    DEPTH.labels(QUEUE).set(depth)
    DEPTH.labels(BROWSER_QUEUE).set(r.llen(BROWSER_QUEUE))
    if depth >= MAX_DEPTH:
        return 0
    rows = conn.execute("SELECT * FROM claim_due(%s)", (min(BATCH, MAX_DEPTH - depth),)).fetchall()
    plain = [json.dumps({"url": x["url"], "site": x["site"]}) for x in rows if not x["needs_browser"]]
    browser = [json.dumps({"url": x["url"], "site": x["site"]}) for x in rows if x["needs_browser"]]
    pipe = r.pipeline()
    if plain:
        pipe.rpush(QUEUE, *plain)
    if browser:
        pipe.rpush(BROWSER_QUEUE, *browser)
    pipe.execute()
    CLAIMED.labels("rust").inc(len(plain))
    CLAIMED.labels("browser").inc(len(browser))
    return len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    start_http_server(int(os.environ.get("METRICS_PORT", "9301")))
    r = redis.Redis.from_url(REDIS_URL)
    with db.connect() as conn:
        while True:
            n = tick(conn, r)
            if n:
                log.info("claimed %d", n)
            time.sleep(1 if n else 2)


if __name__ == "__main__":
    main()
