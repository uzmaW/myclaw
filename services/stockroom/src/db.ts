import { HttpError } from "./auth";
import type {
  BusinessEvent,
  Identity,
  ImportMessage,
  PlanId,
  ReportRecord,
  Role,
  SalesSummary,
} from "./types";
import type { AppEnv } from "./types";

export const PLAN_ORDER: PlanId[] = ["free", "pro", "team"];

export function nowIso(): string {
  return new Date().toISOString();
}

export function monthKey(date = new Date()): string {
  return date.toISOString().slice(0, 7);
}

export async function ensureCompanyMembership(
  env: AppEnv,
  identity: Identity,
): Promise<Role> {
  const company = await env.DB.prepare(
    "SELECT id FROM companies WHERE id = ?",
  )
    .bind(identity.companyId)
    .first<{ id: string }>();

  if (!company) {
    const now = nowIso();
    await env.DB.batch([
      env.DB.prepare(
        "INSERT OR IGNORE INTO companies (id, name, plan, created_at) VALUES (?, ?, 'free', ?)",
      ).bind(identity.companyId, identity.companyId, now),
      env.DB.prepare(
        "INSERT OR IGNORE INTO company_settings (company_id, updated_at) VALUES (?, ?)",
      ).bind(identity.companyId, now),
      env.DB.prepare(
        "INSERT OR IGNORE INTO members (company_id, user_id, role) VALUES (?, ?, ?)",
      ).bind(identity.companyId, identity.userId, identity.role),
    ]);
  }

  const member = await env.DB.prepare(
    "SELECT role FROM members WHERE company_id = ? AND user_id = ?",
  )
    .bind(identity.companyId, identity.userId)
    .first<{ role: Role }>();

  if (!member) {
    throw new HttpError(403, "You are no longer a member of this company");
  }
  return member.role;
}

export async function upsertMember(
  env: AppEnv,
  companyId: string,
  userId: string,
  role: Role,
): Promise<void> {
  const now = nowIso();
  await env.DB.batch([
    env.DB.prepare(
      "INSERT OR IGNORE INTO companies (id, name, plan, created_at) VALUES (?, ?, 'free', ?)",
    ).bind(companyId, companyId, now),
    env.DB.prepare(
      "INSERT OR IGNORE INTO company_settings (company_id, updated_at) VALUES (?, ?)",
    ).bind(companyId, now),
    env.DB.prepare(
      "INSERT INTO members (company_id, user_id, role) VALUES (?, ?, ?) ON CONFLICT(company_id, user_id) DO UPDATE SET role = excluded.role",
    ).bind(companyId, userId, role),
  ]);
}

export async function removeMember(
  env: AppEnv,
  companyId: string,
  userId: string,
): Promise<void> {
  await env.DB.prepare(
    "DELETE FROM members WHERE company_id = ? AND user_id = ?",
  )
    .bind(companyId, userId)
    .run();
}

export async function currentMember(
  env: AppEnv,
  companyId: string,
  userId: string,
): Promise<Role | null> {
  const row = await env.DB.prepare(
    "SELECT role FROM members WHERE company_id = ? AND user_id = ?",
  )
    .bind(companyId, userId)
    .first<{ role: Role }>();
  return row?.role ?? null;
}

export interface CompanySettings {
  salesTargetCents: number;
  monthlyThresholdCents: number;
  productTerms: string;
  signoffSteps: string;
  version: number;
  updatedAt: string;
}

export async function getSettings(
  env: AppEnv,
  companyId: string,
): Promise<CompanySettings> {
  let row = await env.DB.prepare(
    "SELECT sales_target_cents, monthly_threshold_cents, product_terms, signoff_steps, version, updated_at FROM company_settings WHERE company_id = ?",
  )
    .bind(companyId)
    .first<{
      sales_target_cents: number;
      monthly_threshold_cents: number;
      product_terms: string;
      signoff_steps: string;
      version: number;
      updated_at: string;
    }>();

  if (!row) {
    const now = nowIso();
    await env.DB.prepare(
      "INSERT OR IGNORE INTO company_settings (company_id, updated_at) VALUES (?, ?)",
    )
      .bind(companyId, now)
      .run();
    row = {
      sales_target_cents: 10_000_000,
      monthly_threshold_cents: 1_000_000,
      product_terms: "",
      signoff_steps: "",
      version: 1,
      updated_at: now,
    };
  }

  return {
    salesTargetCents: row.sales_target_cents,
    monthlyThresholdCents: row.monthly_threshold_cents,
    productTerms: row.product_terms,
    signoffSteps: row.signoff_steps,
    version: row.version,
    updatedAt: row.updated_at,
  };
}

