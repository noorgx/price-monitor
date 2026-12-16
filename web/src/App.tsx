import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, PackageCheck, PackageX, RefreshCw, Search, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

type Summary = {
  sites: { name: string; products: number; seen: number; fresh_1h: number }[];
  changes_1h: number;
  price_1h: number;
  stock_1h: number;
  pages_5m: number;
  alerts_sent: number;
  alerts_pending: number;
  alerts_dead: number;
  due_now: number;
  queues: Record<string, number>;
  pages_per_minute: { minute: string; pages: number; no_price: number }[];
};
type Change = { id: number; kind: "price" | "stock"; old_value: string; new_value: string; observed_at: string; product_id: number; title: string; url: string; site: string; alert: string | null };
type Run = { id: number; crawler: string; started_at: string; pages: number; items: number; errors: number; monitors_ok: boolean | null; failures: string[] };
type Point = { observed_at: string; price_cents: number | null; in_stock: boolean | null; source: string };
type Product = { id: number; title: string; url: string; sku: string | null; site: string; price_cents: number | null; in_stock: boolean | null; interval_seconds: number; fetch_count: number; change_count: number; history: Point[] };

const get = async <T,>(path: string): Promise<T> => (await fetch(path)).json();
const money = (c: number | string | null) => (c == null ? "-" : `$${(Number(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const time = (t: string) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const n = (v: number) => v.toLocaleString("en-US");

function Kpi({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <Card className="gap-1 py-4">
      <CardContent className="px-4">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="text-2xl font-semibold tabular-nums">{value}</div>
        {sub && <div className="text-xs text-muted-foreground">{sub}</div>}
      </CardContent>
    </Card>
  );
}

/** Pages per minute: one series, thin bars on a quiet axis, hover for the value. */
function Throughput({ data }: { data: Summary["pages_per_minute"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = 140, pad = 44;
  const max = Math.max(1, ...data.map((d) => d.pages));
  const bw = data.length ? (W - pad) / data.length : 0;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H + 18}`} className="w-full" role="img" aria-label="Pages crawled per minute">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={pad} x2={W} y1={H - f * (H - 10)} y2={H - f * (H - 10)} stroke="currentColor" className="text-border" />
            <text x={pad - 4} y={H - f * (H - 10) + 3} textAnchor="end" className="fill-muted-foreground text-[9px]">
              {n(Math.round(max * f))}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          const h = (d.pages / max) * (H - 10);
          return (
            <g key={d.minute} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={pad + i * bw} y={0} width={bw} height={H} fill="transparent" />
              <rect x={pad + i * bw + 1} y={H - h} width={Math.max(1, bw - 2)} height={h} rx={2} className={hover === i ? "fill-blue-700" : "fill-blue-500"} />
            </g>
          );
        })}
        {data.length > 0 && (
          <>
            <text x={pad} y={H + 14} className="fill-muted-foreground text-[9px]">{time(data[0].minute)}</text>
            <text x={W} y={H + 14} textAnchor="end" className="fill-muted-foreground text-[9px]">{time(data[data.length - 1].minute)}</text>
          </>
        )}
      </svg>
      {hover != null && data[hover] && (
        <div className="pointer-events-none absolute top-0 right-0 rounded-md border bg-background px-2 py-1 text-xs shadow-sm">
          {time(data[hover].minute)}: <b className="tabular-nums">{n(data[hover].pages)}</b> pages, {n(data[hover].no_price)} without a price
        </div>
      )}
    </div>
  );
}

