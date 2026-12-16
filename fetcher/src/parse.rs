//! Product page parsing: CSS first, JSON-LD (schema.org Offer) as the fallback.

use scraper::{Html, Selector};
use serde::Serialize;
use std::sync::LazyLock;

#[derive(Debug, Default, Serialize, PartialEq)]
pub struct Parsed {
    pub title: Option<String>,
    pub sku: Option<String>,
    pub price_cents: Option<i64>,
    pub in_stock: Option<bool>,
    /// True when the page loaded but the data is rendered by JavaScript (needs a browser).
    pub needs_browser: bool,
}

static TITLE: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse("h1.title, .product_main h1").unwrap());
static PRICE: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse(".offer .price, .product_main .price_color").unwrap());
static STOCK: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse(".offer .stock, .product_main .availability").unwrap());
static SKU: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse(".sku, table.table-striped tr:first-child td").unwrap());
static LD: LazyLock<Selector> =
    LazyLock::new(|| Selector::parse("script[type=\"application/ld+json\"]").unwrap());
static SCRIPT: LazyLock<Selector> = LazyLock::new(|| Selector::parse("script").unwrap());

/// "$1,234.50", "£51.77", "1234.5" to cents.
pub fn cents(text: &str) -> Option<i64> {
    let s: String = text
        .chars()
        .filter(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    let (whole, frac) = s.split_once('.').unwrap_or((&s, ""));
    if whole.is_empty() {
        return None;
    }
    let frac = format!("{:0<2}", &frac[..frac.len().min(2)]);
    Some(whole.parse::<i64>().ok()? * 100 + frac.parse::<i64>().ok()?)
}

fn text(doc: &Html, sel: &Selector) -> Option<String> {
    doc.select(sel)
        .next()
        .map(|e| {
            e.text()
                .collect::<String>()
                .split_whitespace()
                .collect::<Vec<_>>()
                .join(" ")
        })
        .filter(|t| !t.is_empty())
}

pub fn product(html: &str) -> Parsed {
    let doc = Html::parse_document(html);
    let mut p = Parsed {
        title: text(&doc, &TITLE).filter(|t| t != "Loading"),
        sku: text(&doc, &SKU),
        price_cents: text(&doc, &PRICE).and_then(|t| cents(&t)),
        in_stock: text(&doc, &STOCK).map(|t| {
            let t = t.to_lowercase();
            t.contains("in stock") && !t.contains("out of stock")
        }),
        needs_browser: false,
    };
    if p.price_cents.is_none() {
        for ld in doc.select(&LD) {
            let Ok(v) = serde_json::from_str::<serde_json::Value>(&ld.text().collect::<String>())
            else {
                continue;
            };
            let offer = &v["offers"];
            if let Some(price) = offer["price"]
                .as_str()
                .map(str::to_string)
                .or_else(|| offer["price"].as_f64().map(|f| f.to_string()))
            {
                p.price_cents = cents(&price);
                p.in_stock = offer["availability"]
                    .as_str()
                    .map(|a| a.ends_with("InStock"))
                    .or(p.in_stock);
                p.title = p.title.or_else(|| v["name"].as_str().map(str::to_string));
                p.sku = p.sku.or_else(|| v["sku"].as_str().map(str::to_string));
            }
        }
    }
    if p.price_cents.is_none()
        && doc
            .select(&SCRIPT)
            .any(|s| s.text().any(|t| t.contains("fetch(")))
    {
        p.needs_browser = true;
    }
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prices_to_cents() {
        assert_eq!(cents("$1,234.50"), Some(123_450));
        assert_eq!(cents("£51.77"), Some(5177));
        assert_eq!(cents("12.5"), Some(1250));
        assert_eq!(cents("7"), Some(700));
        assert_eq!(cents("call us"), None);
    }

    #[test]
    fn css_page() {
        let p = product(
            r#"<h1 class="title">Pro X1 7</h1><div class="offer"><span class="price">$1,204.09</span><div class="stock">Out of stock</div></div><dd class="sku">SKU-000007</dd>"#,
        );
        assert_eq!(
            p,
            Parsed {
                title: Some("Pro X1 7".into()),
                sku: Some("SKU-000007".into()),
                price_cents: Some(120_409),
                in_stock: Some(false),
                needs_browser: false
            }
        );
    }

    #[test]
    fn json_ld_when_the_price_element_moved() {
        let p = product(
            r#"<h1 class="title">Air Go 9</h1><div class="offer"><span class="cost-v2">$9.99</span></div>
            <script type="application/ld+json">{"name":"Air Go 9","sku":"SKU-9","offers":{"price":"9.99","availability":"https://schema.org/InStock"}}</script>"#,
        );
        assert_eq!(p.price_cents, Some(999));
        assert_eq!(p.in_stock, Some(true));
    }

    #[test]
    fn javascript_page_is_flagged_for_a_browser() {
        let p = product(
            r#"<h1 class="title">Loading</h1><div id="offer"></div><script>fetch('/api/p/25').then(r=>r.json())</script>"#,
        );
        assert!(p.needs_browser);
        assert_eq!(p.price_cents, None);
    }

    #[test]
    fn books_to_scrape_layout() {
        let p = product(
            r#"<div class="product_main"><h1>A Light in the Attic</h1><p class="price_color">£51.77</p>
            <p class="instock availability"> In stock (22 available) </p></div>
            <table class="table table-striped"><tr><th>UPC</th><td>a897fe39b1053632</td></tr></table>"#,
        );
        assert_eq!(p.price_cents, Some(5177));
        assert_eq!(p.in_stock, Some(true));
        assert_eq!(p.sku.as_deref(), Some("a897fe39b1053632"));
    }
}
