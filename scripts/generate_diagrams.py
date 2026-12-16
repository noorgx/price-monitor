"""Writes docs/diagrams/architecture.drawio (9 pages). Run: python scripts/generate_diagrams.py
Export: draw.io -x -f png -p <page, from 1> -o docs/diagrams/<n>.png docs/diagrams/architecture.drawio
"""

import pathlib
from xml.sax.saxutils import escape

OUT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "diagrams" / "architecture.drawio"

# One color meaning on every page
OURS = "#1971C2"  # built in this repo
EXT = "#E8590C"  # outside systems and people's tools
DATA = "#2B8A3E"  # data stores, queues, caches
INFRA = "#495057"  # hosting, CI, network
RED = "#C92A2A"  # failure path
GREY = "#868E96"
FILL = {OURS: "#E7F5FF", EXT: "#FFF4E6", DATA: "#EBFBEE", INFRA: "#F1F3F5", RED: "#FFF5F5"}

# AWS architecture icon colors (official categories)
AWS_COMPUTE = "#ED7100"
AWS_DB = "#C925D1"
AWS_STORAGE = "#7AA116"
AWS_NET = "#8C4FFF"
AWS_SEC = "#DD344C"
AWS_MGMT = "#E7157B"
AWS_APP = "#E7157B"


