export interface FieldRule {
  name: string;
  selector: string;
  attr?: string;
  regex?: string;
  type: string;
  multiply?: number;
  map?: Record<string, string>;
  true_values?: string[];
  date_format?: string;
  required?: boolean;
}

export interface Template {
  item_selector: string;
  fields: FieldRule[];
  next_page_selector?: string;
  render: "http" | "browser";
}

export interface SiteRow {
  id: string;
  kind: string;
  render: string;
  start_url: string;
  active_version: number | null;
  versions: number;
  template_usd: string;
  pages: number;
  drift_events: number;
}

export interface TemplateRow {
  version: number;
  status: "active" | "retired" | "rejected";
  source: "generate" | "repair" | "manual";
  model: string;
  attempts: number;
  input_tokens: number;
  output_tokens: number;
  usd: string;
  template: Template;
  validation: { ok: boolean; problems: string[]; fill: Record<string, number> };
  created_at: string;
}

export interface RunRow {
  id: number;
  template_version: number;
  runner: "rust" | "python";
  pages: number;
  items: number;
  empty_pages: number;
  errors: number;
  fill: Record<string, number>;
  seconds: string;
  drift: boolean;
  created_at: string;
}

export interface DriftRow {
  id: number;
  template_version: number;
  problems: string[];
  status: "open" | "repairing" | "repaired" | "failed";
  repaired_version: number | null;
  created_at: string;
}

export interface SiteDetail extends Omit<SiteRow, "drift_events"> {
  templates: TemplateRow[];
  runs: RunRow[];
  drift_events: DriftRow[];
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "content-type": "application/json" }, ...init });
  if (!r.ok) {
    const p = await r.json().catch(() => ({ title: r.statusText }));
    throw new Error(p.title ?? r.statusText);
  }
  return r.json();
}

export const api = {
  sites: () => req<SiteRow[]>("/api/sites"),
  site: (id: string) => req<SiteDetail>(`/api/sites/${id}`),
  run: (id: string, runner: "rust" | "python") => req<RunRow & { drift: string[] }>(`/api/sites/${id}/runs`, { method: "POST", body: JSON.stringify({ runner }) }),
  evalResults: () => req<EvalResults>("/api/eval"),
};

export interface Score {
  items: number;
  record_exact: number;
  field_accuracy: number;
  weak_fields: Record<string, number>;
}

export interface EvalResults {
  model: string;
  generate: Record<string, Score & { ok: boolean; attempts: number; input: number; output: number; seconds: number }>;
  drift: Record<string, Score & { detected: boolean; repaired: boolean; attempts: number; input: number; output: number; old_template_on_new: Score }>;
  baseline: Record<string, Score & { input: number; output: number; seconds: number }>;
  cost: {
    assumptions: Record<string, number | number[]>;
    by_model: Record<string, { template_usd_per_1000_pages: number; llm_every_page_usd_per_1000_pages: number }>;
  };
}
