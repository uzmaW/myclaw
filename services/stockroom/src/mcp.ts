import {
  McpServer,
  ProtocolError,
  INVALID_PARAMS,
} from "@modelcontextprotocol/server";
import type {
  CallToolResult,
  Notification,
  ServerContext,
  StandardSchemaWithJSON,
} from "@modelcontextprotocol/server";
import * as z from "zod/v4";
import { HttpError, requireRole } from "./auth";
import {
  createImport,
  createOrder,
  createReport,
  currentMember,
  getCompanyPlan,
  getImport,
  getReport,
  getSalesSummary,
  getSettings,
  listEvents,
  listOrders,
  listReports,
  monthKey,
  nowIso,
  recordAudit,
  recordCheckout,
  setCompanyPlan,
  updateReport,
  updateSettings,
} from "./db";
import { emitOrderEvents } from "./lib/events";
import { parseCsvOrders } from "./lib/csv";
import type {
  AppEnv,
  Draft,
  DraftLine,
  Identity,
  ReportRecord,
  Role,
  SalesSummary,
  WidgetName,
} from "./types";
import { skillsFor } from "./skills";
import { registerWidgets, widgetMeta } from "./widgets";
import { 
  toolIngestDocuments, 
  toolSemanticSearch, 
  toolListKnowledgeDocuments 
} from "./semantic-search";

const RATE_LIMIT = 30;
const RATE_WINDOW_MS = 60_000;
const IMPORT_CHUNK = 50;
const MAX_IMPORT_ROWS = 5_000;

interface ToolOutput {
  content: Array<{ type: "text"; text: string }>;
  structuredContent?: Record<string, unknown>;
  _meta?: Record<string, unknown>;
  isError?: boolean;
}

interface TaskState {
  taskId: string;
  status: "working" | "input_required" | "completed" | "failed" | "cancelled";
  ttl: number;
  ttlMs: number;
  createdAt: string;
  lastUpdatedAt: string;
  pollInterval: number;
  pollIntervalMs: number;
  statusMessage?: string;
}

function text(value: string, structured?: Record<string, unknown>, widget?: WidgetName): ToolOutput {
  return {
    content: [{ type: "text", text: value }],
    ...(structured ? { structuredContent: structured } : {}),
    ...(widget ? { _meta: widgetMeta(widget) } : {}),
  };
}

function failure(error: unknown): ToolOutput {
  const message =
    error instanceof HttpError
      ? error.message
      : error instanceof Error
        ? error.message
        : "The tool call failed.";
  return {
    content: [{ type: "text", text: message }],
    isError: true,
  };
}

function userState(env: AppEnv, identity: Identity) {
  return env.USER_STATE.get(
    env.USER_STATE.idFromName(`${identity.companyId}:${identity.userId}`),
  );
}

function companyMeter(env: AppEnv, companyId: string) {
  return env.COMPANY_METER.get(env.COMPANY_METER.idFromName(companyId));
}

async function guardedTool(
  name: string,
  env: AppEnv,
  identity: Identity,
  units: number,
  fn: () => Promise<ToolOutput>,
): Promise<ToolOutput> {
  const started = Date.now();
  const traceId = crypto.randomUUID();
  try {
    const rate = await userState(env, identity).checkRateLimit({
      tool: name,
      limit: RATE_LIMIT,
      windowMs: RATE_WINDOW_MS,
    });
    if (!rate.allowed) {
      throw new HttpError(
        429,
        `Rate limit reached for ${name}; retry in ${Math.ceil(rate.retryAfterMs / 1000)}s.`,
      );
    }
    const plan = await getCompanyPlan(env, identity.companyId);
    const usage = await companyMeter(env, identity.companyId).consume({
      month: monthKey(),
      limit: plan.limit,
      units,
    });
    if (!usage.allowed) {
      throw new HttpError(
        402,
        `The ${plan.plan} plan allows ${plan.limit} units per month. Upgrade or wait until next month.`,
      );
    }
    const result = await fn();
    await recordAudit(env, identity, name, !result.isError, Date.now() - started);
    console.log(
      JSON.stringify({
        traceId,
        tool: name,
        companyId: identity.companyId,
        userId: identity.userId,
        ok: !result.isError,
        durationMs: Date.now() - started,
        plan: plan.plan,
        used: usage.used,
      }),
    );
    return result;
  } catch (error) {
    const status = error instanceof HttpError ? error.status : 500;
    const errorType = error instanceof Error ? error.name : "Error";
    await recordAudit(env, identity, name, false, Date.now() - started, errorType);
    console.log(
      JSON.stringify({
        traceId,
        tool: name,
        companyId: identity.companyId,
        userId: identity.userId,
        ok: false,
        status,
        durationMs: Date.now() - started,
        errorType,
      }),
    );
    return failure(error);
  }
}

function taskStatus(record: ReportRecord): TaskState["status"] {
  return record.status;
}

function taskState(record: ReportRecord): TaskState {
  return {
    taskId: record.runId,
    status: taskStatus(record),
    ttl: 86_400_000,
    ttlMs: 86_400_000,
    createdAt: record.createdAt,
    lastUpdatedAt: record.updatedAt,
    pollInterval: 2_000,
    pollIntervalMs: 2_000,
    ...(record.step ? { statusMessage: record.step } : {}),
  };
}