export async function updateSettings(
  env: AppEnv,
  companyId: string,
  values: {
    salesTargetCents?: number;
    monthlyThresholdCents?: number;
    productTerms?: string;
    signoffSteps?: string;
  },
): Promise<CompanySettings> {
  const now = nowIso();
  const current = await getSettings(env, companyId);
  await env.DB.prepare(
    `UPDATE company_settings
     SET sales_target_cents = ?, monthly_threshold_cents = ?, product_terms = ?, signoff_steps = ?,
         version = version + 1, updated_at = ?
     WHERE company_id = ?`,
  )
    .bind(
      values.salesTargetCents ?? current.salesTargetCents,
      values.monthlyThresholdCents ?? current.monthlyThresholdCents,
      values.productTerms ?? current.productTerms,
      values.signoffSteps ?? current.signoffSteps,
      now,
      companyId,
    )
    .run();
  return getSettings(env, companyId);
}

export async function getCompanyPlan(
  env: AppEnv,
  companyId: string,
): Promise<{ plan: PlanId; limit: number; priceCents: number }> {
  const row = await env.DB.prepare(
    `SELECT c.plan, p.monthly_limit, p.price_cents
     FROM companies c JOIN plans p ON p.id = c.plan
     WHERE c.id = ?`,
  )
    .bind(companyId)
    .first<{ plan: PlanId; monthly_limit: number; price_cents: number }>();
  if (!row) {
    return { plan: "free", limit: 100, priceCents: 0 };
  }
  return { plan: row.plan, limit: row.monthly_limit, priceCents: row.price_cents };
}

export async function setCompanyPlan(
  env: AppEnv,
  companyId: string,
  plan: PlanId,
): Promise<void> {
  await env.DB.prepare("UPDATE companies SET plan = ? WHERE id = ?")
    .bind(plan, companyId)
    .run();
}

