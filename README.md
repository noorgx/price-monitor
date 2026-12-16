# Price Monitor: distributed price and stock crawler with change alerts and health checks

Showcase project (not client work). Watches 50,000 products, revisits each one on an adaptive schedule, detects every price and stock change in Postgres, sends each change as a signed webhook, and checks its own crawls with Spidermon-style monitors.

Rust (tokio, reqwest, scraper, axum) · Scrapy + scrapy-redis + scrapy-playwright · Spidermon · PostgreSQL 17 · Redis · S3 (MinIO) · Prometheus + Grafana · FastAPI · React 19 + shadcn/ui · Terraform (AWS ECS Fargate, RDS, ElastiCache)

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

**Health checks catch real problems.** The browser spider first read JavaScript pages at the load event, before the price arrived. Its run failed the "price on 98% of items" check (94.5%) and raised a `crawl.unhealthy` webhook. Waiting for the price element fixed it: 2,006 of 2,007 pages. The same rules run on the Rust fetcher every minute.

**Fault drill:** with the shop told to break 10% of product layouts, the fetcher's next one-minute check failed with "price missing on 7.9% of pages (over 2%): layout change?". A `crawl.unhealthy` webhook went out, 3,049 broken pages went to S3 for debugging, and no price change was invented from a broken page.

Tests: 9 Python (parsing, signing, `record_observations` and `claim_due` against Postgres), 12 Rust (catalog truth, parsing, backoff, pacer).

## How it works

1. **Discovery** (Scrapy, every 30 min) walks the catalog and registers products with their listing price.
2. **Scheduler** claims due products with `claim_due()`: `FOR UPDATE SKIP LOCKED`, a 10 minute lease, and no new claims while 20,000 jobs are queued. Plain pages go to the Rust fetcher's Redis list; JavaScript pages go to the browser spider.
3. **Rust fetcher** paces requests per site, parses with CSS and falls back to JSON-LD, and records observations in batches of 500.
   - A 5xx or timeout retries at 2 s, 8 s and 32 s through a Redis sorted set, then goes to `fetch:dead`.
   - A page without a price is archived to S3 for debugging.
4. **`record_observations()`** in Postgres locks each product row, compares, and inserts changes (unique per visit) and alert rows. It also adapts the revisit interval: halved after a change, x1.5 after none, between 1 minute and 6 hours.
5. **Alert worker** claims outbox rows with `SKIP LOCKED` and POSTs each change signed with HMAC-SHA256 over the timestamp and body. Failures retry with doubling backoff up to 6 times, then the row is marked dead.
6. **Health:** Spidermon checks each Scrapy run (item count, 5xx under 5%, price on 98% of items, normal finish). The fetcher applies the same rules every minute. A failed run raises `crawl.unhealthy`. Prometheus scrapes the fetcher, scheduler and alert worker; Grafana shows pages/s, latency percentiles, queues and verdicts.

## Screenshots

| | |
|---|---|
| ![Overview](docs/screenshots/1-overview.png) | ![Product history](docs/screenshots/2-product.png) |
| ![Crawl runs](docs/screenshots/3-health.png) | ![Grafana](docs/screenshots/4-grafana.png) |
| ![Fault drill](docs/screenshots/5-fault-drill.png) | |

## Architecture

Nine draw.io diagrams in `docs/diagrams/architecture.drawio` (PNG next to it):

| | |
|---|---|
| ![Context](docs/diagrams/1-context.png) | ![Containers](docs/diagrams/2-containers.png) |
| ![Deployment](docs/diagrams/3-deployment-aws.png) | ![Data flow](docs/diagrams/4-data-flow.png) |
| ![Sequence](docs/diagrams/5-sequence.png) | ![Use cases](docs/diagrams/6-use-cases.png) |
| ![Modules](docs/diagrams/7-modules.png) | ![ERD](docs/diagrams/8-erd.png) |
| ![State machines](docs/diagrams/9-state-machines.png) | |

Decisions: `docs/adr/` (Rust fetcher plus Scrapy, change detection in Postgres, adaptive revisits, targets and politeness).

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

## Run it

```sh
docker compose up -d --build          # 13 services; discovery starts at once
uv sync && uv run python scripts/smoke.py   # two passes, checks changes and webhooks
uv run python scripts/score.py        # precision and delay against the shop's truth
cd web && npm ci && npm run dev       # http://localhost:5192
```

Grafana: http://localhost:3302 (dashboard "Crawler health"). Fault drill:
`curl -X POST localhost:8092/admin/faults -H 'content-type: application/json' -d '{"error_percent":0.5,"slow_percent":0.2,"broken_percent":10}'`.

## Deploy

`deploy/terraform`: VPC with private subnets and one NAT (a fixed egress IP that site owners can allowlist), ECS Fargate services (fetcher autoscaling 2 to 10 on CPU), EventBridge Scheduler for discovery, RDS PostgreSQL 17, ElastiCache Redis, an S3 bucket with 30-day expiry, an ALB with TLS, and CloudWatch alarms.

```sh
terraform apply -var image_py=<ecr>/pm-py:<tag> -var image_rust=<ecr>/pm-rust:<tag> -var certificate_arn=<acm> -var alarm_email=<you>
```

Rough monthly cost, us-east-1 on-demand: about $330, mostly RDS Multi-AZ m7g.large (about $190), NAT (about $35 plus traffic), 2 fetcher tasks, ElastiCache and the ALB.

## Todo (needs the owner)

- AWS account and an ACM certificate, then `terraform apply` (about $330 a month as sized; smaller instances fit a demo).
- GitHub Actions billing, so CI runs (Rust, Python with Postgres, stack smoke, web, Terraform).

## Limits

- Ground truth exists only for the test shop. For real sites, precision has to come from spot checks.
- Revisits are capped per site, so detection delay depends on how many products a site has and its rate cap.
- No proxy rotation or anti-bot handling, on purpose (ADR 0004).
- Replica scaling was not measurable on one laptop; on AWS the fetchers scale on CPU.