function taskPayload(record: ReportRecord): Record<string, unknown> {
  const state = taskState(record);
  return {
    resultType: "task",
    ...state,
    task: state,
  };
}

function taskResultPayload(record: ReportRecord): Record<string, unknown> {
  const state = taskState(record);
  const payload: Record<string, unknown> = {
    resultType: "complete",
    ...state,
    task: state,
  };
  if (record.status === "completed" && record.summary) {
    const result = text(
      `Report ${record.runId} is complete.`,
      { report: record, summary: record.summary },
      "report",
    );
    payload.result = result;
  }
  if (record.status === "failed") {
    payload.error = {
      code: INVALID_PARAMS,
      message: record.error ?? "The report failed.",
    };
  }
  if (record.status === "input_required") {
    payload.inputRequests = {
      approve: {
        type: "elicitation",
        method: "elicitation/create",
        message:
          "This report needs manager approval. Approve it to continue, or decline to cancel.",
        requestedSchema: {
          type: "object",
          properties: {
            approve: { type: "boolean" },
            note: { type: "string" },
          },
          required: ["approve"],
        },
      },
    };
  }
  return payload;
}

function supportsTasks(ctx: ServerContext): boolean {
  const capabilities = (
    ctx.mcpReq.envelope as
      | { clientCapabilities?: { extensions?: Record<string, unknown> } }
      | undefined
  )?.clientCapabilities;
  return Boolean(capabilities?.extensions?.["io.modelcontextprotocol/tasks"]);
}

export async function startReport(
  env: AppEnv,
  identity: Identity,
  year: number,
  months: number,
): Promise<ReportRecord> {
  if (!Number.isInteger(year) || year < 2000 || year > 2100) {
    throw new HttpError(400, "year must be between 2000 and 2100");
  }
  if (!Number.isInteger(months) || months < 1 || months > 36) {
    throw new HttpError(400, "months must be between 1 and 36");
  }
  const runId = crypto.randomUUID();
  await createReport(env, runId, identity.companyId, identity.userId);
  try {
    await env.REPORTS.create({
      id: runId,
      params: {
        runId,
        companyId: identity.companyId,
        userId: identity.userId,
        role: identity.role,
        year,
        months,
      },
    });
  } catch (error) {
    await updateReport(env, runId, {
      status: "failed",
      step: "create",
      error: error instanceof Error ? error.message : "Could not start the workflow",
    });
    throw error;
  }
  const record = await getReport(env, identity.companyId, runId);
  if (!record) throw new HttpError(500, "The report could not be created.");
  return record;
}

function approvalAnswer(responses: Record<string, unknown>): boolean | undefined {
  for (const value of Object.values(responses)) {
    if (!value || typeof value !== "object") continue;
    const item = value as Record<string, unknown>;
    const content = item.content as Record<string, unknown> | undefined;
    const action = item.action;
    if (
      content?.approve === true ||
      item.approve === true ||
      (action === "accept" && content?.approve !== false)
    ) {
      return true;
    }
    if (
      content?.approve === false ||
      item.approve === false ||
      action === "decline" ||
      action === "cancel"
    ) {
      return false;
    }
  }
  return undefined;
}

function eventDescriptors() {
  return [
    {
      name: "order.created",
      description: "Fires after an order is created for this company.",
      delivery: ["poll", "stream", "webhook"],
      inputSchema: { type: "object", properties: {} },
      payloadSchema: {
        type: "object",
        properties: {
          orderId: { type: "string" },
          customer: { type: "string" },
          totalCents: { type: "number" },
          currency: { type: "string" },
        },
        required: ["orderId", "totalCents", "currency"],
      },
    },
    {
      name: "sales.threshold_reached",
      description: "Fires once when the month's sales cross the configured threshold.",
      delivery: ["poll", "stream", "webhook"],
      inputSchema: { type: "object", properties: {} },
      payloadSchema: {
        type: "object",
        properties: {
          month: { type: "string" },
          totalCents: { type: "number" },
          thresholdCents: { type: "number" },
        },
        required: ["month", "totalCents", "thresholdCents"],
      },
    },
  ];
}

function occurrence(event: {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  createdAt: string;
}) {
  return {
    eventId: event.id,
    name: event.type,
    timestamp: event.createdAt,
    data: event.payload,
    cursor: `evt:${event.id}`,
  };
}

type EventOccurrence = ReturnType<typeof occurrence>;

interface EventRow {
  id: string;
  type: string;
  payload_json: string;
  created_at: string;
}

interface EventPage {
  events: EventOccurrence[];
  cursor: string;
  hasMore: boolean;
  truncated: boolean;
}

