import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import { upsertMember } from "../src/db";
import type { AppEnv } from "../src/types";
import { callTool } from "./helpers";

const lines = [
  { product: "Desk", quantity: 2, unitCents: 25000 },
  { product: "Chair", quantity: 4, unitCents: 12000 },
];

describe("draft orders", () => {
  it("persists, finalizes and clears a per-user draft", async () => {
    const created = await callTool(
      "create_draft_order",
      { customer: "Draft Co", lines },
      { company: "draft-co", user: "alice" },
    );
    expect(created.isError).toBeFalsy();

    const loaded = await callTool(
      "get_draft_order",
      {},
      { company: "draft-co", user: "alice" },
    );
    expect(JSON.stringify(loaded.structuredContent)).toContain("Draft Co");

    const finalized = await callTool(
      "finalize_draft_order",
      {},
      { company: "draft-co", user: "alice" },
    );
    expect(finalized.isError).toBeFalsy();
    expect(JSON.stringify(finalized.structuredContent)).toContain("98000");

    const cleared = await callTool(
      "get_draft_order",
      {},
      { company: "draft-co", user: "alice" },
    );
    expect((cleared.structuredContent as { draft?: unknown } | undefined)?.draft).toBeNull();
  });

  it("keeps drafts isolated between companies and users", async () => {
    await callTool(
      "create_draft_order",
      { customer: "Alice Only", lines },
      { company: "draft-a", user: "alice" },
    );
    await upsertMember(env as unknown as AppEnv, "draft-a", "bob", "member");
    const otherUser = await callTool(
      "get_draft_order",
      {},
      { company: "draft-a", user: "bob" },
    );
    expect((otherUser.structuredContent as { draft?: unknown } | undefined)?.draft).toBeNull();

    const otherCompany = await callTool(
      "get_draft_order",
      {},
      { company: "draft-b", user: "alice" },
    );
    expect((otherCompany.structuredContent as { draft?: unknown } | undefined)?.draft).toBeNull();
  });

  it("refuses to finalize without a draft", async () => {
    const result = await callTool(
      "finalize_draft_order",
      {},
      { company: "draft-empty", user: "alice" },
    );
    expect(result.isError).toBe(true);
    expect(JSON.stringify(result.content)).toContain("no draft order");
  });
});
