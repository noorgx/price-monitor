//! High-volume product page fetcher. Reads jobs from Redis, fetches with a per-site rate cap,
//! parses, and records observations in Postgres in batches (change detection happens in the
//! database, in `record_observations`). Failed fetches retry with backoff through a Redis sorted
//! set; after 3 attempts a job goes to the `fetch:dead` list. Pages that load but do not parse are
//! archived to S3 for debugging, and JavaScript pages are handed to the Scrapy browser spider.

mod parse;

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result};
use prometheus::{
    Encoder, HistogramOpts, HistogramVec, IntCounterVec, IntGauge, Opts, Registry, TextEncoder,
};
use redis::AsyncCommands;
use serde::{Deserialize, Serialize};
use tokio::sync::{Mutex, mpsc};

pub const QUEUE: &str = "fetch:urls";
pub const RETRY: &str = "fetch:retry";
pub const DEAD: &str = "fetch:dead";
pub const BROWSER: &str = "browser:start_urls";
const MAX_ATTEMPTS: u32 = 3;

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Job {
    pub url: String,
    pub site: String,
    #[serde(default)]
    pub attempt: u32,
}

struct Metrics {
    registry: Registry,
    fetched: IntCounterVec,
    seconds: HistogramVec,
    changes: IntCounterVec,
    queue: IntGauge,
    retry: IntGauge,
    dead: IntGauge,
}

impl Metrics {
    fn new() -> Result<Self> {
        let registry = Registry::new();
        let fetched = IntCounterVec::new(
            Opts::new("fetcher_pages_total", "Pages by site and outcome"),
            &["site", "outcome"],
        )?;
        let seconds = HistogramVec::new(
            HistogramOpts::new("fetcher_fetch_seconds", "Fetch time").buckets(vec![
                0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0,
            ]),
            &["site"],
        )?;
        let changes = IntCounterVec::new(
            Opts::new("fetcher_changes_total", "Changes found"),
            &["kind"],
        )?;
        let queue = IntGauge::new("fetcher_queue_depth", "Jobs waiting")?;
        let retry = IntGauge::new("fetcher_retry_depth", "Jobs waiting for a retry")?;
        let dead = IntGauge::new("fetcher_dead_depth", "Jobs that gave up")?;
        for c in [
            Box::new(fetched.clone()) as Box<dyn prometheus::core::Collector>,
            Box::new(seconds.clone()),
            Box::new(changes.clone()),
            Box::new(queue.clone()),
            Box::new(retry.clone()),
            Box::new(dead.clone()),
        ] {
            registry.register(c)?;
        }
        Ok(Self {
            registry,
            fetched,
            seconds,
            changes,
            queue,
            retry,
            dead,
        })
    }
}

/// A per-site pacer: requests to one site are spaced at least 1/rps apart.
struct Pacer {
    next: Mutex<Instant>,
    gap: Duration,
}

impl Pacer {
    fn new(rps: u32) -> Self {
        Self {
            next: Mutex::new(Instant::now()),
            gap: Duration::from_secs_f64(1.0 / rps.max(1) as f64),
        }
    }

    async fn wait(&self) {
        let at = {
            let mut next = self.next.lock().await;
            let now = Instant::now();
            let at = (*next).max(now);
            *next = at + self.gap;
            at
        };
        tokio::time::sleep_until(at.into()).await;
    }
}

struct Ctx {
    http: reqwest::Client,
    redis: redis::aio::MultiplexedConnection,
    pacers: HashMap<String, Pacer>,
    metrics: Metrics,
    out: mpsc::Sender<serde_json::Value>,
    bucket: Option<Box<s3::Bucket>>,
    pages: AtomicU64,
    errors: AtomicU64,
    parse_failures: AtomicU64,
}

fn unix() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs_f64()
}

/// Backoff before retry n (1-based): 2 s, 8 s, 32 s.
pub fn backoff(attempt: u32) -> f64 {
    2f64 * 4f64.powi(attempt.saturating_sub(1) as i32)
}

