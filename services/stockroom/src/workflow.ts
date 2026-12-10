import { WorkflowEntrypoint } from "cloudflare:workers";
import type { WorkflowEvent, WorkflowStep } from "cloudflare:workers";
import { getSalesSummary, getSettings, updateReport } from "./db";
import type { AppEnv, ReportParams, SalesSummary } from "./types";

export interface ApprovalPayload {
  approved: boolean;
  approvedBy: string;
  note?: string;
}

export class SalesReportWorkflow extends WorkflowEntrypoint<
  AppEnv,
  ReportParams
> {
  async run(
    event: WorkflowEvent<ReportParams>,
    step: WorkflowStep,
  ): Promise<{ runId: string; status: string; summary?: SalesSummary }> {
    const params = event.payload;
    try {
      const summary = await step.do("load-sales", async () =>
        getSalesSummary(this.env, params.companyId, params.year, params.months),
      );

      const settings = await step.do("load-settings", async () =>
        getSettings(this.env, params.companyId),
      );

      const needsApproval =
        params.months > 12 || summary.totalCents >= settings.salesTargetCents;
      let approvedBy = params.userId;

      if (needsApproval) {
        await step.do("request-approval", async () => {
          await updateReport(this.env, params.runId, {
            status: "input_required",
            step: "awaiting_manager_approval",
          });
        });
        const approval = await step.waitForEvent<ApprovalPayload>(
          "manager-approval",
          { type: "manager-approval", timeout: "24 hours" },
        );
        if (!approval.payload.approved) {
          await step.do("record-declined", async () => {
            await updateReport(this.env, params.runId, {
              status: "cancelled",
              step: "declined",
              error: "The report was not approved.",
            });
          });
          return { runId: params.runId, status: "cancelled" };
        }
        approvedBy = approval.payload.approvedBy;
      }

      const report = await step.do("finalize-report", async () => {
        const finalized: SalesSummary = {
          ...summary,
          targetCents: settings.salesTargetCents,
          hitTarget: summary.totalCents >= settings.salesTargetCents,
          approvedBy,
        };
        await updateReport(this.env, params.runId, {
          status: "completed",
          step: "complete",
          summary: finalized,
        });
        return finalized;
      });

      return { runId: params.runId, status: "completed", summary: report };
    } catch (error) {
      await step.do("record-failure", async () => {
        await updateReport(this.env, params.runId, {
          status: "failed",
          step: "failed",
          error: error instanceof Error ? error.message : "Unknown workflow error",
        });
      });
      throw error;
    }
  }
}