export async function createOrder(
  env: AppEnv,
  order: {
    id?: string;
    companyId: string;
    userId: string;
    customer: string;
    totalCents: number;
    currency?: string;
    note?: string;
    createdAt?: string;
    importId?: string;
    importRow?: number;
  },
): Promise<{ id: string; created: boolean; customer: string; totalCents: number }> {
  const id = order.id ?? crypto.randomUUID();
  const createdAt = order.createdAt ?? nowIso();
  const result = await env.DB.prepare(
    `INSERT OR IGNORE INTO orders
       (id, company_id, user_id, customer, total_cents, currency, note, created_at, import_id, import_row)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  )
    .bind(
      id,
      order.companyId,
      order.userId,
      order.customer,
      order.totalCents,
      order.currency ?? "USD",
      order.note ?? "",
      createdAt,
      order.importId ?? null,
      order.importRow ?? null,
    )
    .run();

  if (result.meta.changes === 0 && order.importId !== undefined && order.importRow !== undefined) {
    const existing = await env.DB.prepare(
      "SELECT id, customer, total_cents FROM orders WHERE company_id = ? AND import_id = ? AND import_row = ?",
    )
      .bind(order.companyId, order.importId, order.importRow)
      .first<{ id: string; customer: string; total_cents: number }>();
    if (existing) {
      return {
        id: existing.id,
        created: false,
        customer: existing.customer,
        totalCents: existing.total_cents,
      };
    }
  }

  return {
    id,
    created: result.meta.changes > 0,
    customer: order.customer,
    totalCents: order.totalCents,
  };
}

export async function getSalesSummary(
  env: AppEnv,
  companyId: string,
  year: number,
  months: number,
): Promise<SalesSummary> {
  const from = `${year}-01-01T00:00:00.000Z`;
  const to = new Date(Date.UTC(year + 1, 0, 1)).toISOString();
  const totals = await env.DB.prepare(
    `SELECT COALESCE(SUM(total_cents), 0) AS total, COUNT(*) AS count
     FROM orders WHERE company_id = ? AND created_at >= ? AND created_at < ?`,
  )
    .bind(companyId, from, to)
    .first<{ total: number; count: number }>();

  const byMonth = await env.DB.prepare(
    `SELECT substr(created_at, 1, 7) AS month, SUM(total_cents) AS total, COUNT(*) AS count
     FROM orders WHERE company_id = ? AND created_at >= ? AND created_at < ?
     GROUP BY month ORDER BY month`,
  )
    .bind(companyId, from, to)
    .all<{ month: string; total: number; count: number }>();

  const byCustomer = await env.DB.prepare(
    `SELECT customer, SUM(total_cents) AS total, COUNT(*) AS count
     FROM orders WHERE company_id = ? AND created_at >= ? AND created_at < ?
     GROUP BY customer ORDER BY total DESC LIMIT 20`,
  )
    .bind(companyId, from, to)
    .all<{ customer: string; total: number; count: number }>();

  return {
    year,
    months,
    totalCents: totals?.total ?? 0,
    orderCount: totals?.count ?? 0,
    byMonth: byMonth.results.map((row) => ({
      month: row.month,
      totalCents: row.total,
      orderCount: row.count,
    })),
    byCustomer: byCustomer.results.map((row) => ({
      customer: row.customer,
      totalCents: row.total,
      orderCount: row.count,
    })),
  };
}

export async function listOrders(
  env: AppEnv,
  companyId: string,
  limit = 20,
): Promise<Array<Record<string, unknown>>> {
  const { results } = await env.DB.prepare(
    `SELECT id, customer, total_cents, currency, note, created_at
     FROM orders WHERE company_id = ? ORDER BY created_at DESC, id DESC LIMIT ?`,
  )
    .bind(companyId, Math.max(1, Math.min(limit, 50)))
    .all();
  return results;
}

export async function recordAudit(
  env: AppEnv,
  identity: Identity,
  tool: string,
  ok: boolean,
  durationMs: number,
  errorType?: string,
): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO audit_log (id, company_id, user_id, tool, ok, duration_ms, error_type, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
  )
    .bind(
      crypto.randomUUID(),
      identity.companyId,
      identity.userId,
      tool,
      ok ? 1 : 0,
      Math.max(0, Math.round(durationMs)),
      errorType ?? null,
      nowIso(),
    )
    .run();
}

export async function insertEvent(
  env: AppEnv,
  event: Omit<BusinessEvent, "id" | "createdAt"> & {
    dedupeKey: string;
    id?: string;
    createdAt?: string;
  },
): Promise<{ event: BusinessEvent; created: boolean }> {
  const id = event.id ?? crypto.randomUUID();
  const createdAt = event.createdAt ?? nowIso();
  const result = await env.DB.prepare(
    `INSERT OR IGNORE INTO events (id, company_id, type, payload_json, dedupe_key, created_at)
     VALUES (?, ?, ?, ?, ?, ?)`,
  )
    .bind(
      id,
      event.companyId,
      event.type,
      JSON.stringify(event.payload),
      event.dedupeKey,
      createdAt,
    )
    .run();
  return {
    event: {
      id,
      companyId: event.companyId,
      type: event.type,
      payload: event.payload,
      createdAt,
    },
    created: result.meta.changes > 0,
  };
}

export async function listEvents(
  env: AppEnv,
  companyId: string,
  limit = 20,
): Promise<BusinessEvent[]> {
  const { results } = await env.DB.prepare(
    `SELECT id, company_id, type, payload_json, created_at
     FROM events WHERE company_id = ? ORDER BY created_at DESC, id DESC LIMIT ?`,
  )
    .bind(companyId, Math.max(1, Math.min(limit, 50)))
    .all<{
      id: string;
      company_id: string;
      type: BusinessEvent["type"];
      payload_json: string;
      created_at: string;
    }>();
  return results.map((row) => ({
    id: row.id,
    companyId: row.company_id,
    type: row.type,
    payload: JSON.parse(row.payload_json) as Record<string, unknown>,
    createdAt: row.created_at,
  }));
}

export async function createImport(
  env: AppEnv,
  identity: Identity,
  totalRows: number,
): Promise<string> {
  const id = crypto.randomUUID();
  const now = nowIso();
  await env.DB.prepare(
    `INSERT INTO imports
       (id, company_id, user_id, status, total_rows, done_rows, failed_rows, created_at, updated_at)
     VALUES (?, ?, ?, 'processing', ?, 0, 0, ?, ?)`,
  )
    .bind(id, identity.companyId, identity.userId, totalRows, now, now)
    .run();
  return id;
}

export async function updateImportProgress(
  env: AppEnv,
  importId: string,
  done: number,
  failed: number,
  status: "processing" | "complete" | "refused" | "failed",
  reason?: string,
): Promise<void> {
  await env.DB.prepare(
    `UPDATE imports SET done_rows = done_rows + ?, failed_rows = failed_rows + ?,
       status = ?, reason = COALESCE(?, reason), updated_at = ?
     WHERE id = ?`,
  )
    .bind(done, failed, status, reason ?? null, nowIso(), importId)
    .run();
}

export async function finishImport(
  env: AppEnv,
  importId: string,
  status: "complete" | "refused" | "failed",
  reason?: string,
): Promise<void> {
  await env.DB.prepare(
    "UPDATE imports SET status = ?, reason = ?, updated_at = ? WHERE id = ?",
  )
    .bind(status, reason ?? null, nowIso(), importId)
    .run();
}

export async function getImport(
  env: AppEnv,
  companyId: string,
  importId: string,
): Promise<Record<string, unknown> | null> {
  const row = await env.DB.prepare(
    `SELECT id, status, total_rows, done_rows, failed_rows, reason, created_at, updated_at
     FROM imports WHERE id = ? AND company_id = ?`,
  )
    .bind(importId, companyId)
    .first<Record<string, unknown>>();
  if (!row) return null;
  const failures = await env.DB.prepare(
    `SELECT row_number, reason FROM import_rows
     WHERE import_id = ? AND status = 'failed' ORDER BY row_number LIMIT 10`,
  )
    .bind(importId)
    .all<{ row_number: number; reason: string }>();
  return { ...row, failures: failures.results };
}

export async function recordImportRow(
  env: AppEnv,
  importId: string,
  rowNumber: number,
  status: "done" | "failed",
  reason?: string,
): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO import_rows (import_id, row_number, status, reason)
     VALUES (?, ?, ?, ?)
     ON CONFLICT(import_id, row_number) DO UPDATE SET status = excluded.status, reason = excluded.reason`,
  )
    .bind(importId, rowNumber, status, reason ?? null)
    .run();
}

