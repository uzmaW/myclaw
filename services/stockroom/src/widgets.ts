import type { McpServer, ResourceMetadata } from "@modelcontextprotocol/server";

export const WIDGETS = {
  kpi: "ui://stockroom/kpi.html",
  table: "ui://stockroom/table.html",
  chart: "ui://stockroom/chart.html",
  form: "ui://stockroom/form.html",
  report: "ui://stockroom/report.html",
  plan: "ui://stockroom/plan.html",
  dashboard: "ui://stockroom/dashboard.html",
} as const;

export type WidgetKey = keyof typeof WIDGETS;

function shell(title: string, body: string, script: string): string {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${title}</title>
<style>
  :root { color-scheme: light dark; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif; }
  body { margin: 0; padding: 16px; background: #0f172a; color: #e2e8f0; }
  .card { background: #111827; border: 1px solid #334155; border-radius: 14px; padding: 18px; }
  h1 { font-size: 16px; margin: 0 0 12px; color: #f8fafc; }
  .metric { font-size: 34px; font-weight: 700; letter-spacing: -0.03em; }
  .muted { color: #94a3b8; font-size: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid #1f2937; }
  th { color: #94a3b8; font-weight: 600; }
  .bar { height: 9px; background: #1e293b; border-radius: 999px; overflow: hidden; margin-top: 8px; }
  .bar > span { display: block; height: 100%; background: linear-gradient(90deg,#22d3ee,#818cf8); width: 0%; }
  .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; background: #1e293b; font-size: 11px; }
  pre { white-space: pre-wrap; word-break: break-word; font-size: 12px; }
</style>
</head>
<body>
<div class="card"><h1>${title}</h1><div id="app" class="muted">Waiting for data…</div></div>
<script>
const app = document.getElementById('app');
function render(data) {
  ${script}
}
window.addEventListener('message', (event) => {
  const message = event.data;
  if (!message || typeof message !== 'object') return;
  const params = message.params || message.result || message;
  const result = params.structuredContent || (params.result && params.result.structuredContent) || params;
  if (result && (result.summary || result.orders || result.report || result.usage || result.draft || result.metrics)) {
    render(result);
  }
});
try { render(${JSON.stringify({})}); } catch (error) { app.textContent = 'Widget error: ' + error.message; }
</script>
</body>
</html>`;
}

const kpiScript = `
const summary = data.summary || data;
const total = summary.totalCents ?? 0;
const count = summary.orderCount ?? 0;
const target = summary.targetCents ?? 0;
const percent = target > 0 ? Math.min(100, Math.round(total / target * 100)) : 0;
app.innerHTML = '<div class="metric">$' + (total / 100).toLocaleString() + '</div>' +
  '<div class="muted">' + count + ' orders · ' + percent + '% of target</div>' +
  '<div class="bar"><span style="width:' + percent + '%"></span></div>';
`;

const tableScript = `
const orders = data.orders || [];
if (!orders.length) { app.textContent = 'No orders yet.'; }
else {
  app.innerHTML = '<table><thead><tr><th>Customer</th><th>Total</th><th>When</th></tr></thead><tbody>' +
    orders.map(o => '<tr><td>' + escapeHtml(o.customer) + '</td><td>$' + (o.total_cents / 100).toLocaleString() + '</td><td class="muted">' + escapeHtml(o.created_at) + '</td></tr>').join('') +
    '</tbody></table>';
}
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const chartScript = `
const summary = data.summary || data;
const months = summary.byMonth || [];
const max = Math.max(1, ...months.map(m => m.totalCents));
app.innerHTML = months.length ? months.map(m => '<div style="margin:8px 0"><div class="muted">' + escapeHtml(m.month) + ' · $' + (m.totalCents/100).toLocaleString() + '</div><div class="bar"><span style="width:' + Math.round(m.totalCents/max*100) + '%"></span></div></div>').join('') : 'No monthly data yet.';
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const formScript = `
const draft = data.draft || data;
app.innerHTML = '<div class="pill">Draft order</div>' +
  '<p><strong>' + escapeHtml(draft.customer || 'Customer') + '</strong></p>' +
  '<p class="muted">' + (draft.lines || []).length + ' line(s) · ' + escapeHtml(draft.currency || 'USD') + '</p>' +
  '<pre>' + escapeHtml(JSON.stringify(draft.lines || [], null, 2)) + '</pre>';
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const reportScript = `
const report = data.report || data;
const summary = report.summary || {};
app.innerHTML = '<div class="pill">' + escapeHtml(report.status || 'working') + '</div>' +
  '<div class="metric" style="margin-top:10px">$' + ((summary.totalCents || 0) / 100).toLocaleString() + '</div>' +
  '<div class="muted">' + escapeHtml(report.step || '') + '</div>' +
  '<pre>' + escapeHtml(JSON.stringify(summary, null, 2)) + '</pre>';
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const planScript = `
const usage = data;
app.innerHTML = '<div class="pill">' + escapeHtml(usage.plan || 'free') + '</div>' +
  '<div class="metric" style="margin-top:10px">' + (usage.used ?? 0) + ' / ' + (usage.limit ?? 100) + '</div>' +
  '<div class="muted">tool calls this month</div>' +
  '<div class="bar"><span style="width:' + Math.round((usage.used || 0) / Math.max(1, usage.limit || 1) * 100) + '%"></span></div>';
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const dashboardScript = `
const summary = data.summary || {};
const orders = data.orders || [];
const events = data.events || [];
const plan = data.plan || 'free';
const used = data.used ?? 0;
const limit = data.limit ?? 100;
const percent = Math.round(used / Math.max(1, limit) * 100);
const target = summary.targetCents ?? 0;
const total = summary.totalCents ?? 0;
const targetPercent = target > 0 ? Math.min(100, Math.round(total / target * 100)) : 0;
const money = cents => '$' + (cents / 100).toLocaleString();
const blocks = [];
blocks.push(
  '<div class="metric">' + money(total) + '</div>',
  '<div class="muted">' + (summary.orderCount ?? 0) + ' orders · ' + targetPercent + '% of target</div>',
  '<div class="bar"><span style="width:' + targetPercent + '%"></span></div>',
  '<div style="margin-top:14px"><span class="pill">' + escapeHtml(plan) + ' plan</span></div>',
  '<div class="muted">' + used + ' / ' + limit + ' tool calls this month</div>',
  '<div class="bar"><span style="width:' + percent + '%"></span></div>'
);
if (orders.length) {
  blocks.push('<h2 style="font-size:13px;margin:16px 0 6px">Recent orders</h2>');
  blocks.push('<table><thead><tr><th>Customer</th><th>Total</th><th>When</th></tr></thead><tbody>' +
    orders.slice(0, 5).map(o => '<tr><td>' + escapeHtml(o.customer) + '</td><td>' + money(o.total_cents ?? 0) + '</td><td class="muted">' + escapeHtml(o.created_at) + '</td></tr>').join('') +
    '</tbody></table>');
}
if (events.length) {
  blocks.push('<h2 style="font-size:13px;margin:16px 0 6px">Latest events</h2>');
  blocks.push('<table><thead><tr><th>Event</th><th>When</th></tr></thead><tbody>' +
    events.slice(0, 5).map(e => '<tr><td>' + escapeHtml(e.type) + '</td><td class="muted">' + escapeHtml(e.createdAt) + '</td></tr>').join('') +
    '</tbody></table>');
}
app.innerHTML = blocks.join('');
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';'); }
`;

const HTML: Record<WidgetKey, string> = {
  kpi: shell("Sales KPI", "", kpiScript),
  table: shell("Recent orders", "", tableScript),
  chart: shell("Sales by month", "", chartScript),
  form: shell("Draft order", "", formScript),
  report: shell("Sales report", "", reportScript),
  plan: shell("Plan usage", "", planScript),
  dashboard: shell("Stockroom dashboard", "", dashboardScript),
};

export function widgetMeta(widget: WidgetKey): Record<string, unknown> {
  return {
    "ui/resourceUri": WIDGETS[widget],
    "openai/outputTemplate": WIDGETS[widget],
  };
}

export function widgetHtml(widget: WidgetKey): string {
  return HTML[widget];
}

export function registerWidgets(mcp: McpServer): void {
  for (const [key, uri] of Object.entries(WIDGETS) as Array<
    [WidgetKey, string]
  >) {
    const config: ResourceMetadata & { cacheHint: { ttlMs: number; cacheScope: "public" } } = {
      title: `Stockroom ${key}`,
      description: `Stockroom ${key} MCP App widget`,
      mimeType: "text/html;profile=mcp-app",
      cacheHint: { ttlMs: 300_000, cacheScope: "public" },
    };
    mcp.registerResource(
      `stockroom-${key}`,
      uri,
      config,
      async () => ({
        contents: [
          {
            uri,
            mimeType: "text/html;profile=mcp-app",
            text: HTML[key],
          },
        ],
      }),
    );
  }
}
