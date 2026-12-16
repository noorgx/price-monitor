-- Price monitor schema. Applied by db/migrate.py (idempotent: every statement is IF NOT EXISTS or
-- CREATE OR REPLACE). Money in integer cents, times with time zone.

CREATE TABLE IF NOT EXISTS sites (
    id          smallserial PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    base_url    text NOT NULL,
    -- Politeness: the fetcher never exceeds this per site.
    max_rps     integer NOT NULL DEFAULT 50 CHECK (max_rps > 0),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS products (
    id               bigserial PRIMARY KEY,
    site_id          smallint NOT NULL REFERENCES sites (id),
    url              text NOT NULL UNIQUE,
    sku              text,
    title            text,
    needs_browser    boolean NOT NULL DEFAULT false,
    price_cents      bigint CHECK (price_cents >= 0),
    in_stock         boolean,
    first_seen_at    timestamptz NOT NULL DEFAULT now(),
    last_seen_at     timestamptz,
    -- Adaptive revisit: halves after a change, grows 1.5x when nothing changed.
    interval_seconds integer NOT NULL DEFAULT 600 CHECK (interval_seconds BETWEEN 60 AND 21600),
    next_due_at      timestamptz NOT NULL DEFAULT now(),
    fetch_count      integer NOT NULL DEFAULT 0,
    change_count     integer NOT NULL DEFAULT 0
);
-- The scheduler's query: due products, oldest first.
CREATE INDEX IF NOT EXISTS products_due ON products (next_due_at);
CREATE INDEX IF NOT EXISTS products_site ON products (site_id);

CREATE TABLE IF NOT EXISTS observations (
    product_id   bigint NOT NULL REFERENCES products (id),
    observed_at  timestamptz NOT NULL DEFAULT now(),
    price_cents  bigint,
    in_stock     boolean,
    source       text NOT NULL CHECK (source IN ('rust', 'scrapy', 'browser')),
    http_status  smallint,
    ms           integer
);
-- Price history for one product.
CREATE INDEX IF NOT EXISTS observations_product_time ON observations (product_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS changes (
    id           bigserial PRIMARY KEY,
    product_id   bigint NOT NULL REFERENCES products (id),
    kind         text NOT NULL CHECK (kind IN ('price', 'stock')),
    old_value    text,
    new_value    text,
    observed_at  timestamptz NOT NULL,
    -- One change of a kind per product per observation: a replayed batch adds nothing.
    UNIQUE (product_id, kind, observed_at)
);
CREATE INDEX IF NOT EXISTS changes_time ON changes (observed_at DESC);

-- Alert delivery with retries; the worker claims rows with SKIP LOCKED.
CREATE TABLE IF NOT EXISTS alert_outbox (
    change_id        bigint PRIMARY KEY REFERENCES changes (id),
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'dead')),
    attempts         smallint NOT NULL DEFAULT 0,
    next_attempt_at  timestamptz NOT NULL DEFAULT now(),
    last_error       text,
    sent_at          timestamptz
);
CREATE INDEX IF NOT EXISTS alert_outbox_due ON alert_outbox (next_attempt_at) WHERE status = 'pending';

-- One row per crawl (Scrapy spider run or a fetcher interval), with the monitor verdicts.
CREATE TABLE IF NOT EXISTS crawl_runs (
    id           bigserial PRIMARY KEY,
    crawler      text NOT NULL,
    started_at   timestamptz NOT NULL,
    finished_at  timestamptz,
    pages        integer NOT NULL DEFAULT 0,
    items        integer NOT NULL DEFAULT 0,
    errors       integer NOT NULL DEFAULT 0,
    monitors_ok  boolean,
    failures     jsonb NOT NULL DEFAULT '[]',
    stats        jsonb NOT NULL DEFAULT '{}',
    -- Set when the alert worker has reported a failed run.
    alerted_at   timestamptz
);
ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS alerted_at timestamptz;
CREATE INDEX IF NOT EXISTS crawl_runs_time ON crawl_runs (started_at DESC);

-- Records a batch of observations and returns the changes it found.
-- Input: jsonb array of {url, site, sku, title, price_cents, in_stock, source, http_status, ms, needs_browser}.
-- A missing price (layout broke) is stored as an observation but never as a change.
CREATE OR REPLACE FUNCTION record_observations(batch jsonb)
RETURNS TABLE (product_id bigint, kind text, old_value text, new_value text)
LANGUAGE plpgsql AS $$
DECLARE
    o       jsonb;
    p       products%ROWTYPE;
    sid     smallint;
    now_    timestamptz := clock_timestamp();
    newp    bigint;
    news    boolean;
    changed boolean;
