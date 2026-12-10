import { env } from "cloudflare:workers";
import { createMessageBatch } from "cloudflare:test";
import { afterEach, describe, expect, it, vi } from "vitest";
import { handleQueue } from "../src/queue";
import type { AppEnv, BusinessEvent, EventMessage } from "../src/types";
import { callTool, mcpFrames, mcpResult } from "./helpers";

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

describe("events over MCP", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("lists event descriptors and polls new orders", async () => {
    const listed = await mcpResult("events/list", {}, { company: "event-co" });
    expect((listed.events as unknown[]).length).toBe(2);

    const initial = await mcpResult(
      "events/poll",
      { name: "order.created", cursor: null },
      { company: "event-co" },
    );
    expect(initial.events).toEqual([]);
    const cursor = initial.cursor as string;

    await callTool(
      "create_order",
      { customer: "Event Customer", totalCents: 4200 },
      { company: "event-co", user: "alice" },
    );
    await delay(5);

    const polled = await mcpResult(
      "events/poll",
      { name: "order.created", cursor },
      { company: "event-co" },
    );
    const events = polled.events as Array<{ name: string; data: Record<string, unknown> }>;
    expect(events).toHaveLength(1);
    expect(events[0].name).toBe("order.created");
    expect(events[0].data.totalCents).toBe(4200);

    const otherCompany = await mcpResult(
      "events/poll",
      { name: "order.created", cursor },
      { company: "event-other" },
    );
    expect(otherCompany.events).toEqual([]);
  });

  it("delivers subscribed webhooks with a signature", async () => {
    const secret = `whsec_${"a".repeat(32)}`;
    const subscribed = await mcpResult(
      "events/subscribe",
      {
        name: "order.created",
        delivery: { mode: "webhook", url: "https://hooks.example.test/stockroom", secret },
      },
      { company: "event-hook", user: "alice" },
    );
    expect(subscribed.id).toBeTruthy();

    const fetchMock = vi.fn(async () => new Response("ok", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const event: BusinessEvent = {
      id: "evt_webhook_test",
      companyId: "event-hook",
      type: "order.created",
      payload: { orderId: "order-1", customer: "Hook Co", totalCents: 1000, currency: "USD" },
      createdAt: new Date().toISOString(),
    };
    const batch = createMessageBatch<EventMessage>("stockroom-events", [
      {
        id: "event-message-1",
        timestamp: new Date(),
        attempts: 1,
        body: { companyId: "event-hook", event },
      },
    ]);
    await handleQueue(
      batch as unknown as MessageBatch<unknown>,
      env as unknown as AppEnv,
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0] as unknown as [RequestInfo, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers["webhook-signature"]).toMatch(/^v1,/);
    expect(JSON.parse(String(init.body))).toMatchObject({ eventId: "evt_webhook_test" });
  });
});

describe("events over MCP push stream", () => {
  it("sends order notifications while streaming", async () => {
    const framesPromise = mcpFrames(
      "events/stream",
      {
        name: "order.created",
        cursor: null,
        durationMs: 1_200,
        nextPollMs: 250,
      },
      { company: "event-stream", user: "alice" },
    );

    await new Promise((resolve) => setTimeout(resolve, 250));
    await callTool(
      "create_order",
      { customer: "Stream Customer", totalCents: 7700 },
      { company: "event-stream", user: "alice" },
    );

    const frames = await framesPromise;
    const response = frames.find((frame) => "result" in frame);
    const notifications = frames.filter((frame) => frame.method === "notifications/event");
    expect(response).toBeTruthy();
    expect(notifications.length).toBeGreaterThan(0);
    const payload = notifications[0].params as {
      name: string;
      occurrence: { data: Record<string, unknown> };
    };
    expect(payload.name).toBe("order.created");
    expect(payload.occurrence.data.totalCents).toBe(7700);

    const result = response!.result as {
      events: Array<{ name: string; data: Record<string, unknown> }>;
    };
    const notificationEvents = result.events.filter(
      (event) => event.name === "order.created",
    );
    expect(notificationEvents).toHaveLength(1);
    expect(notificationEvents[0].data.totalCents).toBe(7700);
  });
});