async function readEventRows(
  env: AppEnv,
  identity: Identity,
  name: string,
  cursor: string | null,
  limit: number,
): Promise<EventPage> {
  if (cursor === null) {
    return {
      events: [],
      cursor: `now:${nowIso()}`,
      hasMore: false,
      truncated: false,
    };
  }
  let rows;
  if (cursor.startsWith("now:")) {
    const after = cursor.slice(4);
    rows = await env.DB.prepare(
      `SELECT id, type, payload_json, created_at FROM events
       WHERE company_id = ? AND type = ? AND created_at > ?
       ORDER BY created_at, id LIMIT ?`,
    )
      .bind(identity.companyId, name, after, limit + 1)
      .all<EventRow>();
  } else {
    const eventId = cursor.replace(/^evt:/, "");
    const anchor = await env.DB.prepare(
      "SELECT created_at FROM events WHERE id = ? AND company_id = ?",
    )
      .bind(eventId, identity.companyId)
      .first<{ created_at: string }>();
    if (!anchor) {
      return {
        events: [],
        cursor: `now:${nowIso()}`,
        hasMore: false,
        truncated: true,
      };
    }
    rows = await env.DB.prepare(
      `SELECT id, type, payload_json, created_at FROM events
       WHERE company_id = ? AND type = ?
         AND (created_at > ? OR (created_at = ? AND id > ?))
       ORDER BY created_at, id LIMIT ?`,
    )
      .bind(
        identity.companyId,
        name,
        anchor.created_at,
        anchor.created_at,
        eventId,
        limit + 1,
      )
      .all<EventRow>();
  }
  const hasMore = rows.results.length > limit;
  const events = rows.results.slice(0, limit).map((row) =>
    occurrence({
      id: row.id,
      type: row.type,
      payload: JSON.parse(row.payload_json) as Record<string, unknown>,
      createdAt: row.created_at,
    }),
  );
  return {
    events,
    cursor: events.at(-1)?.cursor ?? cursor,
    hasMore,
    truncated: false,
  };
}

function registerTaskHandlers(mcp: McpServer, env: AppEnv, identity: Identity): void {
  mcp.server.setRequestHandler(
    "tasks/get",
    { params: z.object({ taskId: z.string() }) },
    async (params) => {
      const record = await getReport(env, identity.companyId, params.taskId);
      if (!record) {
        throw new ProtocolError(INVALID_PARAMS, "Task not found");
      }
      return taskResultPayload(record);
    },
  );

  mcp.server.setRequestHandler(
    "tasks/update",
    {
      params: z.object({
        taskId: z.string(),
        inputResponses: z.record(z.string(), z.unknown()).default({}),
      }),
    },
    async (params) => {
      const record = await getReport(env, identity.companyId, params.taskId);
      if (!record) {
        throw new ProtocolError(INVALID_PARAMS, "Task not found");
      }
      if (record.userId !== identity.userId) {
        throw new ProtocolError(INVALID_PARAMS, "Task not found");
      }
      const member = await currentMember(env, identity.companyId, identity.userId);
      if (!member) {
        await updateReport(env, record.runId, {
          status: "cancelled",
          step: "membership_revoked",
          error: "The task owner is no longer a member of this company.",
        });
        try {
          const instance = await env.REPORTS.get(record.runId);
          await instance.terminate();
        } catch {
          // The workflow may already be terminal.
        }
        throw new ProtocolError(
          INVALID_PARAMS,
          "The task owner is no longer a member of this company.",
        );
      }
      requireRole({ ...identity, role: member }, ["owner", "admin"]);
      const approved = approvalAnswer(params.inputResponses);
      if (approved === undefined) {
        throw new ProtocolError(INVALID_PARAMS, "No usable approval response");
      }
      const instance = await env.REPORTS.get(record.runId);
      await instance.sendEvent({
        type: "manager-approval",
        payload: { approved, approvedBy: identity.userId },
      });
      return { resultType: "complete" };
    },
  );

  mcp.server.setRequestHandler(
    "tasks/cancel",
    { params: z.object({ taskId: z.string() }) },
    async (params) => {
      const record = await getReport(env, identity.companyId, params.taskId);
      if (!record) {
        throw new ProtocolError(INVALID_PARAMS, "Task not found");
      }
      await updateReport(env, record.runId, {
        status: "cancelled",
        step: "cancelled",
      });
      try {
        const instance = await env.REPORTS.get(record.runId);
        await instance.terminate();
      } catch {
        // The workflow may already be terminal.
      }
      const updated = await getReport(env, identity.companyId, record.runId);
      return taskResultPayload(updated ?? record);
    },
  );
}

