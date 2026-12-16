//! A self-hosted test shop: a deterministic catalog whose prices and stock change on a clock, so the
//! crawler has something real to detect and a ground truth to be scored against. It also injects
//! faults (5xx, slow pages, broken layouts) to exercise the crawler's health monitoring.
//!
//! Every value comes from a hash of (product id, time step), so any process can compute the truth.

use std::sync::Arc;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use axum::extract::{Path, Query, State};
use axum::http::{StatusCode, header};
use axum::response::{Html, IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::{Deserialize, Serialize};

const PER_PAGE: u64 = 48;
const CATEGORIES: [&str; 12] = [
    "laptops", "phones", "audio", "cameras", "kitchen", "garden", "tools", "toys", "books",
    "sports", "office", "lighting",
];
const ADJ: [&str; 16] = [
    "Compact", "Pro", "Ultra", "Classic", "Smart", "Mini", "Max", "Eco", "Studio", "Travel",
    "Rugged", "Slim", "Prime", "Air", "Core", "Neo",
];
const NOUN: [&str; 12] = [
    "X1", "S7", "Model 3", "One", "Series 9", "Lite", "Go", "Plus", "Edge", "Flex", "Duo", "Wave",
];

/// splitmix64: a fast, well-mixed hash of two numbers.
pub fn mix(a: u64, b: u64) -> u64 {
    let mut z = a.wrapping_mul(0x9E37_79B9_7F4A_7C15) ^ b.wrapping_add(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

#[derive(Clone)]
struct Config {
    products: u64,
    tick_seconds: u64,
    change_percent: u64,
    started: u64,
}

#[derive(Default)]
struct Faults {
    // Parts per 10,000.
    error: AtomicU32,
    slow: AtomicU32,
    broken: AtomicU32,
}

struct App {
    cfg: Config,
    faults: Faults,
    counter: AtomicU64,
    requests: AtomicU64,
}

#[derive(Serialize, Clone, Debug, PartialEq)]
pub struct Product {
    id: u64,
    sku: String,
    title: String,
    category: &'static str,
    price_cents: u64,
    in_stock: bool,
    step: u64,
    /// The step at which the current price was set.
    price_since_step: u64,
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs()
}

impl Config {
    fn step(&self, at: u64) -> u64 {
        (at.saturating_sub(self.started)) / self.tick_seconds
    }

    fn changes_at(&self, id: u64, step: u64) -> bool {
        step > 0 && mix(id, step) % 100 < self.change_percent
    }

    /// The truth for one product at a time step.
    pub fn product(&self, id: u64, step: u64) -> Product {
        let base = 499 + mix(id, 1) % 150_000; // $4.99 to $1,504.99
        // The price is set by the latest change at or before this step (looking back at most 500 steps).
        let since = (step.saturating_sub(500)..=step)
            .rev()
            .find(|s| self.changes_at(id, *s))
            .unwrap_or(0);
        let factor = if since == 0 {
            100
        } else {
            80 + mix(id, since) % 41
        }; // 80% to 120% of base
        let price = (base * factor / 100) / 10 * 10 + 9; // ends in 9 cents
        let in_stock = mix(id ^ 0xAB, step / 3) % 100 >= 8;
        Product {
            id,
            sku: format!("SKU-{:06}", id),
            title: format!(
                "{} {} {}",
                ADJ[(mix(id, 2) % 16) as usize],
                NOUN[(mix(id, 3) % 12) as usize],
                id
            ),
            category: CATEGORIES[(id % CATEGORIES.len() as u64) as usize],
            price_cents: price,
            in_stock,
            step,
            price_since_step: since,
        }
    }
}

fn money(cents: u64) -> String {
    let d = cents / 100;
    let mut s = d.to_string();
    let mut i = s.len() as i64 - 3;
    while i > 0 {
        s.insert(i as usize, ',');
        i -= 3;
    }
    format!("${s}.{:02}", cents % 100)
}

fn page(title: &str, body: &str) -> String {
    format!(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{title} | Northgate Supply</title>\
         <link rel=\"stylesheet\" href=\"/static/site.css\"></head><body><header class=\"site\"><a href=\"/\">Northgate Supply</a></header>\
         <main>{body}</main><footer>Test shop for crawler development. Prices change every few minutes.</footer></body></html>"
    )
}

/// Pages whose product data is rendered by JavaScript (a crawler needs a browser for them).
fn is_js(id: u64) -> bool {
    id.is_multiple_of(25)
}

impl App {
    /// Decides a fault for this request: 0 none, 1 error, 2 slow, 3 broken layout.
    fn fault(&self) -> u8 {
        let n = self.counter.fetch_add(1, Ordering::Relaxed);
        let r = (mix(n, 0xFA17) % 10_000) as u32;
        let e = self.faults.error.load(Ordering::Relaxed);
        let s = self.faults.slow.load(Ordering::Relaxed);
        let b = self.faults.broken.load(Ordering::Relaxed);
        if r < e {
            1
        } else if r < e + s {
            2
        } else if r < e + s + b {
            3
        } else {
            0
        }
    }
}

async fn apply_fault(app: &App) -> Result<bool, Response> {
    app.requests.fetch_add(1, Ordering::Relaxed);
    match app.fault() {
        1 => Err((
            StatusCode::SERVICE_UNAVAILABLE,
            [(header::RETRY_AFTER, "2")],
            "temporarily unavailable",
        )
            .into_response()),
        2 => {
            tokio::time::sleep(Duration::from_secs(3)).await;
            Ok(false)
        }
        3 => Ok(true),
        _ => Ok(false),
    }
}

async fn home(State(app): State<Arc<App>>) -> Html<String> {
    let links: String = CATEGORIES
        .iter()
        .map(|c| format!("<li><a class=\"cat\" href=\"/c/{c}\">{c}</a></li>"))
        .collect();
    Html(page(
        "Home",
        &format!(
            "<h1>Categories</h1><ul class=\"categories\">{links}</ul><p class=\"count\">{} products</p>",
            app.cfg.products
        ),
    ))
}

#[derive(Deserialize)]
struct PageQ {
    page: Option<u64>,
}

async fn category(
    State(app): State<Arc<App>>,
    Path(cat): Path<String>,
    Query(q): Query<PageQ>,
) -> Response {
    let Some(ci) = CATEGORIES.iter().position(|c| *c == cat) else {
        return StatusCode::NOT_FOUND.into_response();
    };
    if let Err(r) = apply_fault(&app).await {
        return r;
    }
    let ncat = CATEGORIES.len() as u64;
    let in_cat = app.cfg.products / ncat + u64::from((ci as u64) < app.cfg.products % ncat);
    let pages = in_cat.div_ceil(PER_PAGE).max(1);
    let p = q.page.unwrap_or(1).clamp(1, pages);
    let step = app.cfg.step(now());
    let mut items = String::new();
    for k in ((p - 1) * PER_PAGE)..(p * PER_PAGE).min(in_cat) {
        let id = k * ncat + ci as u64 + 1;
        let pr = app.cfg.product(id, step);
        items += &format!(
            "<li class=\"product\"><a href=\"/p/{id}\">{}</a> <span class=\"price\">{}</span></li>",
            pr.title,
            money(pr.price_cents)
        );
    }
    let next = if p < pages {
        format!(
            "<a class=\"next\" rel=\"next\" href=\"/c/{cat}?page={}\">Next</a>",
            p + 1
        )
    } else {
        String::new()
    };
    Html(page(&cat, &format!("<h1>{cat}</h1><p class=\"pager\">Page {p} of {pages}</p><ul class=\"products\">{items}</ul>{next}"))).into_response()
}

async fn product(State(app): State<Arc<App>>, Path(id): Path<u64>) -> Response {
    if id == 0 || id > app.cfg.products {
        return StatusCode::NOT_FOUND.into_response();
    }
    let broken = match apply_fault(&app).await {
        Err(r) => return r,
        Ok(b) => b,
    };
    let pr = app.cfg.product(id, app.cfg.step(now()));
    if is_js(id) {
        let body = format!(
            "<h1 class=\"title\" id=\"title\">Loading</h1><div id=\"offer\"></div>\
             <script>fetch('/api/p/{id}').then(r=>r.json()).then(p=>{{document.getElementById('title').textContent=p.title;\
             document.getElementById('offer').innerHTML='<span class=\"price\">'+p.price+'</span><div class=\"stock\">'+(p.in_stock?'In stock':'Out of stock')+'</div><span class=\"sku\">'+p.sku+'</span>';}});</script>"
        );
        return Html(page("Product", &body)).into_response();
    }
    let ld = serde_json::json!({
        "@context": "https://schema.org", "@type": "Product", "name": pr.title, "sku": pr.sku,
        "offers": {"@type": "Offer", "price": format!("{}.{:02}", pr.price_cents / 100, pr.price_cents % 100), "priceCurrency": "USD",
                   "availability": if pr.in_stock { "https://schema.org/InStock" } else { "https://schema.org/OutOfStock" }}
    });
    // A broken layout: the price element is renamed, as after a site redesign.
    let price_class = if broken { "cost-v2" } else { "price" };
    let body = format!(
        "<nav class=\"crumbs\"><a href=\"/c/{cat}\">{cat}</a></nav><h1 class=\"title\">{title}</h1>\
         <div class=\"offer\"><span class=\"{price_class}\">{price}</span><div class=\"stock\">{stock}</div></div>\
         <dl><dt>SKU</dt><dd class=\"sku\">{sku}</dd></dl>{ld}",
        cat = pr.category,
        title = pr.title,
        price = money(pr.price_cents),
        stock = if pr.in_stock {
            "In stock"
        } else {
            "Out of stock"
        },
        sku = pr.sku,
        ld = if broken {
            String::new()
        } else {
            format!("<script type=\"application/ld+json\">{ld}</script>")
        },
    );
    Html(page(&pr.title, &body)).into_response()
}

async fn api_product(State(app): State<Arc<App>>, Path(id): Path<u64>) -> Response {
    if id == 0 || id > app.cfg.products {
        return StatusCode::NOT_FOUND.into_response();
    }
    let pr = app.cfg.product(id, app.cfg.step(now()));
    Json(serde_json::json!({"title": pr.title, "sku": pr.sku, "price": money(pr.price_cents), "in_stock": pr.in_stock})).into_response()
}

async fn sitemap_index(State(app): State<Arc<App>>) -> Response {
    let n = app.cfg.products.div_ceil(10_000);
    let maps: String = (1..=n)
        .map(|i| format!("<sitemap><loc>/sitemap-{i}.xml</loc></sitemap>"))
        .collect();
    (
        [(header::CONTENT_TYPE, "application/xml")],
        format!("<?xml version=\"1.0\"?><sitemapindex>{maps}</sitemapindex>"),
    )
        .into_response()
}

async fn sitemap(State(app): State<Arc<App>>, Path(file): Path<String>) -> Response {
    let Some(i) = file
        .strip_prefix("sitemap-")
        .and_then(|f| f.strip_suffix(".xml"))
        .and_then(|n| n.parse::<u64>().ok())
    else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let from = (i - 1) * 10_000 + 1;
    let to = (i * 10_000).min(app.cfg.products);
    let urls: String = (from..=to)
        .map(|id| format!("<url><loc>/p/{id}</loc></url>"))
        .collect();
    (
        [(header::CONTENT_TYPE, "application/xml")],
        format!("<?xml version=\"1.0\"?><urlset>{urls}</urlset>"),
    )
        .into_response()
}

#[derive(Deserialize, Serialize)]
struct FaultsIn {
    error_percent: f64,
    slow_percent: f64,
    broken_percent: f64,
}

async fn set_faults(State(app): State<Arc<App>>, Json(f): Json<FaultsIn>) -> Json<FaultsIn> {
    let p = |v: f64| (v.clamp(0.0, 100.0) * 100.0) as u32;
    app.faults
        .error
        .store(p(f.error_percent), Ordering::Relaxed);
    app.faults.slow.store(p(f.slow_percent), Ordering::Relaxed);
    app.faults
        .broken
        .store(p(f.broken_percent), Ordering::Relaxed);
    Json(f)
}

#[derive(Deserialize)]
struct TruthQ {
    at: Option<u64>,
}

/// Ground truth for scoring: the product as of a unix time (default now).
async fn truth(
    State(app): State<Arc<App>>,
    Path(id): Path<u64>,
    Query(q): Query<TruthQ>,
) -> Json<Product> {
    Json(app.cfg.product(id, app.cfg.step(q.at.unwrap_or_else(now))))
}

async fn info(State(app): State<Arc<App>>) -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "products": app.cfg.products, "tick_seconds": app.cfg.tick_seconds, "change_percent": app.cfg.change_percent,
        "started": app.cfg.started, "step": app.cfg.step(now()), "requests": app.requests.load(Ordering::Relaxed),
    }))
}

