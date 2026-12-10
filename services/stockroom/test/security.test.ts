import { env } from "cloudflare:workers";
import { SELF } from "cloudflare:test";
import { afterEach, describe, expect, it, vi } from "vitest";
import { upsertMember } from "../src/db";
import type { AppEnv } from "../src/types";
import {
  BASE,
  api,
  authHeaders,
  callTool,
  mcp,
  mcpResult,
} from "./helpers";

describe("authentication", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("rejects missing and invalid bearer tokens with resource metadata", async () => {
    const missing = await SELF.fetch(`${BASE}/mcp`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list", params: {} }),
    });
    expect(missing.status).toBe(401);
    expect(missing.headers.get("www-authenticate")).toContain("resource_metadata");

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ error: "unauthorized" }, { status: 401 })),
    );
    const invalid = await mcp(
      "tools/list",
      {},
      { token: "wrong-token", company: "secure-co" },
    );
    expect("error" in invalid || invalid.result).toBeTruthy();
    const response = await SELF.fetch(`${BASE}/mcp`, {
      method: "POST",
      headers: {
        ...authHeaders({ token: "wrong-token", company: "secure-co" }),
        "content-type": "application/json",
      },
      body: JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} }),
    });
    expect(response.status).toBe(401);
    vi.unstubAllGlobals();
  });

  it("guards internal REST routes with the internal key", async () => {
    const anonymous = await SELF.fetch(`${BASE}/api/plan`);
    expect(anonymous.status).toBe(401);
    await callTool("whoami", {}, { company: "secure-co", user: "alice" });
    const authorized = await api("/api/plan", {}, { company: "secure-co", user: "alice" });
    expect(authorized.status).toBe(200);
  });
});

describe("remote identity audience", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("accepts a token issued for the Stockroom resource", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          user_id: "remote-user",
          tenant: "remote-co",
          role: "owner",
          scopes: ["mcp:tools"],
          audience: "http://localhost/mcp",
          expires_at: 4_000_000_000,
        }),
      ),
    );
    const response = await SELF.fetch(`${BASE}/mcp`, {
      method: "POST",
      headers: {
        authorization: "Bearer remote-token",
        "content-type": "application/json",
        accept: "application/json, text/event-stream",
      },
      body: JSON.stringify({ jsonrpc: "2.0", id: 99, method: "tools/list", params: {} }),
    });
    expect(response.status).toBe(200);
  });

  it("rejects a token issued for another resource", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          user_id: "remote-user",
          tenant: "remote-co",
          role: "owner",
          scopes: ["mcp:tools"],
          audience: "https://claw.example/mcp",
          expires_at: 4_000_000_000,
        }),
      ),
    );
    const response = await SELF.fetch(`${BASE}/mcp`, {
      method: "POST",
      headers: {
        authorization: "Bearer remote-token",
        "content-type": "application/json",
        accept: "application/json, text/event-stream",
      },
      body: JSON.stringify({ jsonrpc: "2.0", id: 100, method: "tools/list", params: {} }),
    });
    expect(response.status).toBe(401);
    expect(response.headers.get("www-authenticate")).toContain("resource_metadata");
  });
});

describe("tenant isolation", () => {
  it("does not list another company's orders", async () => {
    await callTool(
      "create_order",
      { customer: "Tenant A Customer", totalCents: 1200 },
      { company: "tenant-a", user: "alice" },
    );
    const other = await callTool(
      "list_orders",
      {},
      { company: "tenant-b", user: "bob" },
    );
    expect(JSON.stringify(other)).not.toContain("Tenant A Customer");
    const own = await callTool(
      "list_orders",
      {},
      { company: "tenant-a", user: "alice" },
    );
    expect(JSON.stringify(own)).toContain("Tenant A Customer");
  });

  it("does not expose another company's task", async () => {
    const started = await callTool(
      "start_sales_report",
      { year: 2026, months: 1 },
      { company: "task-a", user: "alice" },
    );
    const report = (started.structuredContent as { report?: unknown } | undefined)?.report as {
      runId: string;
    };
    expect(report.runId).toBeTruthy();

    const cross = await mcp(
      "tasks/get",
      { taskId: report.runId },
      { company: "task-b", user: "bob" },
    );
    expect("error" in cross).toBe(true);
    const own = await mcpResult(
      "tasks/get",
      { taskId: report.runId },
      { company: "task-a", user: "alice" },
    );
    expect(own.resultType).toBeDefined();
  });

  it("records audit entries for tool calls", async () => {
    await callTool("whoami", {}, { company: "audit-co", user: "alice" });
    const row = await env.DB.prepare(
      "SELECT tool, ok FROM audit_log WHERE company_id = ? ORDER BY created_at DESC LIMIT 1",
    )
      .bind("audit-co")
      .first<{ tool: string; ok: number }>();
    expect(row?.tool).toBe("whoami");
    expect(row?.ok).toBe(1);
  });
});

describe("rate limiting", () => {
  it("allows 30 calls per minute and then refuses", async () => {
    const stub = env.USER_STATE.get(
      env.USER_STATE.idFromName("rate-co:alice"),
    );
    for (let index = 0; index < 30; index += 1) {
      const result = await stub.checkRateLimit({
        tool: "whoami",
        limit: 30,
        windowMs: 60_000,
      });
      expect(result.allowed).toBe(true);
    }
    const blocked = await stub.checkRateLimit({
      tool: "whoami",
      limit: 30,
      windowMs: 60_000,
    });
    expect(blocked.allowed).toBe(false);
    expect(blocked.retryAfterMs).toBeGreaterThan(0);
  });
});

describe("privileged REST protection", () => {
  it("does not let the internal key header grant owner role", async () => {
    await callTool("whoami", {}, { company: "role-co", user: "owner" });
    await upsertMember(env as unknown as AppEnv, "role-co", "mallory", "member");
    const response = await api(
      "/api/checkout",
      { method: "POST", body: JSON.stringify({ plan: "pro" }) },
      { company: "role-co", user: "mallory", role: "owner" },
    );
    expect(response.status).toBe(403);
  });
});

describe("webhook subscription validation", () => {
  it("rejects insecure URLs and invalid signing secrets", async () => {
    const insecure = await mcp(
      "events/subscribe",
      {
        name: "order.created",
        delivery: {
          mode: "webhook",
          url: "http://example.test/hook",
          secret: `whsec_${"a".repeat(32)}`,
        },
      },
      { company: "webhook-co", user: "alice" },
    );
    expect("error" in insecure).toBe(true);

    const badSecret = await mcp(
      "events/subscribe",
      {
        name: "order.created",
        delivery: {
          mode: "webhook",
          url: "https://example.test/hook",
          secret: "not-a-webhook-secret",
        },
      },
      { company: "webhook-co", user: "alice" },
    );
    expect("error" in badSecret).toBe(true);
  });
});
