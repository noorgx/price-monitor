# 0002. Change detection inside one Postgres function

Date: 2026-12-16. Status: accepted.

## Decision
`record_observations(jsonb)` takes a batch of observations from any crawler, in one round trip per batch:
1. Upserts each product and locks its row (`FOR UPDATE`).
2. Stores the observation.
3. Compares the new price and stock with the last known values and inserts a `changes` row for each difference. `UNIQUE (product_id, kind, observed_at)` means a replayed batch adds nothing.
4. Updates the product and its next visit time (ADR 0003).
5. Queues an `alert_outbox` row per change.

A page whose price could not be read is stored as an observation but is never a change, and the last good price is kept. A broken layout should not alert every customer that prices went to zero.

## Why not in application code
Two crawlers in two languages would each need the same rules. The row lock makes concurrent workers safe without a distributed lock. Batching 500 rows per call keeps the database round trips at about 4 per second at 2,000 pages per second.
