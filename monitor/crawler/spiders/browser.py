"""Renders JavaScript product pages with Playwright. Jobs come from Redis (the Rust fetcher pushes
pages it could not parse without a browser); several workers can share the queue."""

import json

import scrapy
from scrapy_playwright.page import PageMethod
from scrapy_redis.spiders import RedisSpider

from monitor.config import BROWSER_QUEUE
from monitor.parse import cents, in_stock


class BrowserSpider(RedisSpider):
    name = "browser"
    redis_key = BROWSER_QUEUE
    redis_batch_size = 16
    # Stop after 30 s with an empty queue (a scheduled job, not a daemon).
    max_idle_time = 30

    def make_request_from_data(self, data):
        job = json.loads(data)
        return scrapy.Request(
            job["url"],
            dont_filter=True,
            meta={
                "playwright": True,
                # The price arrives by fetch() after the load event: wait for it, not for "load". An error page
                # has no offer block, so it returns at once and Scrapy's retry handles the 5xx.
                "playwright_page_methods": [
                    PageMethod(
                        "wait_for_function",
                        "() => !document.querySelector('#offer') || document.querySelector('.price')",
                        timeout=10_000,
                    )
                ],
                "site": job.get("site", "northgate"),
            },
            callback=self.parse_product,
        )

    async def parse_product(self, response):
        yield {
            "url": response.url,
            "site": response.meta["site"],
            "title": response.css("h1.title::text").get(),
            "sku": response.css(".sku::text").get(),
            "price_cents": cents(response.css(".price::text").get()),
            "in_stock": in_stock(response.css(".stock::text").get()),
            "source": "browser",
            "http_status": response.status,
            "needs_browser": True,
        }
