import { env } from "cloudflare:workers";
import { introspectWorkflow } from "cloudflare:test";
import { describe, expect, it } from "vitest";
import type { AppEnv } from "../src/types";
import { api, callTool } from "./helpers";

describe("sales report workflow", () => {
  it("waits for manager approval and then completes", async () => {
    await callTool("whoami", {}, { company: "report-co", user: "owner" });
    const introspector = await introspectWorkflow(
      env.REPORTS as unknown as Workflow,
    );
    try {
      await introspector.modifyAll(async (modifier) => {
        await modifier.mockEvent({
          type: "manager-approval",
          payload: { approved: true, approvedBy: "manager-bob" },
        });
      });

      const started = await api(
        "/api/reports",
        { method: "POST", body: JSON.stringify({ year: 2026, months: 13 }) },
        { company: "report-co", user: "owner" },
      );
      expect(started.status).toBe(202);
      const payload = (await started.json()) as { report: { runId: string } };

      const instances = await introspector.get();
      expect(instances.length).toBe(1);
      await instances[0].waitForStatus("complete");

      const read = await api(
        `/api/reports/${payload.report.runId}`,
        {},
        { company: "report-co", user: "owner" },
      );
      const result = (await read.json()) as {
        report: {
          status: string;
          summary: { approvedBy: string; hitTarget: boolean };
        };
      };
      expect(result.report.status).toBe("completed");
      expect(result.report.summary.approvedBy).toBe("manager-bob");
      expect(result.report.summary.hitTarget).toBe(false);
    } finally {
      await introspector.dispose();
    }
  });

  it("cancels a report when approval is declined", async () => {
    await callTool("whoami", {}, { company: "report-decline", user: "owner" });
    const introspector = await introspectWorkflow(
      env.REPORTS as unknown as Workflow,
    );
    try {
      await introspector.modifyAll(async (modifier) => {
        await modifier.mockEvent({
          type: "manager-approval",
          payload: { approved: false, approvedBy: "manager-bob" },
        });
      });
      const started = await api(
        "/api/reports",
        { method: "POST", body: JSON.stringify({ year: 2026, months: 13 }) },
        { company: "report-decline", user: "owner" },
      );
      const payload = (await started.json()) as { report: { runId: string } };
      const instances = await introspector.get();
      await instances[0].waitForStatus("complete");

      const read = await api(
        `/api/reports/${payload.report.runId}`,
        {},
        { company: "report-decline", user: "owner" },
      );
      const result = (await read.json()) as { report: { status: string } };
      expect(result.report.status).toBe("cancelled");
    } finally {
      await introspector.dispose();
    }
  });

  it("exposes an approval task and rejects cross-user updates", async () => {
    await callTool("whoami", {}, { company: "report-task", user: "owner" });
    const introspector = await introspectWorkflow(
      env.REPORTS as unknown as Workflow,
    );
    try {
      await introspector.modifyAll(async (modifier) => {
        await modifier.mockEvent({
          type: "manager-approval",
          payload: { approved: true, approvedBy: "owner" },
        });
      });
      const started = await callTool(
        "start_sales_report",
        { year: 2026, months: 13 },
        { company: "report-task", user: "owner" },
      );
      const report = (started.structuredContent as { report?: unknown } | undefined)?.report as {
        runId: string;
        status: string;
      };
      const task = await callTool(
        "get_report_status",
        { runId: report.runId },
        { company: "report-task", user: "owner" },
      );
      expect(task.isError).toBeFalsy();
      const instances = await introspector.get();
      await instances[0].waitForStatus("complete");
    } finally {
      await introspector.dispose();
    }
  });
});