class Page:
    def __init__(self, key, name, w=1500, h=900):
        self.key, self.name, self.w, self.h = key, name, w, h
        self.cells, self.n = [], 1

    def id(self):
        self.n += 1
        return f"{self.key}{self.n}"

    def add(self, style, value="", x=0, y=0, w=120, h=60, parent="1", edge=False, src=None, tgt=None, points=None):
        cid = self.id()
        a = f'id="{cid}" value="{escape(value, {chr(34): "&quot;"})}" style="{style}" parent="{parent}"'
        if edge:
            a += ' edge="1"' + (f' source="{src}"' if src else "") + (f' target="{tgt}"' if tgt else "")
            pts = ""
            if points:
                pts = '<Array as="points">' + "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in points) + "</Array>"
            geo = f'<mxGeometry relative="1" as="geometry">{pts}</mxGeometry>'
        else:
            a += ' vertex="1"'
            geo = f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
        self.cells.append(f"<mxCell {a}>{geo}</mxCell>")
        return cid

    def title(self, text, sub=""):
        self.add("text;html=1;fontSize=20;fontStyle=1;align=left;verticalAlign=middle;", text, 40, 16, 1000, 32)
        if sub:
            self.add(
                "text;html=1;fontSize=12;fontColor=#495057;align=left;verticalAlign=middle;", sub, 40, 46, 1300, 22
            )

    def box(self, label, x, y, w, h, color, bold=False, size=12):
        return self.add(
            f"rounded=1;arcSize=8;html=1;whiteSpace=wrap;fillColor={FILL.get(color, '#FFFFFF')};strokeColor={color};"
            f"strokeWidth=1.5;fontSize={size};{'fontStyle=1;' if bold else ''}",
            label,
            x,
            y,
            w,
            h,
        )

    def db(self, label, x, y, w=120, h=74, color=DATA):
        return self.add(
            f"shape=cylinder3;boundedLbl=1;backgroundOutline=1;size=10;html=1;whiteSpace=wrap;fillColor={FILL[color]};"
            f"strokeColor={color};strokeWidth=1.5;fontSize=11;",
            label,
            x,
            y,
            w,
            h,
        )

    def queue(self, label, x, y, w=150, h=48):
        return self.add(
            f"shape=mxgraph.basic.layered_rect;dx=8;html=1;whiteSpace=wrap;fillColor={FILL[DATA]};strokeColor={DATA};"
            "strokeWidth=1.5;fontSize=11;",
            label,
            x,
            y,
            w,
            h,
        )

    def redis(self, label, x, y, size=54):
        # Official Redis logo shape from the draw.io "mscae" / "cisco" set is not stable; use the AWS ElastiCache icon.
        return self.aws("elasticache_for_redis", label, x, y, AWS_DB, size)

    def group(self, label, x, y, w, h, color, dashed=True):
        return self.add(
            f"rounded=1;arcSize=3;html=1;fillColor=none;{'dashed=1;' if dashed else ''}strokeColor={color};strokeWidth=2;"
            f"verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontStyle=1;fontColor={color};fontSize=12;",
            label,
            x,
            y,
            w,
            h,
        )

    def aws_group(self, kind, label, x, y, w, h, stroke, dashed=False):
        icons = {
            "cloud": "group_aws_cloud_alt",
            "region": "group_region",
            "vpc": "group_vpc2",
            "public": "group_security_group",
            "private": "group_security_group",
            "az": None,
        }
        icon = icons.get(kind)
        style = (
            f"points=[];outlineConnect=0;html=1;whiteSpace=wrap;fontSize=12;fontStyle=1;container=1;collapsible=0;"
            f"recursiveResize=0;shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.{icon};strokeColor={stroke};fillColor=none;"
            f"verticalAlign=top;align=left;spacingLeft=30;fontColor={stroke};{'dashed=1;' if dashed else 'dashed=0;'}"
            if icon
            else f"rounded=0;html=1;fillColor=none;dashed=1;strokeColor={stroke};verticalAlign=top;align=center;fontColor={stroke};fontSize=12;fontStyle=1;"
        )
        return self.add(style, label, x, y, w, h)

    def aws(self, res, label, x, y, color, size=54):
        return self.add(
            f"sketch=0;outlineConnect=0;fontColor=#232F3E;gradientColor=none;fillColor={color};strokeColor=#ffffff;dashed=0;"
            f"verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=11;fontStyle=0;aspect=fixed;"
            f"shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{res};labelBackgroundColor=#FFFFFF;",
            label,
            x,
            y,
            size,
            size,
        )

    def person(self, label, x, y):
        return self.add(
            "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;fontSize=12;"
            "strokeColor=#343A40;fillColor=#FFFFFF;",
            label,
            x,
            y,
            30,
            56,
        )

    def arrow(self, s, t, label="", color=GREY, dashed=False, points=None, both=False):
        return self.add(
            f"edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;strokeColor={color};strokeWidth=1.5;"
            f"fontSize=10;labelBackgroundColor=#FFFFFF;{'dashed=1;' if dashed else ''}{'startArrow=block;startFill=1;' if both else ''}",
            label,
            edge=True,
            src=s,
            tgt=t,
            points=points,
        )

    def line(self, s, t, label=""):
        return self.add(
            f"endArrow=none;html=1;strokeColor={GREY};fontSize=10;labelBackgroundColor=#FFFFFF;",
            label,
            edge=True,
            src=s,
            tgt=t,
        )

    def text(self, label, x, y, w=300, h=24, size=11, bold=False, color="#212529", align="left"):
        return self.add(
            f"text;html=1;whiteSpace=wrap;align={align};verticalAlign=middle;fontSize={size};fontColor={color};"
            f"{'fontStyle=1;' if bold else ''}",
            label,
            x,
            y,
            w,
            h,
        )

    def legend(self, x, y):
        self.text("Legend", x, y, 120, 20, 12, True)
        for i, (c, t) in enumerate(
            [
                (OURS, "Built in this repo"),
                (EXT, "Outside system / user tool"),
                (DATA, "Data store / queue / cache"),
                (INFRA, "Hosting / CI / network"),
                (RED, "Failure path"),
            ]
        ):
            self.add(
                f"rounded=1;html=1;fillColor={FILL[c]};strokeColor={c};strokeWidth=1.5;", "", x, y + 26 + i * 22, 16, 14
            )
            self.text(t, x + 24, y + 21 + i * 22, 190, 22, 11)

    def table(self, title, fields, x, y, color=DATA, w=240):
        h = 26 + 16 * len(fields)
        cid = self.add(
            f"swimlane;fontStyle=1;startSize=26;fillColor={FILL.get(color, '#fff')};strokeColor={color};html=1;fontSize=12;",
            title,
            x,
            y,
            w,
            h,
        )
        self.add(
            "text;html=1;align=left;verticalAlign=top;spacingLeft=6;fontSize=10;whiteSpace=wrap;",
            "<br>".join(fields),
            0,
            26,
            w,
            h - 26,
            parent=cid,
        )
        return cid

    def az(self, path, label, x, y, size=50):
        return self.add(
            f"image;aspect=fixed;html=1;points=[];align=center;fontSize=11;image=img/lib/azure2/{path}.svg;"
            "verticalLabelPosition=bottom;verticalAlign=top;labelBackgroundColor=#FFFFFF;",
            label,
            x,
            y,
            size,
            size,
        )

    def phone(self, label, x, y, color=OURS):
        return self.add(
            f"shape=mxgraph.android.phone2;strokeWidth=2;html=1;fillColor={FILL[color]};strokeColor={color};"
            "verticalLabelPosition=bottom;verticalAlign=top;fontSize=11;whiteSpace=wrap;",
            label,
            x,
            y,
            50,
            90,
        )

    def state(self, label, x, y, color=OURS, w=150, h=50):
        return self.add(
            f"rounded=1;arcSize=30;html=1;whiteSpace=wrap;fillColor={FILL[color]};strokeColor={color};fontSize=11;",
            label,
            x,
            y,
            w,
            h,
        )

    def dot(self, x, y):
        return self.add("ellipse;html=1;fillColor=#212529;strokeColor=none;", "", x, y, 20, 20)

    def xml(self):
        edges = [c for c in self.cells if 'edge="1"' in c]
        others = [c for c in self.cells if 'edge="1"' not in c]
        body = '<mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(edges + others)
        return (
            f'<diagram id="{self.key}" name="{escape(self.name)}"><mxGraphModel dx="{self.w}" dy="{self.h}" grid="1" gridSize="10" '
            f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{self.w}" '
            f'pageHeight="{self.h}" math="0" shadow="0"><root>{body}</root></mxGraphModel></diagram>'
        )


