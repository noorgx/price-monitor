# 0003. Adaptive revisit intervals with leased claims

Date: 2026-12-16. Status: accepted.

## Decision
- **Interval:** each product carries `interval_seconds`, starting at 600. A visit that finds a change halves it (minimum 60 s). A visit with no change multiplies it by 1.5 (maximum 6 h). Pages that move often get checked often, and static pages stop costing requests.
- **Claims:** the scheduler claims due products with `claim_due(n)`: `FOR UPDATE SKIP LOCKED`, which pushes `next_due_at` 10 minutes ahead as a lease. Two schedulers never hand out the same product, and a job lost in a crash comes back after the lease.
- **Backpressure:** the scheduler stops claiming while the fetch queue holds 20,000 jobs, so Redis never grows without bound when crawlers fall behind.

## Trade-off
A product that changes twice between visits shows only the last change. `scripts/score.py` measures how often that happens against the shop's ground truth.
