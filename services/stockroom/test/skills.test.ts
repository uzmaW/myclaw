import { describe, expect, it } from "vitest";
import { callTool, mcpResult } from "./helpers";

describe("skills over MCP", () => {
  it("lists shared and company-scoped skills", async () => {
    const result = await mcpResult("skills/list", {}, { company: "skill-a" });
    const skills = result.skills as Array<Record<string, unknown>>;
    expect(skills).toHaveLength(2);
    expect(JSON.stringify(skills)).toContain("monthly-sales-review");
    expect(JSON.stringify(skills)).toContain("company-playbook");
    expect(JSON.stringify(skills)).toContain("skill-a");
  });

  it("reads the shared skill without tenant data", async () => {
    const list = await mcpResult("skills/list", {}, { company: "skill-b" });
    const skills = list.skills as Array<{ uri: string }>;
    const shared = skills.find((skill) => skill.uri.includes("monthly-sales-review"));
    expect(shared).toBeTruthy();
    expect(shared?.uri).not.toContain("skill-b");

    const read = await mcpResult(
      "resources/read",
      { uri: shared!.uri },
      { company: "skill-b" },
    );
    const contents = read.contents as Array<{ text: string }>;
    expect(contents[0].text).toContain("Monthly sales review");
  });

  it("reflects playbook updates for the same company only", async () => {
    await callTool(
      "update_company_playbook",
      {
        productTerms: "Net 30 for enterprise accounts.",
        signoffSteps: "Owner review then finance review.",
      },
      { company: "skill-c", user: "owner", role: "owner" },
    );
    const listC = await mcpResult("skills/list", {}, { company: "skill-c", user: "owner" });
    const playbookC = (listC.skills as Array<{ uri: string }>).find((skill) =>
      skill.uri.includes("company-playbook"),
    );
    const readC = await mcpResult(
      "resources/read",
      { uri: playbookC!.uri },
      { company: "skill-c", user: "owner" },
    );
    expect((readC.contents as Array<{ text: string }>)[0].text).toContain(
      "Net 30 for enterprise accounts.",
    );

    const listD = await mcpResult("skills/list", {}, { company: "skill-d", user: "owner" });
    const playbookD = (listD.skills as Array<{ uri: string }>).find((skill) =>
      skill.uri.includes("company-playbook"),
    );
    const readD = await mcpResult(
      "resources/read",
      { uri: playbookD!.uri },
      { company: "skill-d", user: "owner" },
    );
    expect((readD.contents as Array<{ text: string }>)[0].text).not.toContain(
      "Net 30 for enterprise accounts.",
    );
  });

  it("requires an admin or owner to update the playbook", async () => {
    const result = await callTool(
      "update_company_playbook",
      { productTerms: "Member cannot change this." },
      { company: "skill-e", user: "member", role: "member" },
    );
    expect(result.isError).toBe(true);
  });
});
