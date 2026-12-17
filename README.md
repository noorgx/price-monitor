# Price Monitor: distributed price and stock crawler with change alerts and health checks

Showcase project (not client work). Watches 50,000 products and sends each price or stock change as a signed webhook.

- **Crawl:** Rust fetcher, 3,666 pages/s on one replica (Scrapy: 165).
- **Schedule:** adaptive revisits per product, 1 minute to 6 hours.
- **Detect:** every price and stock change found in Postgres, 100% match against the shop's truth.
- **Alert:** HMAC-signed webhooks with retries and a dead state.
- **Health:** Spidermon-style monitors check each crawl and raise `crawl.unhealthy`.

![Overview](docs/screenshots/1-overview.png)

## Results

Measured on one laptop with `docker compose` (13 services). Raw output: `artifacts/`.

**Change detection against ground truth** (`scripts/score.py`: the test shop can say what any price was at any second)

| What | Number |
|---|---|
| Price changes that match the shop's real price at that moment | **100%** (174 of 174 sampled) |
| Stock changes that match | **100%** (126 of 126) |
| Delay from the shop changing a price to the alert | p50 234 s, p95 745 s (shop clock moves every 120 s; revisit interval 2 to 15 min) |
| Shop changes never seen | 8.6%: a price that changed twice between two visits shows only the last change |

**End to end** (`scripts/smoke.py`: two full passes, two shop ticks apart)

| What | Number |
|---|---|
| Products observed per pass | 49,986 and 49,989 of 50,000 (the rest were in retry) |
| Pass time at the 400 req/s site cap | 126 s, **397 pages/s** (the cap, not the fetcher, is the limit) |
| Changes recorded | 33,143 |
| Webhooks | 33,143 sent, 0 pending, 0 dead; 33,173 deliveries in total, all signatures valid |

**Throughput on equal work** (`scripts/bench.py`: 20,000 product pages fetched, parsed and written to Postgres)

| Crawler | Pages/s |
|---|---|
| Rust fetcher, 1 replica, 128 concurrent | **3,666** |
| Rust fetcher, 2 / 4 replicas | 3,313 / 4,449 (the shop and Postgres on the same laptop are the ceiling) |
| Scrapy, 1 process, 128 concurrent, same parsing and database write | 165 (**22x slower**; its pipeline writes block the reactor) |

**Real site:** books.toscrape.com (a scraping sandbox), 5 listing pages at 2 req/s: 100 books, robots.txt checked, finished cleanly.

Tests: 9 Python (parsing, signing, `record_observations` and `claim_due` against Postgres), 12 Rust (catalog truth, parsing, backoff, pacer).

## What testing found

1. **Health checks caught a real problem.** The browser spider first read JavaScript pages at the load event, before the price arrived. Its run failed the "price on 98% of items" check (94.5%) and raised a `crawl.unhealthy` webhook. Waiting for the price element fixed it: 2,006 of 2,007 pages. The same rules run on the Rust fetcher every minute.
2. **Fault drill:** with the shop told to break 10% of product layouts, the fetcher's next one-minute check failed with "price missing on 7.9% of pages (over 2%): layout change?". A `crawl.unhealthy` webhook went out, 3,049 broken pages went to S3 for debugging, and no price change was invented from a broken page.

## How it works

1. **Discovery** (Scrapy, every 30 min) walks the catalog and registers products with their listing price.
2. **Scheduler** claims due products with `claim_due()`: `FOR UPDATE SKIP LOCKED`, a 10 minute lease, and no new claims while 20,000 jobs are queued. Plain pages go to the Rust fetcher's Redis list; JavaScript pages go to the browser spider.
3. **Rust fetcher** paces requests per site, parses with CSS and falls back to JSON-LD, and records observations in batches of 500.
   - A 5xx or timeout retries at 2 s, 8 s and 32 s through a Redis sorted set, then goes to `fetch:dead`.
   - A page without a price is archived to S3 for debugging.