function registerEventHandlers(mcp: McpServer, env: AppEnv, identity: Identity): void {
  mcp.server.setRequestHandler(
    "events/list",
    { params: z.object({ cursor: z.string().optional() }) },
    async () => ({ resultType: "complete", events: eventDescriptors() }),
  );

  mcp.server.setRequestHandler(
    "events/poll",
    {
      params: z.object({
        name: z.string(),
        arguments: z.record(z.string(), z.unknown()).optional(),
        cursor: z.string().nullable().optional(),
        maxAgeMs: z.number().optional(),
        maxEvents: z.number().int().positive().max(100).optional(),
      }),
    },
    async (params) => {
      const descriptor = eventDescriptors().find((event) => event.name === params.name);
      if (!descriptor) {
        throw new ProtocolError(INVALID_PARAMS, "Unknown event type");
      }
const limit = params.maxEvents ?? 20;
      const cursor = params.cursor ?? null;
      const page = await readEventRows(
        env,
        identity,
        params.name,
        cursor,
        limit,
      );
      return {
        resultType: "complete",
        events: page.events,
        cursor: page.cursor,
        truncated: page.truncated,
        hasMore: page.hasMore,
        nextPollMs: 15_000,
      };
    },
  );

  mcp.server.setRequestHandler(
    "events/subscribe",
    {
      params: z.object({
        name: z.string(),
        arguments: z.record(z.string(), z.unknown()).optional(),
        delivery: z.object({
          mode: z.literal("webhook"),
          url: z.string().url(),
          secret: z.string().min(20),
        }),
        cursor: z.string().nullable().optional(),
        ttlMs: z.number().int().positive().optional(),
      }),
    },
    async (params) => {
      const descriptor = eventDescriptors().find((event) => event.name === params.name);
      if (!descriptor) {
        throw new ProtocolError(INVALID_PARAMS, "Unknown event type");
      }
      const url = new URL(params.delivery.url);
      if (url.protocol !== "https:") {
        throw new ProtocolError(INVALID_PARAMS, "Webhook URL must use https");
      }
      if (!/^whsec_[A-Za-z0-9+/]{32,}={0,2}$/.test(params.delivery.secret)) {
        throw new ProtocolError(INVALID_PARAMS, "Invalid webhook secret");
      }
      const key = `${identity.companyId}:${identity.userId}:${params.delivery.url}:${params.name}:${JSON.stringify(params.arguments ?? {})}`;
      const digest = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(key),
      );
      const id = `sub_${[...new Uint8Array(digest)]
        .slice(0, 12)
        .map((byte) => byte.toString(16).padStart(2, "0"))
        .join("")}`;
      await userState(env, identity).addSubscription({
        id,
        type: params.name,
        url: params.delivery.url,
        mode: "webhook",
        secret: params.delivery.secret,
      });
      await companyMeter(env, identity.companyId).registerSubscriber(identity.userId);
      const ttl = params.ttlMs ?? 3_600_000;
      return {
        resultType: "complete",
        id,
        refreshBefore: new Date(Date.now() + ttl).toISOString(),
        cursor: params.cursor ?? `now:${nowIso()}`,
        truncated: false,
      };
    },
  );

  mcp.server.setRequestHandler(
    "events/unsubscribe",
    {
      params: z.object({
        name: z.string().optional(),
        id: z.string().optional(),
        delivery: z.object({ url: z.string().url() }).optional(),
      }),
    },
    async (params) => {
      const user = userState(env, identity);
      const subscriptions = await user.listSubscriptions();
      const match = subscriptions.find(
        (subscription) =>
          (params.id && subscription.id === params.id) ||
          (params.name &&
            subscription.type === params.name &&
            (!params.delivery || subscription.url === params.delivery.url)),
      );
      if (match) await user.removeSubscription(match.id);
      return { resultType: "complete" };
    },
  );

  mcp.server.setRequestHandler(
    "events/stream",
    {
      params: z.object({
        name: z.string(),
        arguments: z.record(z.string(), z.unknown()).optional(),
        cursor: z.string().nullable().optional(),
        maxEvents: z.number().int().positive().max(100).optional(),
        durationMs: z.number().int().positive().max(60_000).optional(),
        nextPollMs: z.number().int().positive().max(5_000).optional(),
      }),
    },
    async (params, ctx) => {
      const descriptor = eventDescriptors().find((event) => event.name === params.name);
      if (!descriptor) {
        throw new ProtocolError(INVALID_PARAMS, "Unknown event type");
      }
      const limit = params.maxEvents ?? 20;
      const pollInterval = Math.max(params.nextPollMs ?? 1_000, 250);
      const deadline = Date.now() + (params.durationMs ?? 10_000);
      let cursor = params.cursor ?? `now:${nowIso()}`;
      const streamed: EventOccurrence[] = [];

      while (Date.now() < deadline && !ctx.mcpReq.signal.aborted) {
        const page = await readEventRows(
          env,
          identity,
          params.name,
          cursor,
          limit,
        );
        for (const event of page.events) {
          await ctx.mcpReq.notify({
            method: "notifications/event",
            params: {
              name: params.name,
              occurrence: event,
              cursor: page.cursor,
            },
          } as Notification);
          streamed.push(event);
        }
        cursor = page.cursor;
        await new Promise((resolve) => setTimeout(resolve, pollInterval));
      }

      return {
        resultType: "complete",
        events: streamed,
        cursor,
        truncated: false,
        hasMore: false,
        nextPollMs: pollInterval,
      };
    },
  );
}