async fn fail(ctx: &Ctx, mut job: Job, why: &str) -> Result<()> {
    ctx.errors.fetch_add(1, Ordering::Relaxed);
    ctx.metrics
        .fetched
        .with_label_values(&[&job.site, why])
        .inc();
    job.attempt += 1;
    let mut r = ctx.redis.clone();
    if job.attempt >= MAX_ATTEMPTS {
        r.lpush::<_, _, ()>(DEAD, serde_json::to_string(&job)?)
            .await?;
    } else {
        r.zadd::<_, _, _, ()>(
            RETRY,
            serde_json::to_string(&job)?,
            unix() + backoff(job.attempt),
        )
        .await?;
    }
    Ok(())
}

async fn handle(ctx: Arc<Ctx>, job: Job) -> Result<()> {
    if let Some(p) = ctx.pacers.get(&job.site) {
        p.wait().await;
    }
    let started = Instant::now();
    let resp = match ctx.http.get(&job.url).send().await {
        Ok(r) => r,
        Err(e) => {
            return fail(
                &ctx,
                job,
                if e.is_timeout() { "timeout" } else { "network" },
            )
            .await;
        }
    };
    let status = resp.status();
    if status.is_server_error() || status.as_u16() == 429 {
        return fail(&ctx, job, "http_5xx").await;
    }
    let body = resp.text().await.unwrap_or_default();
    let secs = started.elapsed().as_secs_f64();
    ctx.metrics
        .seconds
        .with_label_values(&[&job.site])
        .observe(secs);
    ctx.pages.fetch_add(1, Ordering::Relaxed);
    if !status.is_success() {
        ctx.metrics
            .fetched
            .with_label_values(&[&job.site, "http_4xx"])
            .inc();
        return Ok(());
    }
    let p = parse::product(&body);
    let outcome = if p.needs_browser {
        // The browser spider renders it; it records the observation itself.
        let mut r = ctx.redis.clone();
        r.lpush::<_, _, ()>(
            BROWSER,
            serde_json::json!({"url": job.url, "site": job.site}).to_string(),
        )
        .await?;
        "needs_browser"
    } else if p.price_cents.is_none() {
        ctx.parse_failures.fetch_add(1, Ordering::Relaxed);
        if let Some(b) = &ctx.bucket {
            let key = format!(
                "parse-failures/{}/{}/{:x}.html",
                job.site,
                (unix() as u64) / 86_400,
                unix().to_bits()
            );
            if let Err(e) = b
                .put_object_with_content_type(&key, body.as_bytes(), "text/html")
                .await
            {
                tracing::warn!(error = %e, "archive failed");
            }
        }
        "parse_failed"
    } else {
        "ok"
    };
    ctx.metrics
        .fetched
        .with_label_values(&[&job.site, outcome])
        .inc();
    ctx.out
        .send(serde_json::json!({
            "url": job.url, "site": job.site, "sku": p.sku, "title": p.title, "price_cents": p.price_cents,
            "in_stock": p.in_stock, "source": "rust", "http_status": status.as_u16(), "ms": (secs * 1000.0) as i64,
            "needs_browser": p.needs_browser,
        }))
        .await?;
    Ok(())
}

/// Collects observations and records them in batches of up to 500 or every 250 ms.
async fn writer(
    db: tokio_postgres::Client,
    mut rx: mpsc::Receiver<serde_json::Value>,
    metrics: Arc<Ctx>,
) {
    let mut batch = Vec::with_capacity(500);
    loop {
        let first = rx.recv().await;
        let Some(first) = first else { break };
        batch.push(first);
        let deadline = tokio::time::sleep(Duration::from_millis(250));
        tokio::pin!(deadline);
        while batch.len() < 500 {
            tokio::select! {
                v = rx.recv() => match v { Some(v) => batch.push(v), None => break },
                _ = &mut deadline => break,
            }
        }
        let arr = serde_json::Value::Array(std::mem::take(&mut batch));
        match db
            .query(
                "SELECT kind FROM record_observations($1::text::jsonb)",
                &[&arr.to_string()],
            )
            .await
        {
            Ok(rows) => {
                for r in rows {
                    let kind: String = r.get(0);
                    metrics.metrics.changes.with_label_values(&[&kind]).inc();
                }
            }
            Err(e) => tracing::error!(error = %e, "record_observations failed"),
        }
    }
}