4. **`record_observations()`** in Postgres locks each product row, compares, and inserts changes (unique per visit) and alert rows. It also adapts the revisit interval: halved after a change, x1.5 after none, between 1 minute and 6 hours.
5. **Alert worker** claims outbox rows with `SKIP LOCKED` and POSTs each change signed with HMAC-SHA256 over the timestamp and body. Failures retry with doubling backoff up to 6 times, then the row is marked dead.
6. **Health:** Spidermon checks each Scrapy run (item count, 5xx under 5%, price on 98% of items, normal finish). The fetcher applies the same rules every minute. A failed run raises `crawl.unhealthy`. Prometheus scrapes the fetcher, scheduler and alert worker; Grafana shows pages/s, latency percentiles, queues and verdicts.

Stack: Rust (tokio, reqwest, scraper, axum) · Scrapy + scrapy-redis + scrapy-playwright · Spidermon · PostgreSQL 17 · Redis · S3 (MinIO) · Prometheus + Grafana · FastAPI · React 19 + shadcn/ui · Terraform (AWS ECS Fargate, RDS, ElastiCache)

Code layout:

```
shop/      Rust test shop: 50,000 products, prices on a clock, faults on demand, /admin/truth
fetcher/   Rust fetcher: queue, pacer, parse, retries, batch writer, metrics
monitor/   Python: spiders, pipeline, Spidermon monitors, scheduler, alert worker, API
db/        schema.sql: tables, record_observations(), claim_due()
web/       dashboard (React, shadcn/ui)
ops/       Prometheus config, Grafana datasources and dashboard
deploy/    Terraform for AWS
scripts/   smoke, score, bench, diagrams, webhook sink
```

## Screenshots

<!-- gallery:screenshots:start -->
5 screenshots from local runs (showcase, not client data).

<table>
<tr><td width="50%" valign="top"><a href="docs/screenshots/1-overview.png"><img src="docs/screenshots/1-overview.png" alt="Overview"></a><br><sub>Overview</sub></td><td width="50%" valign="top"><a href="docs/screenshots/2-product.png"><img src="docs/screenshots/2-product.png" alt="Product history"></a><br><sub>Product history</sub></td></tr>
<tr><td width="50%" valign="top"><a href="docs/screenshots/3-health.png"><img src="docs/screenshots/3-health.png" alt="Crawl runs"></a><br><sub>Crawl runs</sub></td><td width="50%" valign="top"><a href="docs/screenshots/4-grafana.png"><img src="docs/screenshots/4-grafana.png" alt="Grafana dashboard: Crawler health"></a><br><sub>Grafana dashboard: Crawler health</sub></td></tr>
<tr><td width="50%" valign="top"><a href="docs/screenshots/5-fault-drill.png"><img src="docs/screenshots/5-fault-drill.png" alt="Fault drill: 10% of product layouts broken, crawl.unhealthy raised"></a><br><sub>Fault drill: 10% of product layouts broken, crawl.unhealthy raised</sub></td></tr>
</table>
<!-- gallery:screenshots:end -->

## Architecture

<!-- gallery:architecture:start -->
Nine draw.io diagrams; source in `docs/diagrams/architecture.drawio`. Click for full size.