export async function createReport(
  env: AppEnv,
  runId: string,
  companyId: string,
  userId: string,
): Promise<void> {
  const now = nowIso();
  await env.DB.prepare(
    `INSERT INTO reports (run_id, company_id, user_id, status, step, created_at, updated_at)
     VALUES (?, ?, ?, 'working', 'queued', ?, ?)`,
  )
    .bind(runId, companyId, userId, now, now)
    .run();
}

export async function updateReport(
  env: AppEnv,
  runId: string,
  fields: {
    status?: ReportRecord["status"];
    step?: string;
    summary?: SalesSummary;
    error?: string;
  },
): Promise<void> {
  await env.DB.prepare(
    `UPDATE reports SET
       status = COALESCE(?, status),
       step = COALESCE(?, step),
       summary_json = COALESCE(?, summary_json),
       error = COALESCE(?, error),
       updated_at = ?
     WHERE run_id = ?`,
  )
    .bind(
      fields.status ?? null,
      fields.step ?? null,
      fields.summary ? JSON.stringify(fields.summary) : null,
      fields.error ?? null,
      nowIso(),
      runId,
    )
    .run();
}

export async function getReport(
  env: AppEnv,
  companyId: string,
  runId: string,
): Promise<ReportRecord | null> {
  const row = await env.DB.prepare(
    `SELECT run_id, company_id, user_id, status, step, summary_json, error, created_at, updated_at
     FROM reports WHERE run_id = ? AND company_id = ?`,
  )
    .bind(runId, companyId)
    .first<{
      run_id: string;
      company_id: string;
      user_id: string;
      status: ReportRecord["status"];
      step: string | null;
      summary_json: string | null;
      error: string | null;
      created_at: string;
      updated_at: string;
    }>();
  if (!row) return null;
  return {
    runId: row.run_id,
    companyId: row.company_id,
    userId: row.user_id,
    status: row.status,
    step: row.step,
    summary: row.summary_json ? (JSON.parse(row.summary_json) as SalesSummary) : null,
    error: row.error,
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  };
}