/// Moves retries whose time has come back onto the main queue.
async fn retry_mover(mut r: redis::aio::MultiplexedConnection) {
    loop {
        let due: Vec<String> = r
            .zrangebyscore_limit(RETRY, 0f64, unix(), 0, 500)
            .await
            .unwrap_or_default();
        for j in due {
            let removed: i64 = r.zrem(RETRY, &j).await.unwrap_or(0);
            if removed == 1 {
                let _: Result<(), _> = r.rpush(QUEUE, &j).await;
            }
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
}

/// Every minute: a crawl_runs row with this interval's counts and the monitor verdicts.
async fn health(db: Arc<tokio_postgres::Client>, ctx: Arc<Ctx>) {
    loop {
        let started = chrono_now(&db).await;
        tokio::time::sleep(Duration::from_secs(60)).await;
        let pages = ctx.pages.swap(0, Ordering::Relaxed) as i32;
        let errors = ctx.errors.swap(0, Ordering::Relaxed) as i32;
        let pf = ctx.parse_failures.swap(0, Ordering::Relaxed) as i32;
        if pages + errors == 0 {
            continue;
        }
        let mut failures = vec![];
        let err_rate = errors as f64 / (pages + errors) as f64;
        if err_rate > 0.05 {
            failures.push(format!("error rate {:.1}% is over 5%", err_rate * 100.0));
        }
        let pf_rate = pf as f64 / pages.max(1) as f64;
        if pf_rate > 0.02 {
            failures.push(format!(
                "price missing on {:.1}% of pages (over 2%): layout change?",
                pf_rate * 100.0
            ));
        }
        let stats = serde_json::json!({"parse_failures": pf, "error_rate": err_rate, "parse_failure_rate": pf_rate});
        let _ = db
            .execute(
                "INSERT INTO crawl_runs (crawler, started_at, finished_at, pages, items, errors, monitors_ok, failures, stats) \
                 VALUES ('rust-fetcher', $1::text::timestamptz, now(), $2, $3, $4, $5, $6::text::jsonb, $7::text::jsonb)",
                &[&started, &pages, &(pages - pf), &errors, &failures.is_empty(), &serde_json::to_string(&failures).unwrap(), &stats.to_string()],
            )
            .await;
    }
}

async fn chrono_now(db: &tokio_postgres::Client) -> String {
    db.query_one("SELECT now()::text", &[])
        .await
        .map(|r| r.get::<_, String>(0))
        .unwrap_or_default()
}

async fn metrics_server(ctx: Arc<Ctx>, addr: String) -> Result<()> {
    let app = axum::Router::new()
        .route(
            "/metrics",
            axum::routing::get(move || {
                let ctx = ctx.clone();
                async move {
                    let mut r = ctx.redis.clone();
                    ctx.metrics.queue.set(r.llen(QUEUE).await.unwrap_or(0));
                    ctx.metrics.retry.set(r.zcard(RETRY).await.unwrap_or(0));
                    ctx.metrics.dead.set(r.llen(DEAD).await.unwrap_or(0));
                    let mut buf = vec![];
                    TextEncoder::new()
                        .encode(&ctx.metrics.registry.gather(), &mut buf)
                        .unwrap();
                    String::from_utf8(buf).unwrap()
                }
            }),
        )
        .route("/health", axum::routing::get(|| async { "ok" }));
    axum::serve(tokio::net::TcpListener::bind(addr).await?, app).await?;
    Ok(())
}

fn site_rps() -> HashMap<String, u32> {
    std::env::var("SITE_RPS")
        .unwrap_or_else(|_| "northgate:400,books:2".into())
        .split(',')
        .filter_map(|kv| {
            kv.split_once(':')
                .and_then(|(k, v)| Some((k.trim().to_string(), v.trim().parse().ok()?)))
        })
        .collect()
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .json()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();
    let concurrency: usize = std::env::var("CONCURRENCY")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(128);
    let redis_url = std::env::var("REDIS_URL").unwrap_or_else(|_| "redis://127.0.0.1:63800".into());
    let pg = std::env::var("DATABASE_URL").unwrap_or_else(|_| {
        "host=127.0.0.1 port=54480 user=monitor password=monitor dbname=monitor".into()
    });

    let redis = redis::Client::open(redis_url)?
        .get_multiplexed_async_connection()
        .await
        .context("redis")?;
    let connect = || async {
        let (client, conn) = tokio_postgres::connect(&pg, tokio_postgres::NoTls)
            .await
            .context("postgres")?;
        tokio::spawn(async move {
            if let Err(e) = conn.await {
                tracing::error!(error = %e, "postgres connection");
            }
        });
        anyhow::Ok(client)
    };
    let bucket = match (std::env::var("S3_ENDPOINT"), std::env::var("S3_BUCKET")) {
        (Ok(endpoint), Ok(name)) => {
            let region = s3::Region::Custom {
                region: "us-east-1".into(),
                endpoint,
            };
            let creds = s3::creds::Credentials::from_env_specific(
                Some("S3_ACCESS_KEY"),
                Some("S3_SECRET_KEY"),
                None,
                None,
            )?;
            Some(s3::Bucket::new(&name, region, creds)?.with_path_style())
        }
        _ => None,
    };
    let (tx, rx) = mpsc::channel(4096);
    let ctx = Arc::new(Ctx {
        http: reqwest::Client::builder()
            .timeout(Duration::from_secs(10))
            .user_agent("price-monitor-fetcher/0.1 (showcase crawler)")
            .pool_max_idle_per_host(concurrency)
            .build()?,
        redis: redis.clone(),
        pacers: site_rps()
            .into_iter()
            .map(|(k, v)| (k, Pacer::new(v)))
            .collect(),
        metrics: Metrics::new()?,
        out: tx,
        bucket,
        pages: AtomicU64::new(0),
        errors: AtomicU64::new(0),
        parse_failures: AtomicU64::new(0),
    });
    tokio::spawn(writer(connect().await?, rx, ctx.clone()));
    tokio::spawn(health(Arc::new(connect().await?), ctx.clone()));
    tokio::spawn(retry_mover(redis.clone()));
    tokio::spawn(metrics_server(
        ctx.clone(),
        std::env::var("METRICS_ADDR").unwrap_or_else(|_| "0.0.0.0:9300".into()),
    ));

    tracing::info!(concurrency, "fetcher started");
    let slots = Arc::new(tokio::sync::Semaphore::new(concurrency));
    let mut r = redis.clone();
    loop {
        tokio::select! {
            _ = tokio::signal::ctrl_c() => break,
            popped = r.blpop::<_, Option<(String, String)>>(QUEUE, 1.0) => {
                let Some((_, raw)) = popped.unwrap_or(None) else { continue };
                let Ok(job) = serde_json::from_str::<Job>(&raw) else { tracing::warn!(raw, "bad job"); continue };
                let permit = slots.clone().acquire_owned().await?;
                let ctx = ctx.clone();
                tokio::spawn(async move {
                    if let Err(e) = handle(ctx, job).await {
                        tracing::error!(error = %e, "job failed");
                    }
                    drop(permit);
                });
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn backoff_grows() {
        assert_eq!([backoff(1), backoff(2), backoff(3)], [2.0, 8.0, 32.0]);
    }

    #[test]
    fn site_rates_parse() {
        // SAFETY: tests in this module do not read SITE_RPS concurrently.
        unsafe { std::env::set_var("SITE_RPS", "a:10, b:3") };
        let m = site_rps();
        assert_eq!(m["a"], 10);
        assert_eq!(m["b"], 3);
    }

    #[tokio::test]
    async fn pacer_spaces_requests() {
        let p = Pacer::new(100);
        let t = Instant::now();
        for _ in 0..11 {
            p.wait().await;
        }
        assert!(
            t.elapsed() >= Duration::from_millis(95),
            "{:?}",
            t.elapsed()
        );
    }
}