export function createStockroomServer(
  env: AppEnv,
  identity: Identity,
): McpServer {
  const mcp = new McpServer(
    { name: "stockroom-sales", version: "0.1.0" },
    {
      instructions:
        "Stockroom is a multi-tenant sales service. Use the skills and tools you are authorized for; never mix company data.",
    },
  );

  skillsFor(env, identity).attach(mcp);
  registerWidgets(mcp);
  registerTaskHandlers(mcp, env, identity);
  registerEventHandlers(mcp, env, identity);
  mcp.server.registerCapabilities({
    extensions: {
      "io.modelcontextprotocol/tasks": {},
      "io.modelcontextprotocol/events": { listChanged: false },
    },
  });

  const register = mcp.registerTool.bind(mcp) as unknown as <
    S extends StandardSchemaWithJSON,
  >(
    name: string,
    config: {
      title?: string;
      description?: string;
      inputSchema: S;
    },
    callback: (
      input: StandardSchemaWithJSON.InferOutput<S>,
      ctx: ServerContext,
    ) => Promise<ToolOutput>,
  ) => unknown;

  const tool = <S extends StandardSchemaWithJSON>(
    name: string,
    config: {
      title?: string;
      description?: string;
      inputSchema: S;
    },
    units: number,
    handler: (input: StandardSchemaWithJSON.InferOutput<S>, ctx: ServerContext) => Promise<ToolOutput>,
  ) => {
    register(name, config, async (input, ctx) =>
      guardedTool(name, env, identity, units, () => handler(input, ctx)),
    );
  };

  tool(
    "whoami",
    {
      title: "Who am I",
      description: "Return the authenticated user, company, role and plan.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const plan = await getCompanyPlan(env, identity.companyId);
      const usage = await companyMeter(env, identity.companyId).getUsage(monthKey());
      return text(
        `Signed in as ${identity.userId} in ${identity.companyId} (${identity.role}).`,
        {
          userId: identity.userId,
          companyId: identity.companyId,
          role: identity.role,
          plan: plan.plan,
          used: usage,
          limit: plan.limit,
        },
        "plan",
      );
    },
  );

  tool(
    "get_sales_summary",
    {
      title: "Get sales summary",
      description: "Summarize orders for a year, including monthly and customer breakdowns.",
      inputSchema: z.object({
        year: z.number().int().min(2000).max(2100).optional(),
        months: z.number().int().min(1).max(36).optional(),
      }),
    },
    1,
    async (input: { year?: number; months?: number }) => {
      const year = input.year ?? new Date().getUTCFullYear();
      const months = input.months ?? 12;
      const summary = await getSalesSummary(env, identity.companyId, year, months);
      const settings = await getSettings(env, identity.companyId);
      const enriched: SalesSummary = {
        ...summary,
        targetCents: settings.salesTargetCents,
        hitTarget: summary.totalCents >= settings.salesTargetCents,
      };
      return text(
        `${year}: ${summary.orderCount} orders, ${(summary.totalCents / 100).toFixed(2)} USD.`,
        { summary: enriched },
        "chart",
      );
    },
  );

  tool(
    "list_orders",
    {
      title: "List orders",
      description: "List the most recent orders for this company.",
      inputSchema: z.object({
        limit: z.number().int().min(1).max(50).optional(),
      }),
    },
    1,
    async (input: { limit?: number }) => {
      const orders = await listOrders(env, identity.companyId, input.limit ?? 20);
      return text(`Returned ${orders.length} orders.`, { orders }, "table");
    },
  );

  tool(
    "create_order",
    {
      title: "Create order",
      description: "Create a completed order and publish an order.created event.",
      inputSchema: z.object({
        customer: z.string().min(1).max(200),
        totalCents: z.number().int().min(0).max(1_000_000_000),
        currency: z.string().regex(/^[A-Za-z]{3}$/).optional(),
        note: z.string().max(2000).optional(),
      }),
    },
    1,
    async (input: {
      customer: string;
      totalCents: number;
      currency?: string;
      note?: string;
    }) => {
      const order = await createOrder(env, {
        companyId: identity.companyId,
        userId: identity.userId,
        customer: input.customer,
        totalCents: input.totalCents,
        currency: input.currency ?? "USD",
        note: input.note ?? "",
      });
      await emitOrderEvents(env, identity, {
        id: order.id,
        customer: order.customer,
        totalCents: order.totalCents,
        currency: input.currency ?? "USD",
      });
      return text(
        `Created order ${order.id} for ${input.customer}.`,
        { order },
        "table",
      );
    },
  );

  tool(
    "create_draft_order",
    {
      title: "Create or update draft order",
      description:
        "Save a per-user draft order. Drafts survive Worker restarts and are isolated by company and user.",
      inputSchema: z.object({
        customer: z.string().min(1).max(200),
        currency: z.string().regex(/^[A-Za-z]{3}$/).optional(),
        lines: z
          .array(
            z.object({
              product: z.string().min(1).max(200),
              quantity: z.number().int().min(1).max(100_000),
              unitCents: z.number().int().min(0).max(100_000_000),
            }),
          )
          .min(1)
          .max(100),
      }),
    },
    1,
    async (input: {
      customer: string;
      currency?: string;
      lines: DraftLine[];
    }) => {
      const draft: Draft = {
        companyId: identity.companyId,
        userId: identity.userId,
        customer: input.customer,
        currency: (input.currency ?? "USD").toUpperCase(),
        lines: input.lines,
        updatedAt: nowIso(),
      };
      await userState(env, identity).saveDraft(draft);
      return text("Draft order saved.", { draft }, "form");
    },
  );

  tool(
    "get_draft_order",
    {
      title: "Get draft order",
      description: "Return the caller's current draft order, if any.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const draft = await userState(env, identity).getDraft();
      return text(draft ? "Draft order found." : "No draft order.", { draft }, "form");
    },
  );

  tool(
    "clear_draft_order",
    {
      title: "Clear draft order",
      description: "Delete the caller's current draft order.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      await userState(env, identity).clearDraft();
      return text("Draft order cleared.");
    },
  );

  tool(
    "finalize_draft_order",
    {
      title: "Finalize draft order",
      description: "Turn the caller's draft into a real order and clear the draft.",
      inputSchema: z.object({}),
    },
    2,
    async () => {
      const user = userState(env, identity);
      const draft = await user.getDraft();
      if (!draft) throw new HttpError(400, "There is no draft order to finalize.");
      const totalCents = draft.lines.reduce(
        (sum, line) => sum + line.quantity * line.unitCents,
        0,
      );
      const order = await createOrder(env, {
        companyId: identity.companyId,
        userId: identity.userId,
        customer: draft.customer,
        totalCents,
        currency: draft.currency,
        note: draft.lines
          .map((line) => `${line.quantity}x ${line.product}`)
          .join(", "),
      });
      await emitOrderEvents(env, identity, {
        id: order.id,
        customer: order.customer,
        totalCents: order.totalCents,
        currency: draft.currency,
      });
      await user.clearDraft();
      return text(`Finalized order ${order.id}.`, { order }, "table");
    },
  );

  tool(
    "import_orders",
    {
      title: "Import orders from CSV",
      description:
        "Queue a CSV order import. Bad rows are reported without blocking good rows.",
      inputSchema: z.object({
        csv: z.string().min(1).max(2_000_000),
      }),
    },
    5,
    async (input: { csv: string }) => {
      const rows = parseCsvOrders(input.csv);
      if (rows.length === 0) throw new HttpError(400, "The CSV has no data rows.");
      if (rows.length > MAX_IMPORT_ROWS) {
        throw new HttpError(400, `Import at most ${MAX_IMPORT_ROWS} rows at a time.`);
      }
      const importId = await createImport(env, identity, rows.length);
      for (let offset = 0; offset < rows.length; offset += IMPORT_CHUNK) {
        await env.IMPORTS.send({
          importId,
          companyId: identity.companyId,
          userId: identity.userId,
          role: identity.role,
          rows: rows.slice(offset, offset + IMPORT_CHUNK),
          totalRows: rows.length,
          createdAt: nowIso(),
        });
      }
      return text(
        `Queued ${rows.length} rows as import ${importId}.`,
        { importId, totalRows: rows.length, status: "processing" },
        "table",
      );
    },
  );

  tool(
    "get_import_status",
    {
      title: "Get import status",
      description: "Return progress and the first few failed rows for an import.",
      inputSchema: z.object({ importId: z.string() }),
    },
    1,
    async (input: { importId: string }) => {
      const record = await getImport(env, identity.companyId, input.importId);
      if (!record) throw new HttpError(404, "Import not found.");
      return text(`Import ${input.importId} is ${String(record.status)}.`, { import: record });
    },
  );

  const startReportTool = async (
    input: { year?: number; months?: number },
    ctx: ServerContext,
  ) => {
    const year = input.year ?? new Date().getUTCFullYear();
    const months = input.months ?? 12;
    const record = await startReport(env, identity, year, months);
    if (supportsTasks(ctx)) {
      return taskPayload(record) as unknown as ToolOutput;
    }
    return text(
      `Started report ${record.runId}. Poll get_report_status until it completes.`,
      { report: record },
      "report",
    );
  };

  tool(
    "generate_sales_report",
    {
      title: "Generate sales report",
      description:
        "Start a durable year-end sales report. Clients with Tasks support receive a task handle; others receive a run ID.",
      inputSchema: z.object({
        year: z.number().int().min(2000).max(2100).optional(),
        months: z.number().int().min(1).max(36).optional(),
      }),
    },
    5,
    startReportTool,
  );

  tool(
    "start_sales_report",
    {
      title: "Start sales report",
      description: "Fallback report starter that always returns a plain run ID.",
      inputSchema: z.object({
        year: z.number().int().min(2000).max(2100).optional(),
        months: z.number().int().min(1).max(36).optional(),
      }),
    },
    5,
    async (input: { year?: number; months?: number }) => {
      const record = await startReport(
        env,
        identity,
        input.year ?? new Date().getUTCFullYear(),
        input.months ?? 12,
      );
      return text(
        `Started report ${record.runId}. Poll get_report_status until it completes.`,
        { report: record },
        "report",
      );
    },
  );

  tool(
    "get_report_status",
    {
      title: "Get report status",
      description: "Return the status and result of a sales report.",
      inputSchema: z.object({ runId: z.string() }),
    },
    1,
    async (input: { runId: string }) => {
      const record = await getReport(env, identity.companyId, input.runId);
      if (!record) throw new HttpError(404, "Report not found.");
      return text(`Report ${record.runId} is ${record.status}.`, { report: record }, "report");
    },
  );

  tool(
    "approve_sales_report",
    {
      title: "Approve sales report",
      description: "Manager approval for a report waiting in input_required.",
      inputSchema: z.object({
        runId: z.string(),
        approved: z.boolean(),
      }),
    },
    1,
    async (input: { runId: string; approved: boolean }) => {
      requireRole(identity, ["owner", "admin"]);
      const record = await getReport(env, identity.companyId, input.runId);
      if (!record) throw new HttpError(404, "Report not found.");
      if (record.status !== "input_required") {
        throw new HttpError(409, "The report is not waiting for approval.");
      }
      const instance = await env.REPORTS.get(input.runId);
      await instance.sendEvent({
        type: "manager-approval",
        payload: { approved: input.approved, approvedBy: identity.userId },
      });
      return text(`${input.approved ? "Approved" : "Declined"} report ${input.runId}.`, {
        runId: input.runId,
        approved: input.approved,
      });
    },
  );

  tool(
    "list_reports",
    {
      title: "List reports",
      description: "List recent sales reports for this company.",
      inputSchema: z.object({
        limit: z.number().int().min(1).max(50).optional(),
      }),
    },
    1,
    async (input: { limit?: number }) => {
      const reports = await listReports(env, identity.companyId, input.limit ?? 20);
      return text(`Returned ${reports.length} reports.`, { reports }, "report");
    },
  );

  tool(
    "subscribe_events",
    {
      title: "Subscribe to events",
      description:
        "Register a webhook subscription for company events. The secret must start with whsec_ and be base64 of 24-64 random bytes.",
      inputSchema: z.object({
        type: z.enum(["order.created", "sales.threshold_reached", "all"]).default("all"),
        mode: z.enum(["webhook", "poll"]).default("poll"),
        url: z.string().url().optional(),
        secret: z.string().min(20).optional(),
      }),
    },
    1,
    async (input: {
      type: string;
      mode: string;
      url?: string;
      secret?: string;
    }) => {
      if (input.mode === "webhook") {
        if (!input.url || !input.secret) {
          throw new HttpError(400, "Webhook subscriptions need url and secret.");
        }
        const parsed = new URL(input.url);
        if (parsed.protocol !== "https:") {
          throw new HttpError(400, "Webhook URL must use https.");
        }
        if (!/^whsec_[A-Za-z0-9+/]{32,}={0,2}$/.test(input.secret)) {
          throw new HttpError(400, "Invalid webhook secret.");
        }
      }
      const id = `sub_${crypto.randomUUID()}`;
      const subscriptions = await userState(env, identity).addSubscription({
        id,
        type: input.type,
        url: input.url ?? "",
        mode: input.mode as "webhook" | "poll",
        ...(input.secret ? { secret: input.secret } : {}),
      });
      await companyMeter(env, identity.companyId).registerSubscriber(identity.userId);
      return text("Subscription saved.", { subscriptions }, "table");
    },
  );

  tool(
    "unsubscribe_events",
    {
      title: "Unsubscribe from events",
      description: "Remove one of the caller's event subscriptions.",
      inputSchema: z.object({ id: z.string() }),
    },
    1,
    async (input: { id: string }) => {
      const subscriptions = await userState(env, identity).removeSubscription(input.id);
      return text("Subscription removed.", { subscriptions });
    },
  );

  tool(
    "list_subscriptions",
    {
      title: "List event subscriptions",
      description: "List the caller's event subscriptions.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const subscriptions = await userState(env, identity).listSubscriptions();
      const safe = subscriptions.map((subscription) => ({
        id: subscription.id,
        type: subscription.type,
        mode: subscription.mode,
        url: subscription.url,
      }));
      return text(`Returned ${safe.length} subscriptions.`, { subscriptions: safe }, "table");
    },
  );

  tool(
    "list_recent_events",
    {
      title: "List recent events",
      description: "Fallback event feed for clients without Events extension support.",
      inputSchema: z.object({
        limit: z.number().int().min(1).max(50).optional(),
      }),
    },
    1,
    async (input: { limit?: number }) => {
      const events = await listEvents(env, identity.companyId, input.limit ?? 20);
      return text(`Returned ${events.length} events.`, { events }, "table");
    },
  );

  tool(
    "get_plan_usage",
    {
      title: "Get plan and usage",
      description: "Show the company's plan, monthly tool-unit usage and remaining units.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const plan = await getCompanyPlan(env, identity.companyId);
      const used = await companyMeter(env, identity.companyId).getUsage(monthKey());
      return text(
        `${plan.plan} plan: ${used}/${plan.limit} units used this month.`,
        { plan: plan.plan, used, limit: plan.limit, remaining: Math.max(0, plan.limit - used) },
        "plan",
      );
    },
  );

  tool(
    "upgrade_plan",
    {
      title: "Upgrade plan",
      description: "Create a Stripe checkout session for the Pro or Team plan.",
      inputSchema: z.object({ plan: z.enum(["pro", "team"]) }),
    },
    1,
    async (input: { plan: "pro" | "team" }) => {
      requireRole(identity, ["owner"]);
      const price =
        input.plan === "pro" ? env.STRIPE_PRICE_PRO : env.STRIPE_PRICE_TEAM;
      const stripeSecret = env.STRIPE_SECRET_KEY ?? env.STRIPE_SECRET;
      if (!stripeSecret || !price) {
        if (env.DEV_TOKEN) {
          await setCompanyPlan(env, identity.companyId, input.plan);
          return text(`Local upgrade to ${input.plan} applied.`, {
            plan: input.plan,
            local: true,
          }, "plan");
        }
        throw new HttpError(503, "Billing is not configured.");
      }
      const checkoutBaseUrl = env.CHECKOUT_BASE_URL ?? "https://example.com";
      if (!checkoutBaseUrl.startsWith("https://")) {
        throw new HttpError(503, "CHECKOUT_BASE_URL must use HTTPS.");
      }
      const form = new URLSearchParams();
      form.set("mode", "subscription");
      form.set("line_items[0][price]", price);
      form.set("line_items[0][quantity]", "1");
      form.set("success_url", `${checkoutBaseUrl}/success`);
      form.set("cancel_url", `${checkoutBaseUrl}/cancel`);
      form.set("client_reference_id", identity.companyId);
      form.set("metadata[company_id]", identity.companyId);
      form.set("metadata[plan_id]", input.plan);
      const response = await fetch("https://api.stripe.com/v1/checkout/sessions", {
        method: "POST",
        headers: {
          authorization: `Bearer ${stripeSecret}`,
          "content-type": "application/x-www-form-urlencoded",
        },
        body: form,
      });
      if (!response.ok) {
        throw new HttpError(502, "Stripe checkout could not be created.");
      }
      const session = (await response.json()) as { id: string; url: string };
      await recordCheckout(env, identity.companyId, session.id, input.plan);
      return text(`Checkout ready for ${input.plan}.`, {
        plan: input.plan,
        checkoutId: session.id,
        url: session.url,
      }, "plan");
    },
  );

  tool(
    "update_company_playbook",
    {
      title: "Update company playbook",
      description: "Admin-only update of the company skill's target, terms and sign-off steps.",
      inputSchema: z.object({
        salesTargetCents: z.number().int().min(0).max(1_000_000_000).optional(),
        monthlyThresholdCents: z.number().int().min(0).max(1_000_000_000).optional(),
        productTerms: z.string().max(4000).optional(),
        signoffSteps: z.string().max(4000).optional(),
      }),
    },
    1,
    async (input: {
      salesTargetCents?: number;
      monthlyThresholdCents?: number;
      productTerms?: string;
      signoffSteps?: string;
    }) => {
      requireRole(identity, ["owner", "admin"]);
      const settings = await updateSettings(env, identity.companyId, input);
      return text(`Company playbook updated to version ${settings.version}.`, {
        settings,
      }, "report");
    },
  );

  tool(
    "list_company_members",
    {
      title: "List company members",
      description: "List the members of the authenticated company.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const { results } = await env.DB.prepare(
        "SELECT user_id, role FROM members WHERE company_id = ? ORDER BY user_id",
      )
        .bind(identity.companyId)
        .all<{ user_id: string; role: Role }>();
      return text(`Returned ${results.length} members.`, { members: results }, "table");
    },
  );

  tool(
    "get_dashboard",
    {
      title: "Get dashboard",
      description:
        "Return an intent-driven dashboard with sales, recent orders, plan usage and the latest events.",
      inputSchema: z.object({}),
    },
    1,
    async () => {
      const year = new Date().getUTCFullYear();
      const summary = await getSalesSummary(env, identity.companyId, year, 12);
      const settings = await getSettings(env, identity.companyId);
      const orders = await listOrders(env, identity.companyId, 10);
      const events = await listEvents(env, identity.companyId, 10);
      const plan = await getCompanyPlan(env, identity.companyId);
      const used = await companyMeter(env, identity.companyId).getUsage(monthKey());
      return text("Dashboard ready.", {
        summary: {
          ...summary,
          targetCents: settings.salesTargetCents,
          hitTarget: summary.totalCents >= settings.salesTargetCents,
        },
        orders,
        events,
        plan: plan.plan,
        used,
        limit: plan.limit,
      }, "dashboard");
    },
  );

  // Semantic search tools (Step 8)
  tool(
    "ingest_documents",
    {
      title: "Ingest documents",
      description: "Ingest documents into the vector knowledge base. Files are chunked, embedded, and stored in pgvector for semantic search. Supports text files, PDFs, CSVs, and more.",
      inputSchema: z.object({
        path: z.string().min(1),
        recursive: z.boolean().optional().default(true),
      }),
    },
    5, // Higher units for embedding-intensive operation
    async (input: { path: string; recursive?: boolean }) => {
      const result = await toolIngestDocuments(env, identity, input);
      if (!result.ok) {
        return failure(result.output);
      }
      return text(result.output, result.data);
    },
  );

  tool(
    "semantic_search",
    {
      title: "Semantic search",
      description: "Search the vector knowledge base using natural language. Returns relevant document chunks ranked by semantic similarity. Use this to find information in previously ingested documents.",
      inputSchema: z.object({
        query: z.string().min(1),
        limit: z.number().int().min(1).max(20).optional().default(5),
        minScore: z.number().min(0).max(1).optional().default(0.7),
      }),
    },
    2, // Moderate units for search operation
    async (input: { query: string; limit?: number; minScore?: number }) => {
      const result = await toolSemanticSearch(env, identity, input);
      if (!result.ok) {
        return failure(result.output);
      }
      return text(result.output, result.data);
    },
  );

  tool(
    "list_knowledge_documents",
    {
      title: "List knowledge documents",
      description: "List all documents in the company's vector knowledge base, showing what has been ingested and is available for semantic search.",
      inputSchema: z.object({}),
    },
    1, // Low units for simple list operation
    async () => {
      const result = await toolListKnowledgeDocuments(env, identity, {});
      if (!result.ok) {
        return failure(result.output);
      }
      return text(result.output, result.data);
    },
  );

  return mcp;
}