export async function listReports(
  env: AppEnv,
  companyId: string,
  limit = 20,
): Promise<ReportRecord[]> {
  const { results } = await env.DB.prepare(
    `SELECT run_id, company_id, user_id, status, step, summary_json, error, created_at, updated_at
     FROM reports WHERE company_id = ? ORDER BY created_at DESC, run_id DESC LIMIT ?`,
  )
    .bind(companyId, Math.max(1, Math.min(limit, 50)))
    .all<{
      run_id: string;
      company_id: string;
      user_id: string;
      status: ReportRecord["status"];
      step: string | null;
      summary_json: string | null;
      error: string | null;
      created_at: string;
      updated_at: string;
    }>();
  return results.map((row) => ({
    runId: row.run_id,
    companyId: row.company_id,
    userId: row.user_id,
    status: row.status,
    step: row.step,
    summary: row.summary_json ? (JSON.parse(row.summary_json) as SalesSummary) : null,
    error: row.error,
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  }));
}

export async function recordCheckout(
  env: AppEnv,
  companyId: string,
  stripeSessionId: string,
  planId: PlanId,
): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO checkout_sessions (id, company_id, stripe_session_id, plan_id, status, created_at)
     VALUES (?, ?, ?, ?, 'open', ?)`,
  )
    .bind(crypto.randomUUID(), companyId, stripeSessionId, planId, nowIso())
    .run();
}

export async function checkoutCompany(
  env: AppEnv,
  stripeSessionId: string,
): Promise<{ companyId: string; planId: PlanId; status: string } | null> {
  return env.DB.prepare(
    `SELECT company_id AS companyId, plan_id AS planId, status
     FROM checkout_sessions WHERE stripe_session_id = ?`,
  )
    .bind(stripeSessionId)
    .first<{ companyId: string; planId: PlanId; status: string }>();
}

export async function markCheckoutPaid(
  env: AppEnv,
  stripeSessionId: string,
): Promise<void> {
  await env.DB.prepare(
    "UPDATE checkout_sessions SET status = 'paid' WHERE stripe_session_id = ?",
  )
    .bind(stripeSessionId)
    .run();
}

export async function stripeEventSeen(env: AppEnv, eventId: string): Promise<boolean> {
  const row = await env.DB.prepare("SELECT id FROM stripe_events WHERE id = ?")
    .bind(eventId)
    .first<{ id: string }>();
  return Boolean(row);
}

export async function recordStripeEvent(env: AppEnv, eventId: string): Promise<void> {
  await env.DB.prepare(
    "INSERT OR IGNORE INTO stripe_events (id, applied_at) VALUES (?, ?)",
  )
    .bind(eventId, nowIso())
    .run();
}

export async function refreshImportProgress(
  env: AppEnv,
  importId: string,
): Promise<{ status: "processing" | "complete" | "refused" | "failed"; done: number; failed: number; total: number }> {
  const totalRow = await env.DB.prepare(
    "SELECT total_rows FROM imports WHERE id = ?",
  )
    .bind(importId)
    .first<{ total_rows: number }>();
  const doneRow = await env.DB.prepare(
    "SELECT COUNT(*) AS count FROM orders WHERE import_id = ?",
  )
    .bind(importId)
    .first<{ count: number }>();
  const failedRow = await env.DB.prepare(
    "SELECT COUNT(*) AS count FROM import_rows WHERE import_id = ? AND status = 'failed'",
  )
    .bind(importId)
    .first<{ count: number }>();

  const total = totalRow?.total_rows ?? 0;
  const done = doneRow?.count ?? 0;
  const failed = failedRow?.count ?? 0;
  let status: "processing" | "complete" | "refused" = "processing";
  if (done + failed >= total && total > 0) {
    status = done === 0 && failed > 0 ? "refused" : "complete";
  }
  await env.DB.prepare(
    "UPDATE imports SET done_rows = ?, failed_rows = ?, status = ?, updated_at = ? WHERE id = ?",
  )
    .bind(done, failed, status, nowIso(), importId)
    .run();
  return { status, done, failed, total };
}
