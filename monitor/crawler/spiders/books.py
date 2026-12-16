"""books.toscrape.com, a public sandbox made for scraping practice: 1,000 books, 50 listing pages.
Polite: 2 requests/s at most."""

import scrapy

from monitor.parse import cents, in_stock


class BooksSpider(scrapy.Spider):
    name = "books"
    custom_settings = {
        "PLAYWRIGHT_ENABLED": False,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 2,
        "DOWNLOAD_DELAY": 0.5,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1,
    }
    allowed_domains = ["books.toscrape.com"]

    def __init__(self, max_pages: str = "0", *a, **kw):
        super().__init__(*a, **kw)
        self.max_pages = int(max_pages)

    async def start(self):
        yield scrapy.Request("https://books.toscrape.com/catalogue/page-1.html", cb_kwargs={"n": 1})

    def parse(self, response, n: int):
        for href in response.css("article.product_pod h3 a::attr(href)").getall():
            yield response.follow(href, callback=self.parse_book)
        nxt = response.css("li.next a::attr(href)").get()
        if nxt and (self.max_pages == 0 or n < self.max_pages):
            yield response.follow(nxt, cb_kwargs={"n": n + 1})

    def parse_book(self, response):
        yield {
            "url": response.url,
            "site": "books",
            "title": response.css(".product_main h1::text").get(),
            "sku": response.css("table.table-striped tr:first-child td::text").get(),
            "price_cents": cents(response.css(".product_main .price_color::text").get()),
            "in_stock": in_stock(" ".join(response.css(".product_main .availability::text").getall())),
            "source": "scrapy",
            "http_status": response.status,
        }
