import { getCompanyPlan, insertEvent, monthKey } from "../db";
import type { AppEnv, BusinessEvent, Identity } from "../types";

export async function emitEvent(
  env: AppEnv,
  input: {
    companyId: string;
    type: BusinessEvent["type"];
    payload: Record<string, unknown>;
    dedupeKey: string;
  },
): Promise<{ event: BusinessEvent; created: boolean }> {
  const result = await insertEvent(env, input);
  if (result.created) {
    await env.EVENTS.send({ companyId: input.companyId, event: result.event });
  }
  return result;
}

export async function emitOrderEvents(
  env: AppEnv,
  identity: Identity,
  order: { id: string; customer: string; totalCents: number; currency: string },
): Promise<void> {
  await emitEvent(env, {
    companyId: identity.companyId,
    type: "order.created",
    dedupeKey: `order.created:${order.id}`,
    payload: {
      orderId: order.id,
      customer: order.customer,
      totalCents: order.totalCents,
      currency: order.currency,
    },
  });

  const month = monthKey();
  const summary = await env.DB.prepare(
    `SELECT COALESCE(SUM(total_cents), 0) AS total
     FROM orders WHERE company_id = ? AND substr(created_at, 1, 7) = ?`,
  )
    .bind(identity.companyId, month)
    .first<{ total: number }>();
  const settings = await env.DB.prepare(
    "SELECT monthly_threshold_cents FROM company_settings WHERE company_id = ?",
  )
    .bind(identity.companyId)
    .first<{ monthly_threshold_cents: number }>();
  const threshold = settings?.monthly_threshold_cents ?? 1_000_000;
  if ((summary?.total ?? 0) >= threshold) {
    await emitEvent(env, {
      companyId: identity.companyId,
      type: "sales.threshold_reached",
      dedupeKey: `sales.threshold_reached:${month}`,
      payload: { month, totalCents: summary?.total ?? 0, thresholdCents: threshold },
    });
  }
}

export async function emitImportEvent(
  env: AppEnv,
  companyId: string,
  importId: string,
  done: number,
  failed: number,
): Promise<void> {
  await emitEvent(env, {
    companyId,
    type: "orders.imported",
    dedupeKey: `orders.imported:${importId}`,
    payload: { importId, done, failed },
  });
}

export async function planLimit(
  env: AppEnv,
  companyId: string,
): Promise<{ plan: string; limit: number }> {
  const plan = await getCompanyPlan(env, companyId);
  return { plan: plan.plan, limit: plan.limit };
}
