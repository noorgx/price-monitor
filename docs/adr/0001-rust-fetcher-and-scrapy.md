# 0001. Rust fetcher for volume, Scrapy for discovery and JavaScript pages

Date: 2026-12-16. Status: accepted.

## Context
Most monitoring traffic is revisits of known product pages: one GET, four fields, thousands per minute. Discovery (following categories and pagination), JavaScript pages and one-off sites need a full crawling framework.

## Decision
- **Rust fetcher** (tokio, reqwest, scraper) for revisits. Jobs come from a Redis list. A per-site pacer caps the request rate. Retries go through a Redis sorted set with backoff (2 s, 8 s, 32 s), and after 3 attempts a job moves to `fetch:dead`. Prometheus metrics are on `/metrics`.
- **Scrapy + scrapy-redis** for discovery and the books sandbox. The request queue and seen-set live in Redis, so several workers can split one crawl.
- **scrapy-playwright** for JavaScript pages. The fetcher detects a page that needs a browser (no price, a `fetch(` script) and pushes it to `browser:start_urls`, where the browser spider picks it up.
- **Both write through the same database function** (ADR 0002), so they cannot disagree about what a change is.

## Rejected
- Scrapy for everything: measured in `artifacts/bench.json`, it is several times slower per core on revisits, and Twisted plus Python parsing is the cost.
- Playwright for everything: a browser for 4 fields is about 100x the CPU of a GET.