fn env(k: &str, d: u64) -> u64 {
    std::env::var(k)
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(d)
}

#[tokio::main]
async fn main() {
    let cfg = Config {
        products: env("SHOP_PRODUCTS", 50_000),
        tick_seconds: env("SHOP_TICK_SECONDS", 120).max(1),
        change_percent: env("SHOP_CHANGE_PERCENT", 3),
        // A fixed start keeps the truth the same across restarts.
        started: env("SHOP_STARTED", 1_797_000_000),
    };
    let faults = Faults::default();
    faults
        .error
        .store(env("SHOP_ERROR_BPS", 50) as u32, Ordering::Relaxed);
    faults
        .slow
        .store(env("SHOP_SLOW_BPS", 20) as u32, Ordering::Relaxed);
    faults
        .broken
        .store(env("SHOP_BROKEN_BPS", 20) as u32, Ordering::Relaxed);
    let app = Arc::new(App {
        cfg,
        faults,
        counter: AtomicU64::new(0),
        requests: AtomicU64::new(0),
    });
    let router = Router::new()
        .route("/", get(home))
        .route("/c/{cat}", get(category))
        .route("/p/{id}", get(product))
        .route("/api/p/{id}", get(api_product))
        .route("/sitemap.xml", get(sitemap_index))
        .route("/{file}", get(sitemap))
        .route(
            "/robots.txt",
            get(|| async { "User-agent: *\nDisallow: /admin/\nSitemap: /sitemap.xml\n" }),
        )
        .route(
            "/static/site.css",
            get(|| async {
                (
                    [(header::CONTENT_TYPE, "text/css")],
                    "body{font-family:sans-serif;max-width:900px;margin:auto}",
                )
            }),
        )
        .route("/admin/faults", post(set_faults))
        .route("/admin/truth/{id}", get(truth))
        .route("/admin/info", get(info))
        .with_state(app);
    let addr = std::env::var("SHOP_ADDR").unwrap_or_else(|_| "0.0.0.0:8092".into());
    let listener = tokio::net::TcpListener::bind(&addr).await.unwrap();
    println!("shop listening on {addr}");
    axum::serve(listener, router)
        .with_graceful_shutdown(async {
            tokio::signal::ctrl_c().await.ok();
        })
        .await
        .unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cfg() -> Config {
        Config {
            products: 1000,
            tick_seconds: 60,
            change_percent: 3,
            started: 0,
        }
    }

    #[test]
    fn the_truth_is_deterministic() {
        assert_eq!(cfg().product(42, 100), cfg().product(42, 100));
    }

    #[test]
    fn a_price_only_moves_on_a_change_step() {
        let c = cfg();
        for id in 1..200 {
            for s in 1..300 {
                let (a, b) = (c.product(id, s - 1), c.product(id, s));
                if a.price_cents != b.price_cents {
                    assert!(
                        c.changes_at(id, s),
                        "product {id} moved at step {s} without a change"
                    );
                }
            }
        }
    }

    #[test]
    fn about_the_configured_share_changes_per_step() {
        let c = cfg();
        let changed = (1..=10_000).filter(|id| c.changes_at(*id, 77)).count();
        assert!((200..400).contains(&changed), "{changed}");
    }

    #[test]
    fn money_has_thousands_separators() {
        assert_eq!(money(123_456_789), "$1,234,567.89");
        assert_eq!(money(509), "$5.09");
    }
}