<table>
<tr><td width="33%" valign="top"><a href="docs/diagrams/1-context.png"><img src="docs/diagrams/1-context.png" alt="1. System context"></a><br><sub>1. System context</sub></td><td width="33%" valign="top"><a href="docs/diagrams/2-containers.png"><img src="docs/diagrams/2-containers.png" alt="2. Containers"></a><br><sub>2. Containers</sub></td><td width="33%" valign="top"><a href="docs/diagrams/3-deployment.png"><img src="docs/diagrams/3-deployment.png" alt="3. Deployment (AWS)"></a><br><sub>3. Deployment (AWS)</sub></td></tr>
<tr><td width="33%" valign="top"><a href="docs/diagrams/4-data-flow.png"><img src="docs/diagrams/4-data-flow.png" alt="4. Data flow"></a><br><sub>4. Data flow</sub></td><td width="33%" valign="top"><a href="docs/diagrams/5-sequence.png"><img src="docs/diagrams/5-sequence.png" alt="5. Sequence: a price change, with failures"></a><br><sub>5. Sequence: a price change, with failures</sub></td><td width="33%" valign="top"><a href="docs/diagrams/6-use-cases.png"><img src="docs/diagrams/6-use-cases.png" alt="6. Use cases"></a><br><sub>6. Use cases</sub></td></tr>
<tr><td width="33%" valign="top"><a href="docs/diagrams/7-modules.png"><img src="docs/diagrams/7-modules.png" alt="7. Modules"></a><br><sub>7. Modules</sub></td><td width="33%" valign="top"><a href="docs/diagrams/8-data-model.png"><img src="docs/diagrams/8-data-model.png" alt="8. ERD"></a><br><sub>8. ERD</sub></td><td width="33%" valign="top"><a href="docs/diagrams/9-state-machines.png"><img src="docs/diagrams/9-state-machines.png" alt="9. State machines"></a><br><sub>9. State machines</sub></td></tr>
</table>
<!-- gallery:architecture:end -->

## Run it

```sh
docker compose up -d --build          # 13 services; discovery starts at once
uv sync && uv run python scripts/smoke.py   # two passes, checks changes and webhooks
uv run python scripts/score.py        # precision and delay against the shop's truth
cd web && npm ci && npm run dev       # http://localhost:5192
```

Grafana: http://localhost:3302 (dashboard "Crawler health"). Fault drill:
`curl -X POST localhost:8092/admin/faults -H 'content-type: application/json' -d '{"error_percent":0.5,"slow_percent":0.2,"broken_percent":10}'`.

## Cloud version

`deploy/terraform`: VPC with private subnets and one NAT (a fixed egress IP that site owners can allowlist), ECS Fargate services (fetcher autoscaling 2 to 10 on CPU), EventBridge Scheduler for discovery, RDS PostgreSQL 17, ElastiCache Redis, an S3 bucket with 30-day expiry, an ALB with TLS, and CloudWatch alarms.

```sh
terraform apply -var image_py=<ecr>/pm-py:<tag> -var image_rust=<ecr>/pm-rust:<tag> -var certificate_arn=<acm> -var alarm_email=<you>
```

Rough monthly cost, us-east-1 on-demand: about $330, mostly RDS Multi-AZ m7g.large (about $190), NAT (about $35 plus traffic), 2 fetcher tasks, ElastiCache and the ALB.

## Decisions

<!-- gallery:decisions:start -->
- [0001. Rust fetcher for volume, Scrapy for discovery and JavaScript pages](docs/adr/0001-rust-fetcher-and-scrapy.md)
- [0002. Change detection inside one Postgres function](docs/adr/0002-change-detection-in-postgres.md)
- [0003. Adaptive revisit intervals with leased claims](docs/adr/0003-adaptive-revisits.md)
- [0004. What it crawls, and how politely](docs/adr/0004-targets-and-politeness.md)
<!-- gallery:decisions:end -->

## Limits

- Ground truth exists only for the test shop. For real sites, precision has to come from spot checks.
- Revisits are capped per site, so detection delay depends on how many products a site has and its rate cap.
- No proxy rotation or anti-bot handling, on purpose (ADR 0004).
- Replica scaling was not measurable on one laptop; on AWS the fetchers scale on CPU.

## Todo (needs the owner)

- AWS account and an ACM certificate, then `terraform apply` (about $330 a month as sized; smaller instances fit a demo).
- GitHub Actions billing, so CI runs (Rust, Python with Postgres, stack smoke, web, Terraform).
