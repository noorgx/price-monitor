"""Revisit throughput on equal work: N product pages fetched, parsed and recorded in Postgres.
1. Rust fetcher at 1, 2 and 4 replicas (rate cap lifted for the test shop).
2. Scrapy (one process, 128 concurrent requests), the same pages.
The scheduler is paused so only benchmark jobs run. Writes artifacts/bench.json.
Usage: uv run python scripts/bench.py [N]"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import redis

from monitor import db
from monitor.config import QUEUE, REDIS_URL

N = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
ROOT = Path(__file__).resolve().parent.parent
r = redis.Redis.from_url(REDIS_URL)
env = {**os.environ, "MSYS_NO_PATHCONV": "1"}


def sh(*args: str, extra: dict | None = None) -> str:
    return subprocess.run(
        args, cwd=ROOT, env={**env, **(extra or {})}, capture_output=True, text=True, check=True
    ).stdout


def urls() -> list[str]:
    with db.connect() as c:
        return [
            x["url"]
            for x in c.execute(
                "SELECT url FROM products p JOIN sites s ON s.id = p.site_id"
                " WHERE s.name = 'northgate' AND NOT p.needs_browser ORDER BY p.id LIMIT %s",
                (N,),
            ).fetchall()
        ]


def rust(replicas: int) -> dict:
    sh(
        "docker",
        "compose",
        "up",
        "-d",
        "--scale",
        f"fetcher={replicas}",
        "fetcher",
        extra={"SITE_RPS": "northgate:100000,books:2"},
    )
    time.sleep(8)
    jobs = [json.dumps({"url": u.replace("127.0.0.1:8092", "shop:8092"), "site": "northgate"}) for u in urls()]
    with db.connect() as c:
        t0 = c.execute("SELECT now() AS t").fetchone()["t"]
        start = time.time()
        for i in range(0, len(jobs), 5000):
            r.rpush(QUEUE, *jobs[i : i + 5000])
        while True:
            done = c.execute(
                "SELECT count(*) AS n FROM observations WHERE source = 'rust' AND observed_at >= %s", (t0,)
            ).fetchone()["n"]
            if done >= len(jobs) * 0.995 or time.time() - start > 600:
                break
            time.sleep(0.5)
    secs = time.time() - start
    return {"replicas": replicas, "pages": done, "seconds": round(secs, 1), "pages_per_second": round(done / secs)}


def scrapy() -> dict:
    out = sh("docker", "compose", "run", "--rm", "discover", "scrapy", "crawl", "revisit", "-a", f"n={N}")
    m = re.search(r"REVISIT items=(\d+) elapsed=([\d.]+)", out)
    items, secs = int(m.group(1)), float(m.group(2))
    return {"processes": 1, "pages": items, "seconds": round(secs, 1), "pages_per_second": round(items / secs)}


sh("docker", "compose", "stop", "scheduler")
try:
    results = {"pages_per_run": N, "rust": [rust(k) for k in (1, 2, 4)], "scrapy": scrapy()}
finally:
    sh("docker", "compose", "up", "-d", "--scale", "fetcher=1", "fetcher", "scheduler")
(ROOT / "artifacts").mkdir(exist_ok=True)
(ROOT / "artifacts/bench.json").write_text(json.dumps(results, indent=1))
print(json.dumps(results, indent=1))