BEGIN
    FOR o IN SELECT * FROM jsonb_array_elements(batch) LOOP
        SELECT id INTO sid FROM sites WHERE name = o->>'site';
        IF sid IS NULL THEN
            RAISE EXCEPTION 'unknown site %', o->>'site';
        END IF;
        newp := (o->>'price_cents')::bigint;
        news := (o->>'in_stock')::boolean;

        INSERT INTO products AS t (site_id, url, sku, title, needs_browser)
        VALUES (sid, o->>'url', o->>'sku', o->>'title', coalesce((o->>'needs_browser')::boolean, false))
        ON CONFLICT (url) DO UPDATE SET sku = coalesce(excluded.sku, t.sku), title = coalesce(excluded.title, t.title)
        RETURNING * INTO p;
        -- Lock the row so two workers cannot both record the same change.
        SELECT * INTO p FROM products WHERE id = p.id FOR UPDATE;

        INSERT INTO observations (product_id, observed_at, price_cents, in_stock, source, http_status, ms)
        VALUES (p.id, now_, newp, news, o->>'source', (o->>'http_status')::smallint, (o->>'ms')::integer);

        changed := false;
        IF newp IS NOT NULL AND p.price_cents IS NOT NULL AND newp <> p.price_cents THEN
            INSERT INTO changes (product_id, kind, old_value, new_value, observed_at)
            VALUES (p.id, 'price', p.price_cents::text, newp::text, now_) ON CONFLICT DO NOTHING;
            product_id := p.id; kind := 'price'; old_value := p.price_cents::text; new_value := newp::text;
            RETURN NEXT;
            changed := true;
        END IF;
        IF news IS NOT NULL AND p.in_stock IS NOT NULL AND news <> p.in_stock THEN
            INSERT INTO changes (product_id, kind, old_value, new_value, observed_at)
            VALUES (p.id, 'stock', p.in_stock::text, news::text, now_) ON CONFLICT DO NOTHING;
            product_id := p.id; kind := 'stock'; old_value := p.in_stock::text; new_value := news::text;
            RETURN NEXT;
            changed := true;
        END IF;

        UPDATE products SET
            price_cents      = coalesce(newp, price_cents),
            in_stock         = coalesce(news, in_stock),
            last_seen_at     = now_,
            fetch_count      = fetch_count + 1,
            change_count     = change_count + changed::int,
            interval_seconds = CASE
                WHEN changed THEN greatest(60, interval_seconds / 2)
                WHEN newp IS NULL THEN interval_seconds
                ELSE least(21600, (interval_seconds * 3) / 2) END,
            next_due_at      = now_ + make_interval(secs => CASE
                WHEN changed THEN greatest(60, interval_seconds / 2)
                ELSE least(21600, (interval_seconds * 3) / 2) END)
        WHERE id = p.id;
    END LOOP;

    -- Every new change gets an alert row.
    INSERT INTO alert_outbox (change_id)
    SELECT c.id FROM changes c WHERE c.observed_at = now_ ON CONFLICT DO NOTHING;
END;
$$;

-- Claims due products for crawling: moves next_due_at forward by a lease so a crashed worker's
-- products come back after 10 minutes, and two schedulers never hand out the same product.
CREATE OR REPLACE FUNCTION claim_due(max_rows integer)
RETURNS TABLE (id bigint, url text, needs_browser boolean, site text)
LANGUAGE sql AS $$
    WITH due AS (
        SELECT p.id FROM products p
        WHERE p.next_due_at <= now()
        ORDER BY p.next_due_at
        LIMIT max_rows
        FOR UPDATE SKIP LOCKED
    )
    UPDATE products p SET next_due_at = now() + interval '10 minutes'
    FROM due, sites s
    WHERE p.id = due.id AND s.id = p.site_id
    RETURNING p.id, p.url, p.needs_browser, s.name;
$$;

INSERT INTO sites (name, base_url, max_rps) VALUES
    ('northgate', 'http://shop:8092', 400),
    ('books', 'https://books.toscrape.com', 2)
ON CONFLICT (name) DO NOTHING;
