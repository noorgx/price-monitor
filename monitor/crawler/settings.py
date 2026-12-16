"""Scrapy settings: distributed through Redis (scrapy-redis), Playwright for JavaScript pages,
Spidermon checks every finished crawl."""

from monitor.config import REDIS_URL

BOT_NAME = "price-monitor"
SPIDER_MODULES = ["monitor.crawler.spiders"]
USER_AGENT = "price-monitor/0.1 (showcase crawler)"
ROBOTSTXT_OBEY = True

# Shared request queue and seen-set in Redis: any number of workers split one crawl.
SCHEDULER = "scrapy_redis.scheduler.Scheduler"
DUPEFILTER_CLASS = "scrapy_redis.dupefilter.RFPDupeFilter"
SCHEDULER_PERSIST = False
REDIS_URL = REDIS_URL

CONCURRENT_REQUESTS = 64
CONCURRENT_REQUESTS_PER_DOMAIN = 32
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_TARGET_CONCURRENCY = 16
AUTOTHROTTLE_MAX_DELAY = 10
RETRY_ENABLED = True
RETRY_TIMES = 2
RETRY_HTTP_CODES = [429, 500, 502, 503, 504]
DOWNLOAD_TIMEOUT = 15

DOWNLOAD_HANDLERS = {
    "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
    "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
}
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"
PLAYWRIGHT_BROWSER_TYPE = "chromium"
PLAYWRIGHT_LAUNCH_OPTIONS = {"headless": True}
PLAYWRIGHT_MAX_PAGES_PER_CONTEXT = 8

ITEM_PIPELINES = {"monitor.crawler.pipelines.RecordPipeline": 300}

SPIDERMON_ENABLED = True
EXTENSIONS = {"spidermon.contrib.scrapy.extensions.Spidermon": 500}
SPIDERMON_SPIDER_CLOSE_MONITORS = ("monitor.crawler.monitors.CloseSuite",)

LOG_LEVEL = "INFO"