/** Price over time as a step line (a price holds until it changes); out-of-stock spans shaded. */
function PriceChart({ points }: { points: Point[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const pts = points.filter((p) => p.price_cents != null);
  if (pts.length < 2) return <p className="py-8 text-center text-sm text-muted-foreground">Not enough observations yet.</p>;
  const W = 640, H = 200, L = 64, B = 22;
  const t0 = +new Date(pts[0].observed_at), t1 = +new Date(pts[pts.length - 1].observed_at);
  const prices = pts.map((p) => p.price_cents!);
  const lo = Math.min(...prices) * 0.97, hi = Math.max(...prices) * 1.03;
  const x = (t: string) => L + ((+new Date(t) - t0) / Math.max(1, t1 - t0)) * (W - L - 8);
  const y = (c: number) => 8 + (1 - (c - lo) / Math.max(1, hi - lo)) * (H - B - 8);
  let d = `M${x(pts[0].observed_at)},${y(prices[0])}`;
  for (let i = 1; i < pts.length; i++) d += ` H${x(pts[i].observed_at)} V${y(prices[i])}`;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Price history">
        {pts.map((p, i) =>
          p.in_stock === false && i < pts.length - 1 ? (
            <rect key={`s${i}`} x={x(p.observed_at)} y={8} width={x(pts[i + 1].observed_at) - x(p.observed_at)} height={H - B - 8} className="fill-amber-100" />
          ) : null,
        )}
        {[lo, (lo + hi) / 2, hi].map((v) => (
          <g key={v}>
            <line x1={L} x2={W - 8} y1={y(v)} y2={y(v)} className="stroke-border" />
            <text x={L - 6} y={y(v) + 3} textAnchor="end" className="fill-muted-foreground text-[10px]">{money(Math.round(v))}</text>
          </g>
        ))}
        <path d={d} fill="none" strokeWidth={2} className="stroke-blue-600" />
        {pts.map((p, i) => (
          <circle key={i} cx={x(p.observed_at)} cy={y(p.price_cents!)} r={hover === i ? 5 : 3} className="fill-blue-600 stroke-background" strokeWidth={2} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
        ))}
        <text x={L} y={H - 6} className="fill-muted-foreground text-[10px]">{time(pts[0].observed_at)}</text>
        <text x={W - 8} y={H - 6} textAnchor="end" className="fill-muted-foreground text-[10px]">{time(pts[pts.length - 1].observed_at)}</text>
      </svg>
      {hover != null && (
        <div className="pointer-events-none absolute top-1 right-2 rounded-md border bg-background px-2 py-1 text-xs shadow-sm">
          {time(pts[hover].observed_at)} · <b>{money(pts[hover].price_cents)}</b> · {pts[hover].in_stock === false ? "out of stock" : "in stock"} · via {pts[hover].source}
        </div>
      )}
      <div className="mt-1 flex items-center gap-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1"><span className="inline-block h-0.5 w-4 bg-blue-600" /> Price</span>
        <span className="flex items-center gap-1"><span className="inline-block h-3 w-4 bg-amber-100" /> Out of stock</span>
      </div>
    </div>
  );
}

function ChangeRow({ c, onOpen }: { c: Change; onOpen: (id: number) => void }) {
  const up = c.kind === "price" && Number(c.new_value) > Number(c.old_value);
  return (
    <TableRow className="cursor-pointer" onClick={() => onOpen(c.product_id)}>
      <TableCell className="text-muted-foreground tabular-nums">{time(c.observed_at)}</TableCell>
      <TableCell className="max-w-64 truncate font-medium">{c.title}</TableCell>
      <TableCell><Badge variant="outline">{c.site}</Badge></TableCell>
      <TableCell>
        {c.kind === "price" ? (
          <span className="flex items-center gap-1 tabular-nums">
            {money(c.old_value)} → <b>{money(c.new_value)}</b>
            {up ? <ArrowUpRight className="size-4 text-red-700" aria-label="up" /> : <ArrowDownRight className="size-4 text-green-700" aria-label="down" />}
          </span>
        ) : c.new_value === "true" ? (
          <span className="flex items-center gap-1 text-green-700"><PackageCheck className="size-4" /> Back in stock</span>
        ) : (
          <span className="flex items-center gap-1 text-amber-700"><PackageX className="size-4" /> Out of stock</span>
        )}
      </TableCell>
      <TableCell className="text-xs text-muted-foreground">{c.alert ?? "-"}</TableCell>
    </TableRow>
  );
}

export default function App() {
  const [tab, setTab] = useState("overview");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [changes, setChanges] = useState<Change[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [kind, setKind] = useState<"all" | "price" | "stock">("all");
  const [product, setProduct] = useState<Product | null>(null);
  const [search, setSearch] = useState("");
  const [results, setResults] = useState<Product[]>([]);

  const load = useCallback(async () => {
    const [s, c, r] = await Promise.all([
      get<Summary>("/api/summary"),
      get<Change[]>(`/api/changes?limit=100${kind === "all" ? "" : `&kind=${kind}`}`),
      get<Run[]>("/api/runs?limit=20"),
    ]);
    setSummary(s);
    setChanges(c);
    setRuns(r);
  }, [kind]);

  useEffect(() => {
    load();
    const t = setInterval(load, 10_000);
    return () => clearInterval(t);
  }, [load]);

  const open = async (id: number) => {
    setProduct(await get<Product>(`/api/products/${id}`));
    setTab("product");
  };

  const northgate = summary?.sites.find((s) => s.name === "northgate");
  const totalProducts = useMemo(() => summary?.sites.reduce((a, s) => a + s.products, 0) ?? 0, [summary]);

  return (
    <div className="min-h-screen bg-muted/40">
      <header className="border-b bg-background">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-6 py-3">
          <Activity className="size-5" />
          <span className="font-semibold">Price monitor</span>
          <Tabs value={tab} onValueChange={(v) => setTab(String(v))} className="ml-6">
            <TabsList>
              <TabsTrigger value="overview">Overview</TabsTrigger>
              <TabsTrigger value="product">Products</TabsTrigger>
              <TabsTrigger value="health">Crawler health</TabsTrigger>
            </TabsList>
          </Tabs>
          <Button size="sm" variant="outline" className="ml-auto" onClick={load}>
            <RefreshCw className="size-4" /> Refresh
          </Button>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-6">
        {tab === "overview" && summary && (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
              <Kpi label="Products tracked" value={n(totalProducts)} sub={summary.sites.map((s) => `${s.name} ${n(s.products)}`).join(" · ")} />
              <Kpi label="Seen in the last hour" value={northgate ? `${Math.round((northgate.fresh_1h / Math.max(1, northgate.products)) * 100)}%` : "-"} sub="northgate" />
              <Kpi label="Pages, last 5 min" value={n(summary.pages_5m)} />
              <Kpi label="Changes, last hour" value={n(summary.changes_1h)} sub={`${n(summary.price_1h)} price · ${n(summary.stock_1h)} stock`} />
              <Kpi label="Alerts sent" value={n(summary.alerts_sent)} sub={`${n(summary.alerts_pending)} pending · ${n(summary.alerts_dead)} dead`} />
              <Kpi label="Fetch queue" value={n(summary.queues.fetch)} sub={`retry ${n(summary.queues.retry)} · dead ${n(summary.queues.dead)} · browser ${n(summary.queues.browser)}`} />
            </div>
            <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Pages crawled per minute</CardTitle>
                  <CardDescription>Last 30 minutes, all crawlers</CardDescription>
                </CardHeader>
                <CardContent>
                  <Throughput data={summary.pages_per_minute} />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Latest crawl checks</CardTitle>
                  <CardDescription>Spidermon on Scrapy runs, the same rules on the Rust fetcher</CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  {runs.slice(0, 6).map((r) => (
                    <div key={r.id} className="flex items-center gap-2">
                      {r.monitors_ok ? <CheckCircle2 className="size-4 text-green-700" /> : <XCircle className="size-4 text-red-700" />}
                      <span className="font-medium">{r.crawler}</span>
                      <span className="text-muted-foreground tabular-nums">{n(r.pages)} pages</span>
                      <span className="ml-auto text-xs text-muted-foreground">{time(r.started_at)}</span>
                    </div>
                  ))}
                  {runs.length === 0 && <p className="text-muted-foreground">No runs yet.</p>}
                </CardContent>
              </Card>
            </div>
            <Card className="pb-0">
              <CardHeader className="flex flex-row items-center justify-between">
                <div>
                  <CardTitle className="text-base">Changes</CardTitle>
                  <CardDescription>Each one sent as a signed webhook</CardDescription>
                </div>
                <Tabs value={kind} onValueChange={(v) => setKind(v as typeof kind)}>
                  <TabsList>
                    <TabsTrigger value="all">All</TabsTrigger>
                    <TabsTrigger value="price">Price</TabsTrigger>
                    <TabsTrigger value="stock">Stock</TabsTrigger>
                  </TabsList>
                </Tabs>
              </CardHeader>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Seen</TableHead>
                    <TableHead>Product</TableHead>
                    <TableHead>Site</TableHead>
                    <TableHead>Change</TableHead>
                    <TableHead>Alert</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {changes.slice(0, 15).map((c) => (
                    <ChangeRow key={c.id} c={c} onOpen={open} />
                  ))}
                </TableBody>
              </Table>
            </Card>
          </>
        )}

        {tab === "product" && (
          <div className="grid gap-6 lg:grid-cols-[360px_1fr]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Find a product</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <form
                  className="flex gap-2"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setResults(await get<Product[]>(`/api/products?limit=25${search ? `&search=${encodeURIComponent(search)}` : ""}`));
                  }}
                >
                  <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Title, e.g. Ultra" />
                  <Button type="submit" size="icon" variant="outline" aria-label="Search">
                    <Search className="size-4" />
                  </Button>
                </form>
                <div className="divide-y text-sm">
                  {results.map((p) => (
                    <button key={p.id} className="flex w-full items-center gap-2 py-2 text-left hover:bg-muted" onClick={() => open(p.id)}>
                      <span className="truncate">{p.title}</span>
                      <span className="ml-auto text-xs text-muted-foreground tabular-nums">{p.change_count} changes</span>
                    </button>
                  ))}
                  {results.length === 0 && <p className="py-2 text-muted-foreground">Search, or pick a product from the changes feed. Empty search lists the most changed.</p>}
                </div>
              </CardContent>
            </Card>
            {product ? (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2 text-base">
                    {product.title} <Badge variant="outline">{product.site}</Badge>
                  </CardTitle>
                  <CardDescription className="break-all">{product.url}</CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <Kpi label="Price" value={money(product.price_cents)} />
                    <Kpi label="Stock" value={product.in_stock === false ? "Out" : "In stock"} />
                    <Kpi label="Visits" value={n(product.fetch_count)} />
                    <Kpi label="Revisit every" value={`${Math.round(product.interval_seconds / 60)} min`} sub="halves after a change" />
                  </div>
                  <PriceChart points={product.history} />
                </CardContent>
              </Card>
            ) : (
              <Card>
                <CardContent className="py-10 text-center text-sm text-muted-foreground">No product selected.</CardContent>
              </Card>
            )}
          </div>
        )}

        {tab === "health" && (
          <Card className="pb-0">
            <CardHeader>
              <CardTitle className="text-base">Crawl runs</CardTitle>
              <CardDescription>Failed checks raise a crawl.unhealthy webhook. Metrics and latency: Grafana on :3302.</CardDescription>
            </CardHeader>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Started</TableHead>
                  <TableHead>Crawler</TableHead>
                  <TableHead className="text-right">Pages</TableHead>
                  <TableHead className="text-right">Items</TableHead>
                  <TableHead className="text-right">5xx</TableHead>
                  <TableHead>Checks</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="tabular-nums">{time(r.started_at)}</TableCell>
                    <TableCell className="font-medium">{r.crawler}</TableCell>
                    <TableCell className="text-right tabular-nums">{n(r.pages)}</TableCell>
                    <TableCell className="text-right tabular-nums">{n(r.items)}</TableCell>
                    <TableCell className="text-right tabular-nums">{n(r.errors)}</TableCell>
                    <TableCell>
                      {r.monitors_ok ? (
                        <Badge variant="outline" className="gap-1 text-green-700"><CheckCircle2 className="size-3" /> pass</Badge>
                      ) : (
                        <span className="flex items-start gap-1 text-sm text-red-700">
                          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {(r.failures ?? []).join("; ")}
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        )}
      </main>
    </div>
  );
}
