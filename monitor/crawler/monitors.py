"""Spidermon checks run when a crawl finishes. The verdicts go to crawl_runs, where the API,
Grafana and the alert worker read them."""

import json

from spidermon import Monitor, MonitorSuite, monitors
from spidermon.core.actions import Action

from monitor import db

MIN_ITEMS = {"discover": 100, "books": 50, "browser": 1}


def idle(stats) -> bool:
    """A queue-fed spider that found its queue empty: nothing to judge."""
    return stats.get("downloader/request_count", 0) == 0 and stats.get("item_scraped_count", 0) == 0


@monitors.name("Crawl health")
class Health(Monitor):
    def setUp(self):
        if self.data.spider.name == "browser" and idle(self.data.stats):
            self.skipTest("queue was empty")

    @monitors.name("Enough items")
    def test_items(self):
        n = self.data.stats.get("item_scraped_count", 0)
        need = MIN_ITEMS.get(self.data.spider.name, 1)
        self.assertGreaterEqual(n, need, f"{n} items, expected at least {need}")

    @monitors.name("Server errors under 5%")
    def test_errors(self):
        s = self.data.stats
        total = s.get("downloader/response_count", 0)
        bad = sum(v for k, v in s.items() if k.startswith("downloader/response_status_count/5"))
        rate = bad / total if total else 0
        self.assertLessEqual(rate, 0.05, f"{rate:.1%} of responses were 5xx")

    @monitors.name("Price found on 98% of items")
    def test_price_coverage(self):
        s = self.data.stats
        n = s.get("item_scraped_count", 0)
        missing = s.get("monitor/items/no_price", 0)
        cover = 1 - missing / n if n else 1
        self.assertGreaterEqual(cover, 0.98, f"price on {cover:.1%} of items: layout change?")

    @monitors.name("Finished normally")
    def test_finish(self):
        reason = self.data.stats.get("finish_reason")
        self.assertIn(reason, ("finished",), f"finish reason {reason}")


class SaveRun(Action):
    """Stores the crawl and the monitor verdicts."""

    def run_action(self):
        s = self.data.stats
        if self.data.spider.name == "browser" and idle(s):
            return
        failed = [
            f"{r.item.name}: {r.reason}" for r in self.result.monitor_results if r.status not in ("OK", "SKIPPED")
        ]
        total = s.get("downloader/response_count", 0)
        errors = sum(v for k, v in s.items() if k.startswith("downloader/response_status_count/5"))
        stats = {k: v for k, v in s.items() if isinstance(v, int | float | str) and not k.startswith("playwright/")}
        with db.connect() as c:
            c.execute(
                "INSERT INTO crawl_runs (crawler, started_at, finished_at, pages, items, errors, monitors_ok, failures, stats)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    f"scrapy:{self.data.spider.name}",
                    s.get("start_time"),
                    s.get("finish_time"),
                    total,
                    s.get("item_scraped_count", 0),
                    errors,
                    not failed,
                    json.dumps(failed),
                    json.dumps(stats, default=str),
                ),
            )


class CloseSuite(MonitorSuite):
    monitors = [Health]
    monitors_finished_actions = [SaveRun]
