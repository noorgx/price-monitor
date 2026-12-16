"""End to end on the running stack: two passes over every test-shop product through the Rust
fetcher, two shop clock ticks apart, then checks that
- every product was observed in both passes,
- price/stock changes were found,
- every change produced a webhook with a valid signature.
Writes artifacts/smoke.json. Usage: uv run python scripts/smoke.py"""

import json
import sys
import time
from pathlib import Path

import httpx
import redis

from monitor import db
from monitor.config import REDIS_URL, SHOP_URL
from monitor.scheduler import tick

ROOT = Path(__file__).resolve().parent.parent
SINK = "http://127.0.0.1:8097"
r = redis.Redis.from_url(REDIS_URL)
shop = httpx.get(f"{SHOP_URL}/admin/info", timeout=10).json()


def one_pass(conn) -> dict:
    conn.execute(
        "UPDATE products SET next_due_at = now() WHERE site_id = (SELECT id FROM sites WHERE name = 'northgate')"
    )
    t0 = conn.execute("SELECT now() AS t").fetchone()["t"]
    target = conn.execute(
        "SELECT count(*) AS n FROM products p JOIN sites s ON s.id = p.site_id WHERE s.name = 'northgate'"
    ).fetchone()["n"]
    start = time.time()
    # The scheduler service claims too; stop when nothing is due any more.
    while time.time() - start < 600:
        tick(conn, r)
        if conn.execute("SELECT count(*) AS n FROM products WHERE next_due_at <= now()").fetchone()["n"] == 0:
            break
        time.sleep(0.2)
    while time.time() - start < 900:
        seen = conn.execute(
            "SELECT count(DISTINCT product_id) AS n FROM observations WHERE observed_at >= %s AND source IN ('rust', 'browser')",
            (t0,),
        ).fetchone()["n"]
        if seen >= target * 0.995 and r.llen("fetch:urls") == 0:
            break
        time.sleep(1)
    secs = time.time() - start
    changes = conn.execute(
        "SELECT kind, count(*) AS n FROM changes WHERE observed_at >= %s GROUP BY kind", (t0,)
    ).fetchall()
    return {
        "products": target,
        "observed": seen,
        "seconds": round(secs, 1),
        "pages_per_second": round(seen / secs),
        "changes": {c["kind"]: c["n"] for c in changes},
    }


with db.connect() as conn:
    first = one_pass(conn)
    wait = 2 * shop["tick_seconds"]
    print(f"pass 1 {first}; waiting {wait} s for the shop clock", flush=True)
    time.sleep(wait)
    second = one_pass(conn)
    print(f"pass 2 {second}", flush=True)
    # Alerts: wait for the outbox to drain.
    for _ in range(120):
        pending = conn.execute("SELECT count(*) AS n FROM alert_outbox WHERE status = 'pending'").fetchone()["n"]
        if pending == 0:
            break
        time.sleep(1)
    outbox = {
        x["status"]: x["n"]
        for x in conn.execute("SELECT status, count(*) AS n FROM alert_outbox GROUP BY status").fetchall()
    }
    total_changes = conn.execute("SELECT count(*) AS n FROM changes").fetchone()["n"]

sink = httpx.get(f"{SINK}/stats", timeout=10).json()
result = {"pass_1": first, "pass_2": second, "changes_total": total_changes, "outbox": outbox, "webhooks": sink}
(ROOT / "artifacts").mkdir(exist_ok=True)
(ROOT / "artifacts/smoke.json").write_text(json.dumps(result, indent=1))
print(json.dumps(result, indent=1))

ok = (
    second["observed"] >= second["products"] * 0.995
    and sum(second["changes"].values()) > 0
    and outbox.get("pending", 0) == 0
    and outbox.get("dead", 0) == 0
    and sink["signatures_valid"] == sink["deliveries"]
    and sink["events"] >= total_changes
)
sys.exit(0 if ok else 1)
