"""Benchmark twin of the Rust fetcher: revisits N known product pages with Scrapy, same parsing
rules, same database write. Used by scripts/bench.py to compare the two on equal work."""

from datetime import UTC, datetime

import scrapy

from monitor import db
from monitor.parse import cents, in_stock


class RevisitSpider(scrapy.Spider):
    name = "revisit"
    custom_settings = {
        "PLAYWRIGHT_ENABLED": False,
        "DOWNLOAD_HANDLERS": {},
        "ROBOTSTXT_OBEY": False,
        "AUTOTHROTTLE_ENABLED": False,
        "CONCURRENT_REQUESTS": 128,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 128,
        "SPIDERMON_ENABLED": False,
        "LOG_LEVEL": "WARNING",
    }

    def __init__(self, n: str = "10000", *a, **kw):
        super().__init__(*a, **kw)
        self.n = int(n)

    async def start(self):
        with db.connect() as c:
            rows = c.execute(
                "SELECT url FROM products p JOIN sites s ON s.id = p.site_id"
                " WHERE s.name = 'northgate' AND NOT p.needs_browser ORDER BY p.id LIMIT %s",
                (self.n,),
            ).fetchall()
        for r in rows:
            yield scrapy.Request(r["url"], dont_filter=True)

    def parse(self, response):
        yield {
            "url": response.url,
            "site": "northgate",
            "title": response.css("h1.title::text").get(),
            "sku": response.css(".sku::text").get(),
            "price_cents": cents(response.css(".offer .price::text").get()),
            "in_stock": in_stock(response.css(".offer .stock::text").get()),
            "source": "scrapy",
            "http_status": response.status,
        }

    def closed(self, reason):
        s = self.crawler.stats
        # elapsed_time_seconds is only set after this hook runs.
        elapsed = (datetime.now(UTC) - s.get_value("start_time")).total_seconds()
        print(f"REVISIT items={s.get_value('item_scraped_count', 0)} elapsed={elapsed:.2f}")
