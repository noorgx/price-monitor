"""Settings from the environment, with the local compose defaults."""

import os

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://monitor:monitor@127.0.0.1:54480/monitor")
REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:63800/0")
SHOP_URL = os.environ.get("SHOP_URL", "http://127.0.0.1:8092")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "http://127.0.0.1:8099/hook")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "local-webhook-secret-123")

QUEUE = "fetch:urls"  # Rust fetcher jobs
BROWSER_QUEUE = "browser:start_urls"  # Scrapy + Playwright spider
