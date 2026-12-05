import { describe, expect, it } from "vitest";
import { api, callTool, mcpResult } from "./helpers";

const EXPECTED_TOOLS = [
  "whoami",
  "get_sales_summary",
  "list_orders",
  "create_order",
  "create_draft_order",
  "get_draft_order",
  "clear_draft_order",
  "finalize_draft_order",
  "import_orders",
  "get_import_status",
  "generate_sales_report",
  "start_sales_report",
  "get_report_status",
  "approve_sales_report",
  "list_reports",
  "subscribe_events",
  "unsubscribe_events",
  "list_subscriptions",
  "list_recent_events",
  "get_plan_usage",
  "upgrade_plan",
  "update_company_playbook",
  "list_company_members",
  "get_dashboard",
];

describe("stockroom tool evals", () => {
  it("exposes the complete Stockroom tool surface", async () => {
    const tools = await mcpResult("tools/list", {}, { company: "eval-co" });
    const names = (tools.tools as Array<{ name: string }>).map((tool) => tool.name);
    for (const name of EXPECTED_TOOLS) {
      expect(names).toContain(name);
    }
  });

  it("returns pure structured sales data and enables the chart widget", async () => {
    await callTool(
      "create_order",
      { customer: "Eval Customer", totalCents: 12_300, currency: "usd" },
      { company: "eval-co", user: "alice" },
    );
    const summary = await callTool(
      "get_sales_summary",
      { year: new Date().getUTCFullYear(), months: 12 },
      { company: "eval-co", user: "alice" },
    );
    expect(summary.isError).toBeFalsy();
    const structured = summary.structuredContent as {
      summary: {
        totalCents: number;
        orderCount: number;
        byCustomer: Array<{ customer: string; totalCents: number }>;
        targetCents: number;
        hitTarget: boolean;
      };
    };
    expect(structured.summary.totalCents).toBe(12_300);
    expect(structured.summary.orderCount).toBe(1);
    expect(structured.summary.byCustomer[0]).toMatchObject({
      customer: "Eval Customer",
      totalCents: 12_300,
    });
    expect(structured.summary.hitTarget).toBe(false);
    expect(summary._meta).toMatchObject({
      "ui/resourceUri": "ui://stockroom/chart.html",
      "openai/outputTemplate": "ui://stockroom/chart.html",
    });
  });

  it("returns an intent-driven dashboard with a widget resource", async () => {
    await callTool("whoami", {}, { company: "eval-dashboard", user: "alice" });
    const dashboard = await callTool(
      "get_dashboard",
      {},
      { company: "eval-dashboard", user: "alice" },
    );
    expect(dashboard.isError).toBeFalsy();
    const structured = dashboard.structuredContent as {
      summary: { totalCents: number };
      plan: string;
      used: number;
      limit: number;
    };
    expect(structured.summary.totalCents).toBeGreaterThanOrEqual(0);
    expect(structured.limit).toBeGreaterThan(0);
    expect(dashboard._meta).toMatchObject({
      "ui/resourceUri": "ui://stockroom/dashboard.html",
      "openai/outputTemplate": "ui://stockroom/dashboard.html",
    });
  });

  it("advertises poll, stream and webhook event delivery", async () => {
    const events = await mcpResult("events/list", {}, { company: "eval-events" });
    const descriptors = events.events as Array<{
      name: string;
      delivery: string[];
      payloadSchema: Record<string, unknown>;
    }>;
    expect(descriptors).toHaveLength(2);
    for (const descriptor of descriptors) {
      expect(descriptor.delivery).toEqual(
        expect.arrayContaining(["poll", "stream", "webhook"]),
      );
      expect(descriptor.payloadSchema).toBeTruthy();
    }
  });

  it("keeps shared skill guidance free of tenant records", async () => {
    await callTool(
      "update_company_playbook",
      { productTerms: "Eval Tenant Terms" },
      { company: "eval-skill", user: "owner", role: "owner" },
    );
    const list = await mcpResult(
      "skills/list",
      {},
      { company: "eval-skill", user: "owner", role: "owner" },
    );
    const skills = list.skills as Array<{ uri: string }>;
    const shared = skills.find((skill) => skill.uri.includes("monthly-sales-review"));
    expect(shared).toBeTruthy();
    const read = await mcpResult(
      "resources/read",
      { uri: shared!.uri },
      { company: "eval-skill", user: "owner", role: "owner" },
    );
    const content = (read.contents as Array<{ text: string }>)[0].text;
    expect(content).toContain("do not invent orders");
    expect(content).not.toContain("Eval Tenant Terms");
  });
});
describe("stockroom observability evals", () => {
  it("returns structured tenant metrics for internal REST clients", async () => {
    await callTool("whoami", {}, { company: "eval-metrics", user: "alice" });
    const response = await api("/api/metrics", {}, { company: "eval-metrics", user: "alice" });
    expect(response.status).toBe(200);
    const payload = (await response.json()) as {
      month: string;
      counts: { failedToolCalls: number };
      usage: { limit: number };
    };
    expect(payload.month).toMatch(/^\d{4}-\d{2}$/);
    expect(payload.counts.failedToolCalls).toBe(0);
    expect(payload.usage.limit).toBeGreaterThan(0);
  });
});
