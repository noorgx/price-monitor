# 0004. What it crawls, and how politely

Date: 2026-12-16. Status: accepted.

## Decision
- **Main target:** a self-hosted test shop (`shop/`, Rust) with 50,000 products. Its prices and stock change on a clock, derived from a hash, so `GET /admin/truth/{id}?at=` gives the exact truth at any moment. That makes precision, detection delay and missed changes measurable, which no live store allows. It also injects 5xx responses, slow pages and broken layouts on demand.
- **One real public site:** books.toscrape.com, a sandbox built for scraping practice, capped at 2 requests per second.
- **Rules for every site:** robots.txt obeyed (Scrapy `ROBOTSTXT_OBEY`), an identifying user agent, a per-site rate cap in the fetcher (`SITE_RPS`), AutoThrottle in Scrapy, and retries only on 429 and 5xx with backoff.
- **Not built:** proxy rotation, CAPTCHA solving, fingerprint evasion. Commercial monitoring of third-party sites needs the site owner's terms checked first.
