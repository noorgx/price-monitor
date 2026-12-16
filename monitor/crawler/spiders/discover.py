"""Discovery crawl of the test shop: categories, then every listing page. Each listing row is an
observation (url, title, price), which registers new products for the scheduler."""

import scrapy

from monitor.config import SHOP_URL
from monitor.parse import cents


class DiscoverSpider(scrapy.Spider):
    name = "discover"
    custom_settings = {"PLAYWRIGHT_ENABLED": False}

    def __init__(self, max_pages: str = "0", *a, **kw):
        super().__init__(*a, **kw)
        self.max_pages = int(max_pages)  # per category; 0 = all

    async def start(self):
        yield scrapy.Request(SHOP_URL + "/", callback=self.parse_home)

    def parse_home(self, response):
        for href in response.css("a.cat::attr(href)").getall():
            yield response.follow(href, callback=self.parse_listing, cb_kwargs={"n": 1})

    def parse_listing(self, response, n: int):
        for li in response.css("li.product"):
            yield {
                "url": response.urljoin(li.css("a::attr(href)").get()),
                "site": "northgate",
                "title": li.css("a::text").get(),
                "price_cents": cents(li.css(".price::text").get()),
                "source": "scrapy",
                "http_status": response.status,
            }
        nxt = response.css("a.next::attr(href)").get()
        if nxt and (self.max_pages == 0 or n < self.max_pages):
            yield response.follow(nxt, callback=self.parse_listing, cb_kwargs={"n": n + 1})