pages = []


def msg(p, xs, a, b, label, y, color="#212529"):
    p.add(
        f"endArrow=block;endFill=1;html=1;strokeColor={color};fontSize=10;labelBackgroundColor=#FFFFFF;verticalAlign=bottom;fontColor={color};",
        label,
        edge=True,
    )
    p.cells[-1] = p.cells[-1].replace(
        '<mxGeometry relative="1" as="geometry"></mxGeometry>',
        f'<mxGeometry relative="1" as="geometry"><mxPoint x="{xs[a]}" y="{y}" as="sourcePoint"/><mxPoint x="{xs[b]}" y="{y}" as="targetPoint"/></mxGeometry>'
        if a != b
        # A call to itself: a short loop to the right of the lifeline.
        else f'<mxGeometry relative="1" as="geometry"><mxPoint x="{xs[a]}" y="{y - 8}" as="sourcePoint"/><mxPoint x="{xs[a]}" y="{y + 8}" as="targetPoint"/>'
        f'<Array as="points"><mxPoint x="{xs[a] + 40}" y="{y - 8}"/><mxPoint x="{xs[a] + 40}" y="{y + 8}"/></Array></mxGeometry>',
    )


def lifelines(p, cols, top=90, gap=270, x0=60, height=780):
    xs = []
    for i, (n, c) in enumerate(cols):
        x = x0 + i * gap
        xs.append(x + 90)
        p.box(f"<b>{n}</b>", x, top, 180, 40, c)
        p.add(
            f"line;strokeWidth=1;direction=south;html=1;dashed=1;strokeColor={GREY};", "", x + 89, top + 40, 2, height
        )
    return xs


