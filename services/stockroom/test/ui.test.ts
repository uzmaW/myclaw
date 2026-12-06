import { describe, expect, it } from "vitest";
import { SELF } from "cloudflare:test";
import { BASE } from "./helpers";

describe("hosted MCP Apps", () => {
  it("serves the hosted dashboard host page", async () => {
    const response = await SELF.fetch(`${BASE}/ui/dashboard`);
    expect(response.status).toBe(200);
    const body = await response.text();
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(body).toContain("Stockroom MCP App Host");
    expect(body).toContain("Sign in / sign up");
    expect(body).toContain("tools/call");
  });

  it("serves the dashboard MCP App widget for embedding", async () => {
    const response = await SELF.fetch(`${BASE}/ui/widget/dashboard`);
    expect(response.status).toBe(200);
    const body = await response.text();
    expect(response.headers.get("content-security-policy")).toContain("frame-ancestors 'self'");
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(body).toContain("Recent orders");
    expect(body).toContain("addEventListener");
  });

  it("serves /ui as the hosted dashboard alias", async () => {
    const response = await SELF.fetch(`${BASE}/ui`);
    expect(response.status).toBe(200);
    expect(await response.text()).toContain("Stockroom MCP App Host");
  });

  it("exposes hosted Stripe upgrade actions", async () => {
    const response = await SELF.fetch(`${BASE}/ui/dashboard`);
    const body = await response.text();
    expect(body).toContain("Upgrade to Pro");
    expect(body).toContain("Upgrade to Team");
    expect(body).toContain("upgrade_plan");
    expect(body).toContain("Creating Stripe checkout session");
  });

  it("serves Stripe checkout result pages", async () => {
    for (const path of ["/success", "/cancel"]) {
      const response = await SELF.fetch(`${BASE}${path}`);
      expect(response.status).toBe(200);
      const body = await response.text();
      expect(response.headers.get("cache-control")).toContain("no-store");
      expect(body).toContain("Return to Stockroom dashboard");
    }
  });
});