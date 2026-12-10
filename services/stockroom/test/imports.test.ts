import { env } from "cloudflare:workers";
import { createMessageBatch } from "cloudflare:test";
import { describe, expect, it } from "vitest";
import { handleQueue } from "../src/queue";
import { parseCsvOrders } from "../src/lib/csv";
import type { AppEnv, ImportMessage } from "../src/types";
import { api, callTool } from "./helpers";

async function processImport(importId: string, csv: string): Promise<void> {
  const rows = parseCsvOrders(csv);
  const body: ImportMessage = {
    importId,
    companyId: "import-co",
    userId: "alice",
    role: "owner",
    rows,
    totalRows: rows.length,
    createdAt: new Date().toISOString(),
  };
  const batch = createMessageBatch<ImportMessage>("stockroom-order-imports", [
    {
      id: "import-message-1",
      timestamp: new Date(),
      attempts: 1,
      body,
    },
  ]);
  await handleQueue(
    batch as unknown as MessageBatch<unknown>,
    env as unknown as AppEnv,
  );
}

describe("order imports", () => {
  it("marks bad rows failed and does not block good rows", async () => {
    await callTool("whoami", {}, { company: "import-co", user: "alice" });
    const csv = [
      "customer,total_cents,currency,note,created_at",
      "Good Co,1200,usd,first,2026-01-02T03:04:05Z",
      "Bad Co,nope,USD,bad total,not-a-date",
    ].join("\n");
    const created = await api(
      "/api/imports",
      { method: "POST", body: JSON.stringify({ csv }) },
      { company: "import-co", user: "alice" },
    );
    expect(created.status).toBe(202);
    const { importId } = (await created.json()) as { importId: string };

    await processImport(importId, csv);

    const status = await api(`/api/imports/${importId}`, {}, { company: "import-co" });
    const payload = (await status.json()) as {
      import: {
        status: string;
        total_rows: number;
        done_rows: number;
        failed_rows: number;
        failures: Array<{ reason: string }>;
      };
    };
    expect(payload.import.status).toBe("complete");
    expect(payload.import.done_rows).toBe(1);
    expect(payload.import.failed_rows).toBe(1);
    expect(payload.import.failures[0].reason).toContain("created_at");

    const orders = await api("/api/orders", {}, { company: "import-co" });
    expect(JSON.stringify(await orders.json())).toContain("Good Co");
  });

  it("is idempotent when the same batch is delivered twice", async () => {
    await callTool("whoami", {}, { company: "import-co", user: "alice" });
    const csv = [
      "customer,total_cents,currency,note,created_at",
      "Retry Co,500,USD,retry,2026-02-03T00:00:00Z",
    ].join("\n");
    const created = await api(
      "/api/imports",
      { method: "POST", body: JSON.stringify({ csv }) },
      { company: "import-co", user: "alice" },
    );
    const { importId } = (await created.json()) as { importId: string };

    await processImport(importId, csv);
    await processImport(importId, csv);

    const orders = await api("/api/orders?limit=50", {}, { company: "import-co" });
    const payload = (await orders.json()) as { orders: Array<{ customer: string }> };
    expect(payload.orders.filter((order) => order.customer === "Retry Co")).toHaveLength(1);

    const status = await api(`/api/imports/${importId}`, {}, { company: "import-co" });
    const imported = (await status.json()) as {
      import: { done_rows: number; failed_rows: number; status: string };
    };
    expect(imported.import.done_rows).toBe(1);
    expect(imported.import.failed_rows).toBe(0);
    expect(imported.import.status).toBe("complete");
  });

  it("does not expose an import to another company", async () => {
    await callTool("whoami", {}, { company: "import-co", user: "alice" });
    await callTool("whoami", {}, { company: "other-co", user: "bob" });
    const csv = [
      "customer,total_cents,currency,note,created_at",
      "Private Co,900,USD,secret,2026-03-04T00:00:00Z",
    ].join("\n");
    const created = await api(
      "/api/imports",
      { method: "POST", body: JSON.stringify({ csv }) },
      { company: "import-co", user: "alice" },
    );
    const { importId } = (await created.json()) as { importId: string };

    const cross = await api(
      `/api/imports/${importId}`,
      {},
      { company: "other-co", user: "bob" },
    );
    expect(cross.status).toBe(404);
  });
});