# ---------- 1. Context ----------
p = Page("ctx", "1 System context", 1450, 700)
p.title(
    "System context (C4 level 1)",
    "Watches product prices and stock on many sites; alerts on every change; watches its own health",
)
analyst = p.person("Pricing analyst", 60, 170)
oncall = p.person("On-call engineer", 60, 430)
app = p.box(
    "<b>Price monitor</b><br>discover, revisit, detect changes,<br>alert, check crawl health", 420, 290, 320, 110, OURS
)
shop = p.box(
    "<b>Test shop (self-hosted)</b><br>50,000 products, prices move on a clock,<br>ground truth endpoint",
    880,
    110,
    320,
    70,
    EXT,
)
books = p.box("<b>books.toscrape.com</b><br>public scraping sandbox, 2 req/s", 880, 220, 320, 60, EXT)
hook = p.box(
    "<b>Customer webhook</b><br>price.changed, stock.changed,<br>crawl.unhealthy (signed)", 880, 330, 320, 70, EXT
)
graf = p.box("<b>Grafana</b><br>crawler health dashboard", 880, 450, 320, 60, INFRA)
p.arrow(analyst, app, "changes feed, price history")
p.arrow(oncall, graf, "pages/s, latency, queues")
p.arrow(app, shop, "HTTP (Rust) + Chromium")
p.arrow(app, books, "Scrapy")
p.arrow(app, hook, "HMAC-SHA256")
p.arrow(app, graf, "metrics")
p.legend(1240, 520)
pages.append(p)

# ---------- 2. Containers ----------
p = Page("cnt", "2 Containers", 1500, 820)
p.title("Containers (C4 level 2)", "Postgres decides what changed; Redis carries work; any crawler can scale out")
sch = p.box(
    "<b>Scheduler</b> (Python)<br>claim_due: SKIP LOCKED,<br>10 min lease, backpressure", 60, 140, 220, 80, OURS
)
rq = p.queue("Redis<br>fetch:urls · fetch:retry (zset)<br>fetch:dead · browser:start_urls", 360, 150, 260, 64)
fet = p.box("<b>Rust fetcher</b> x N<br>tokio, reqwest, scraper<br>per-site pacer, retries", 700, 90, 240, 80, OURS)
brw = p.box("<b>Browser spider</b><br>Scrapy + Playwright<br>(scrapy-redis)", 700, 210, 240, 70, OURS)
dis = p.box("<b>Discovery spiders</b><br>Scrapy: shop catalog, books", 700, 320, 240, 60, OURS)
pg = p.db("PostgreSQL 17<br>record_observations()<br>changes, outbox", 1040, 190, 190, 100)
alr = p.box("<b>Alert worker</b><br>outbox, SKIP LOCKED,<br>retry x6, then dead", 1040, 380, 220, 80, OURS)
s3 = p.db("S3 (MinIO)<br>pages that failed<br>to parse, 30 days", 1040, 60, 190, 90)
api = p.box("<b>API</b> (FastAPI)<br>+ React dashboard", 700, 480, 240, 60, OURS)
prom = p.box(
    "<b>Prometheus + Grafana</b><br>scrapes fetcher, scheduler,<br>alert worker every 5 s", 360, 470, 260, 70, INFRA
)
sh = p.box("<b>Targets</b><br>test shop, books.toscrape.com", 360, 330, 260, 60, EXT)
p.arrow(sch, rq, "jobs")
p.arrow(sch, pg, "claim_due", points=[(170, 110), (1135, 110)])
p.arrow(rq, fet, "BLPOP")
p.arrow(rq, brw, "JS pages")
p.arrow(fet, rq, "needs a browser", dashed=True)
p.arrow(fet, pg, "batches of 500")
p.arrow(brw, pg, "")
p.arrow(dis, pg, "")
p.arrow(fet, s3, "parse failures")
p.arrow(fet, sh, "", dashed=True)
p.arrow(pg, alr, "")
p.arrow(api, pg, "")
p.legend(60, 600)
pages.append(p)

