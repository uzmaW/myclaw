import { env } from "cloudflare:workers";
import { SELF } from "cloudflare:test";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BASE, api, callTool } from "./helpers";

function hex(bytes: ArrayBuffer): string {
  return [...new Uint8Array(bytes)]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

async function stripeSignature(
  body: string,
  secret: string,
  timestamp: number = Math.floor(Date.now() / 1000),
): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = hex(
    await crypto.subtle.sign(
      "HMAC",
      key,
      new TextEncoder().encode(`${timestamp}.${body}`),
    ),
  );
  return `t=${timestamp},v1=${signature}`;
}

describe("plans and billing", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("starts on the free plan and enforces the monthly limit", async () => {
    await callTool("whoami", {}, { company: "limit-co", user: "alice" });
    await env.DB.prepare("UPDATE plans SET monthly_limit = 1 WHERE id = 'free'").run();

    const blocked = await callTool("whoami", {}, { company: "limit-co", user: "alice" });
    expect(blocked.isError).toBe(true);
    expect(JSON.stringify(blocked.content)).toContain("plan allows 1 units");

    const plan = await api("/api/plan", {}, { company: "limit-co" });
    const payload = (await plan.json()) as { plan: string; limit: number; used: number };
    expect(payload.plan).toBe("free");
    expect(payload.used).toBe(1);
  });

  it("creates a checkout, applies a signed Stripe webhook, and deduplicates it", async () => {
    await callTool("whoami", {}, { company: "billing-co", user: "owner" });

    const stripeFetch = vi.fn(async () =>
      Response.json({
        id: "cs_test_stockroom",
        url: "https://checkout.stripe.test/cs_test_stockroom",
        status: "open",
      }),
    );
    vi.stubGlobal("fetch", stripeFetch);
    let checkout: Response;
    try {
      checkout = await api(
        "/api/checkout",
        { method: "POST", body: JSON.stringify({ plan: "pro" }) },
        { company: "billing-co", user: "owner" },
      );
    } finally {
      vi.unstubAllGlobals();
    }
    expect(checkout.status).toBe(200);
    const checkoutPayload = (await checkout.json()) as { url: string };
    expect(checkoutPayload.url).toContain("cs_test_stockroom");

    const body = JSON.stringify({
      id: "evt_stockroom_1",
      type: "checkout.session.completed",
      data: { object: { id: "cs_test_stockroom" } },
    });
    const signature = await stripeSignature(body, "whsec_test");
    const webhook = await SELF.fetch(`${BASE}/api/stripe/webhook`, {
      method: "POST",
      headers: { "content-type": "application/json", "stripe-signature": signature },
      body,
    });
    expect(webhook.status).toBe(200);

    const plan = await api("/api/plan", {}, { company: "billing-co", user: "owner" });
    const planPayload = (await plan.json()) as { plan: string; limit: number };
    expect(planPayload.plan).toBe("pro");
    expect(planPayload.limit).toBe(2500);

    const duplicate = await SELF.fetch(`${BASE}/api/stripe/webhook`, {
      method: "POST",
      headers: { "content-type": "application/json", "stripe-signature": signature },
      body,
    });
    expect(((await duplicate.json()) as { duplicate?: boolean }).duplicate).toBe(true);

    const invalid = await SELF.fetch(`${BASE}/api/stripe/webhook`, {
      method: "POST",
      headers: { "content-type": "application/json", "stripe-signature": "t=1,v1=bad" },
      body,
    });
    expect(invalid.status).toBe(400);

    const missingSignature = await SELF.fetch(`${BASE}/api/stripe/webhook`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
    });
    expect(missingSignature.status).toBe(400);

    const stale = await stripeSignature(body, "whsec_test", Math.floor(Date.now() / 1000) - 1_000);
    const staleResponse = await SELF.fetch(`${BASE}/api/stripe/webhook`, {
      method: "POST",
      headers: { "content-type": "application/json", "stripe-signature": stale },
      body,
    });
    expect(staleResponse.status).toBe(400);
  });
});

describe("MCP plan upgrade", () => {
  it("creates a Stripe checkout session through upgrade_plan", async () => {
    await env.DB.prepare("UPDATE plans SET monthly_limit = 100 WHERE id = 'free'").run();
    await callTool("whoami", {}, { company: "mcp-upgrade-co", user: "owner", role: "owner" });
    const stripeFetch = vi.fn(async () =>
      Response.json({
        id: "cs_mcp_upgrade_test",
        url: "https://checkout.stripe.test/cs_mcp_upgrade_test",
      }),
    );
    vi.stubGlobal("fetch", stripeFetch);
    const upgrade = await callTool(
      "upgrade_plan",
      { plan: "pro" },
      { company: "mcp-upgrade-co", user: "owner", role: "owner" },
    );
    vi.unstubAllGlobals();

    expect(upgrade.isError).toBeFalsy();
    const structured = upgrade.structuredContent as {
      plan: string;
      checkoutId: string;
      url: string;
    };
    expect(structured.plan).toBe("pro");
    expect(structured.checkoutId).toBe("cs_mcp_upgrade_test");
    expect(structured.url).toContain("cs_mcp_upgrade_test");
    const row = await env.DB.prepare(
      "SELECT stripe_session_id, plan_id, status FROM checkout_sessions WHERE stripe_session_id = ?",
    )
      .bind("cs_mcp_upgrade_test")
      .first<{ stripe_session_id: string; plan_id: string; status: string }>();
    expect(row?.plan_id).toBe("pro");
    expect(row?.status).toBe("open");
  });
});
