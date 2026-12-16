"""Writes items to Postgres in batches through record_observations (change detection is there)."""

import psycopg

from monitor import db


class RecordPipeline:
    BATCH = 200

    def open_spider(self, spider):
        self.conn: psycopg.Connection = db.connect()
        self.buf: list[dict] = []
        self.stats = spider.crawler.stats

    def _flush(self):
        changes = db.record(self.conn, self.buf)
        self.buf = []
        for ch in changes:
            self.stats.inc_value(f"monitor/changes/{ch['kind']}")

    def process_item(self, item, spider):
        if item.get("price_cents") is None:
            self.stats.inc_value("monitor/items/no_price")
        self.buf.append(dict(item))
        if len(self.buf) >= self.BATCH:
            self._flush()
        return item

    def close_spider(self, spider):
        self._flush()
        self.conn.close()
