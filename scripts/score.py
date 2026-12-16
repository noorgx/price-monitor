"""Scores change detection against the test shop's ground truth (/admin/truth/{id}?at=unix).

- precision: of the detected price changes, how many match the shop's price at that moment
- detection delay: from the moment the shop changed a price to the moment the monitor saw it
- missed: price changes the shop made between two visits that the monitor never saw (a product
  that changed twice between visits shows only the last change)
- stock precision the same way

Usage: uv run python scripts/score.py [sample] -> artifacts/score.json"""

import json
import random
import statistics
import sys
from pathlib import Path

import httpx

from monitor import db
from monitor.config import SHOP_URL

SAMPLE = int(sys.argv[1]) if len(sys.argv) > 1 else 400
ROOT = Path(__file__).resolve().parent.parent
http = httpx.Client(base_url=SHOP_URL, timeout=10)
info = http.get("/admin/info").json()
TICK, START = info["tick_seconds"], info["started"]


def pid(url: str) -> int:
    return int(url.rsplit("/", 1)[1])


def truth(product: int, at: float) -> dict:
    return http.get(f"/admin/truth/{product}", params={"at": int(at)}).json()


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1) if xs else 0.0


with db.connect() as c:
    changes = c.execute(
        """SELECT c.kind, c.old_value, c.new_value, extract(epoch FROM c.observed_at) AS at, p.url
           FROM changes c JOIN products p ON p.id = c.product_id JOIN sites s ON s.id = p.site_id
           WHERE s.name = 'northgate' ORDER BY random() LIMIT %s""",
        (SAMPLE,),
    ).fetchall()
    visited = c.execute(
        """SELECT p.url, array_agg(extract(epoch FROM o.observed_at) ORDER BY o.observed_at) AS times
           FROM products p JOIN sites s ON s.id = p.site_id JOIN observations o ON o.product_id = p.id
           WHERE s.name = 'northgate' AND o.price_cents IS NOT NULL
           GROUP BY p.url HAVING count(*) >= 2 ORDER BY random() LIMIT %s""",
        (SAMPLE,),
    ).fetchall()

price_ok = price_n = stock_ok = stock_n = 0
delays = []
for ch in changes:
    t = truth(pid(ch["url"]), float(ch["at"]))
    if ch["kind"] == "price":
        price_n += 1
        price_ok += int(ch["new_value"]) == t["price_cents"]
        # The shop changed the price at the start of step price_since_step.
        changed_at = START + t["price_since_step"] * TICK
        delays.append(float(ch["at"]) - changed_at)
    else:
        stock_n += 1
        stock_ok += (ch["new_value"] == "true") == t["in_stock"]

# Missed changes: between consecutive visits, did the truth change more than once?
truth_changes = seen_changes = 0
for v in random.sample(visited, min(len(visited), SAMPLE // 2)):
    times = [float(x) for x in v["times"]]
    p = pid(v["url"])
    steps = [int((t - START) // TICK) for t in times]
    for a, b in zip(steps, steps[1:], strict=False):
        prices = [truth(p, START + s * TICK + 1)["price_cents"] for s in range(a, b + 1)]
        runs = sum(x != y for x, y in zip(prices, prices[1:], strict=False))
        truth_changes += runs
        # The monitor sees at most one change between two visits, and none if the price came back.
        seen_changes += int(prices[0] != prices[-1])

out = {
    "sampled_changes": len(changes),
    "price_precision": round(price_ok / price_n, 4) if price_n else None,
    "price_changes_checked": price_n,
    "stock_precision": round(stock_ok / stock_n, 4) if stock_n else None,
    "stock_changes_checked": stock_n,
    "detection_delay_seconds": {
        "p50": pct(delays, 0.5),
        "p95": pct(delays, 0.95),
        "mean": round(statistics.mean(delays), 1) if delays else None,
    },
    "products_with_2_visits_checked": min(len(visited), SAMPLE // 2),
    "shop_price_changes_between_visits": truth_changes,
    "seen_as_a_change": seen_changes,
    "missed_share": round(1 - seen_changes / truth_changes, 4) if truth_changes else None,
    "shop_tick_seconds": TICK,
}
(ROOT / "artifacts").mkdir(exist_ok=True)
(ROOT / "artifacts/score.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