# ---------- 3. Deployment ----------
p = Page("dep", "3 Deployment (AWS)", 1500, 820)
p.title("Deployment (AWS, Terraform)", "Private subnets, NAT for egress; fetchers scale on queue depth")
cloud = p.aws_group("cloud", "AWS account", 40, 90, 1120, 680, "#232F3E")
vpc = p.aws_group("vpc", "VPC 10.40.0.0/16", 70, 130, 1060, 610, "#8C4FFF")
items = [
    ("ecs", "ECS Fargate: fetcher<br>2 to 10 tasks (queue depth)", AWS_COMPUTE),
    ("ecs", "ECS: scheduler, alerts,<br>API, browser spider", AWS_COMPUTE),
    ("eventbridge", "EventBridge Scheduler<br>discovery every 30 min", AWS_APP),
    ("rds", "RDS PostgreSQL 17<br>Multi-AZ", AWS_DB),
    ("elasticache_for_redis", "ElastiCache Redis<br>(AOF)", AWS_DB),
    ("s3", "S3 raw pages<br>30-day expiry", AWS_STORAGE),
    ("nat_gateway", "NAT gateway<br>(fixed egress IP)", AWS_NET),
    ("application_load_balancer", "ALB: API + dashboard", AWS_NET),
    ("managed_service_for_prometheus", "Managed Prometheus", AWS_MGMT),
    ("managed_service_for_grafana", "Managed Grafana", AWS_MGMT),
    ("cloudwatch_2", "CloudWatch logs, alarms<br>(dead jobs, failed checks)", AWS_MGMT),
    ("secrets_manager", "Secrets Manager<br>(DB, webhook secret)", AWS_SEC),
]
for i, (r, lbl, c) in enumerate(items):
    p.aws(r, lbl, 130 + (i % 4) * 250, 200 + (i // 4) * 170, c)
gh = p.box("<b>GitHub Actions</b><br>OIDC, push images to ECR,<br>terraform apply", 1200, 200, 260, 80, INFRA)
loc = p.box("<b>Local</b><br>docker compose: 13 services,<br>same images", 1200, 420, 260, 80, INFRA)
p.arrow(gh, cloud, "deploy")
pages.append(p)

# ---------- 4. Data flow ----------
p = Page("df", "4 Data flow", 1500, 700)
p.title("Data flow", "One observation from a due product to an alert")
nodes = [
    ("products.next_due_at", DATA),
    ("job {url, site}<br>Redis list", DATA),
    ("HTML", EXT),
    ("parsed fields<br>CSS, then JSON-LD", OURS),
    ("batch of 500<br>jsonb", OURS),
    ("observations +<br>products updated", DATA),
    ("changes<br>(unique per visit)", DATA),
    ("alert_outbox", DATA),
    ("signed webhook", EXT),
]
ids = []
for i, (lbl, c) in enumerate(nodes):
    ids.append(p.box(lbl, 40 + (i % 5) * 285, 140 if i < 5 else 380, 200, 70, c))
for a, b, lbl in [
    (0, 1, "claim_due"),
    (1, 2, "GET, paced"),
    (2, 3, "scraper"),
    (3, 4, "channel"),
    (4, 5, "record_observations"),
    (5, 6, "price/stock differ"),
    (6, 7, "same transaction"),
    (7, 8, "alert worker"),
]:
    p.arrow(ids[a], ids[b], lbl)
fail = p.box("no price: archived to S3,<br>counted, never a change", 40, 560, 260, 60, RED)
js = p.box("JavaScript page:<br>to the browser spider", 340, 560, 240, 60, EXT)
p.arrow(ids[3], fail, "", color=RED, dashed=True)
p.arrow(ids[3], js, "", dashed=True)
pages.append(p)

# ---------- 5. Sequence ----------
p = Page("seq", "5 Sequence: a price change, with failures", 1600, 900)
p.title("Sequence: one revisit (failure paths in red)", "")
cols = [
    ("Scheduler", OURS),
    ("Redis", DATA),
    ("Rust fetcher", OURS),
    ("Site", EXT),
    ("Postgres", DATA),
    ("Alert worker", OURS),
]
xs = lifelines(p, cols, gap=250, height=780)
y = 160
for a, b, t, c in [
    (0, 4, "claim_due(5000): SKIP LOCKED, lease 10 min", "#212529"),
    (0, 1, "RPUSH fetch:urls (stops at 20,000 queued)", "#212529"),
    (2, 1, "BLPOP", "#212529"),
    (2, 3, "GET /p/123 (per-site pacer)", "#212529"),
    (3, 2, "503: ZADD fetch:retry at now + 2 s, 8 s, 32 s", RED),
    (2, 1, "3rd failure: LPUSH fetch:dead (Grafana alert)", RED),
    (3, 2, "200 HTML", "#212529"),
    (2, 2, "price missing: archive to S3, count", RED),
    (2, 4, "record_observations(batch): row lock, compare", "#212529"),
    (4, 2, "change: price 129.99 to 119.99; interval halved", "#212529"),
    (5, 4, "claim outbox rows SKIP LOCKED", "#212529"),
    (5, 5, "POST signed webhook", "#212529"),
    (5, 4, "5xx: attempts + 1, retry in 10 s doubling; 6th: dead", RED),
    (4, 5, "crawl run failed checks: crawl.unhealthy webhook", RED),
]:
    msg(p, xs, a, b, t, y, c)
    y += 46
pages.append(p)

# ---------- 6. Use cases ----------
p = Page("uc", "6 Use cases", 1300, 700)
p.title("Use cases", "")
p.group("Price monitor", 330, 90, 620, 560, OURS, dashed=False)
u1 = p.person("Pricing analyst", 120, 200)
u2 = p.person("Customer system", 120, 430)
u3 = p.person("On-call", 1080, 300)
ucs = [
    "See the changes feed",
    "Look up a product's price history",
    "Receive price and stock webhooks",
    "Add a site (spider + rate cap)",
    "See crawl health and failed checks",
    "Replay dead jobs",
    "Scale fetchers",
]
uid = [
    p.add(
        "ellipse;html=1;whiteSpace=wrap;fillColor=#E7F5FF;strokeColor=#1971C2;fontSize=11;",
        t,
        470,
        120 + i * 72,
        300,
        50,
    )
    for i, t in enumerate(ucs)
]
for a, i in [(u1, 0), (u1, 1), (u2, 2), (u3, 3), (u3, 4), (u3, 5), (u3, 6)]:
    p.line(a, uid[i])
pages.append(p)

# ---------- 7. Modules ----------
p = Page("mod", "7 Modules", 1500, 760)
p.title("Modules", "Rust workspace (shop, fetcher) and one Python package (monitor)")
rs = p.group("Rust", 40, 100, 560, 300, OURS)
p.box("<b>shop</b><br>axum; catalog from a hash of (id, step);<br>faults; /admin/truth", 70, 150, 240, 80, OURS)
p.box("<b>fetcher::main</b><br>queue loop, pacer, retries,<br>batch writer, metrics, health", 330, 150, 240, 80, OURS)
p.box("<b>fetcher::parse</b><br>CSS, JSON-LD fallback,<br>needs-browser detection", 330, 270, 240, 80, OURS)
py = p.group("Python: monitor/", 640, 100, 820, 420, OURS)
mods = [
    ("crawler.spiders", "discover, books, browser, revisit"),
    ("crawler.pipelines", "batches to record_observations"),
    ("crawler.monitors", "Spidermon checks, SaveRun"),
    ("scheduler", "claim_due, backpressure"),
    ("alerts", "outbox delivery, signing"),
    ("api", "FastAPI read API"),
    ("db / config / parse", "shared helpers"),
]
for i, (n_, d) in enumerate(mods):
    p.box(f"<b>{n_}</b><br>{d}", 670 + (i % 3) * 260, 150 + (i // 3) * 110, 240, 80, OURS)
p.db("db/schema.sql<br>tables + 2 functions", 330, 450, 220, 90)
pages.append(p)

# ---------- 8. ERD ----------
p = Page("erd", "8 ERD", 1400, 700)
p.title("ERD (PostgreSQL)", "Money in cents; every time with a time zone")
t1 = p.table("sites", ["id PK", "name UNIQUE", "base_url", "max_rps"], 60, 120)
t2 = p.table(
    "products",
    [
        "id PK",
        "site_id FK",
        "url UNIQUE",
        "sku, title",
        "price_cents, in_stock",
        "interval_seconds (60 to 21600)",
        "next_due_at (indexed)",
        "fetch_count, change_count",
    ],
    380,
    120,
    w=270,
)
t3 = p.table(
    "observations",
    [
        "product_id FK",
        "observed_at",
        "price_cents, in_stock",
        "source rust|scrapy|browser",
        "http_status, ms",
        "index (product_id, observed_at)",
    ],
    760,
    90,
    w=270,
)
t4 = p.table(
    "changes",
    [
        "id PK",
        "product_id FK",
        "kind price|stock",
        "old_value, new_value",
        "observed_at",
        "UNIQUE (product, kind, observed_at)",
    ],
    760,
    330,
    w=270,
)
t5 = p.table(
    "alert_outbox",
    ["change_id PK FK", "status pending|sent|dead", "attempts, next_attempt_at", "last_error, sent_at"],
    1100,
    330,
    w=250,
)
t6 = p.table(
    "crawl_runs", ["id PK", "crawler", "pages, items, errors", "monitors_ok, failures", "alerted_at"], 380, 430, w=270
)
for a, b, lbl in [(t2, t1, "n:1"), (t3, t2, "n:1"), (t4, t2, "n:1"), (t5, t4, "1:1")]:
    p.arrow(a, b, lbl)
pages.append(p)

# ---------- 9. State machines ----------
p = Page("sm", "9 State machines", 1400, 640)
p.title("State machines", "A fetch job (top) and an alert (bottom)")
d0 = p.dot(50, 165)
q = p.state("queued", 120, 150, DATA)
f = p.state("fetching", 340, 150, OURS)
ok = p.state("recorded", 580, 90, DATA)
rt = p.state("waiting to retry<br>(zset, 2/8/32 s)", 580, 210, EXT)
dd = p.state("dead", 840, 210, RED)
p.arrow(d0, q, "claimed")
p.arrow(q, f, "BLPOP")
p.arrow(f, ok, "2xx")
p.arrow(f, rt, "5xx, 429, timeout")
p.arrow(rt, q, "due", dashed=True, points=[(655, 290), (195, 290)])
p.arrow(rt, dd, "3rd failure")
e0 = p.dot(50, 455)
pe = p.state("pending", 120, 440, EXT)
se = p.state("sent", 400, 380, DATA)
de = p.state("dead (alarm)", 400, 510, RED)
p.arrow(e0, pe, "change recorded")
p.arrow(pe, se, "2xx")
p.arrow(pe, pe, "failure: retry in 10 s x 2^n", dashed=True, points=[(195, 410), (260, 410)])
p.arrow(pe, de, "6th failure")
pages.append(p)

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(
    '<mxfile host="generate_diagrams.py">' + "".join(pg.xml() for pg in pages) + "</mxfile>\n", encoding="utf-8"
)
print(f"{OUT}: {len(pages)} pages")
