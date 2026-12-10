import { describe, expect, it } from "vitest";
import { callTool, mcpResult } from "./helpers";

describe("stockroom smoke", () => {
  it("lists tools and returns whoami", async () => {
    const tools = await mcpResult("tools/list", {});
    expect(Array.isArray(tools.tools)).toBe(true);
    const whoami = await callTool("whoami", {}, { company: "smoke-co", user: "alice" });
    expect(whoami.isError).toBeFalsy();
    expect(JSON.stringify(whoami.structuredContent)).toContain("smoke-co");
  });
});
