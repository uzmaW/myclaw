import {
  HttpError,
  errorResponse,
  requireInternal,
  requireRole,
} from "./auth";
import {
  checkoutCompany,
  createImport,
  createOrder,
  currentMember,
  getCompanyPlan,
  getImport,
  getReport,
  getSalesSummary,
  listEvents,
  listOrders,
  listReports,
  markCheckoutPaid,
  monthKey,
  nowIso,
  recordCheckout,
  recordStripeEvent,
  setCompanyPlan,
  stripeEventSeen,
  ensureCompanyMembership,
} from "./db";
import { emitOrderEvents } from "./lib/events";
import { parseCsvOrders } from "./lib/csv";
import { startReport } from "./mcp";
import type { AppEnv, Identity, PlanId } from "./types";

const IMPORT_CHUNK = 50;
const MAX_IMPORT_ROWS = 5_000;

function json(data: unknown, status = 200): Response {
  return Response.json(data, { status });
}

async function internalIdentity(
  request: Request,
  env: AppEnv,
): Promise<Identity> {
  const identity = requireInternal(request, env);
  const role = await currentMember(env, identity.companyId, identity.userId);
  if (!role) throw new HttpError(403, "Unknown company member");
  return { ...identity, role };
}

function hex(bytes: ArrayBuffer): string {
  return [...new Uint8Array(bytes)]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

async function stripeSignatureValid(
  body: string,
  header: string,
  secret: string,
): Promise<boolean> {
  const parts = header.split(",");
  const timestamp = parts
    .find((part) => part.startsWith("t="))
    ?.slice(2);
  const signatures = parts
    .filter((part) => part.startsWith("v1="))
    .map((part) => part.slice(3));
  if (!timestamp || signatures.length === 0) return false;
  const age = Math.abs(Math.floor(Date.now() / 1000) - Number(timestamp));
  if (!Number.isFinite(age) || age > 300) return false;
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const expected = hex(
    await crypto.subtle.sign(
      "HMAC",
      key,
      new TextEncoder().encode(`${timestamp}.${body}`),
    ),
  );
  return signatures.some((signature) => signature === expected);
}

async function handleStripeWebhook(
  request: Request,
  env: AppEnv,
): Promise<Response> {
  if (!env.STRIPE_WEBHOOK_SECRET) {
    return json({ error: "Billing is not configured" }, 503);
  }
  const body = await request.text();
  const signature = request.headers.get("stripe-signature") ?? "";
  if (!(await stripeSignatureValid(body, signature, env.STRIPE_WEBHOOK_SECRET))) {
    return json({ error: "Invalid signature" }, 400);
  }
  const event = JSON.parse(body) as {
    id: string;
    type: string;
    data: { object: Record<string, unknown> };
  };
  if (await stripeEventSeen(env, event.id)) {
    return json({ received: true, duplicate: true });
  }
  if (event.type === "checkout.session.completed") {
    const sessionId = String(event.data.object.id ?? "");
    const checkout = await checkoutCompany(env, sessionId);
    if (checkout) {
      await setCompanyPlan(env, checkout.companyId, checkout.planId);
      await markCheckoutPaid(env, sessionId);
    }
  }
  await recordStripeEvent(env, event.id);
  return json({ received: true });
}

export async function handleRest(
  request: Request,
  env: AppEnv,
): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname;

  if (path === "/api/health") {
    return json({ ok: true, service: "stockroom-sales", now: nowIso() });
  }
  if (path === "/api/stripe/webhook" && request.method === "POST") {
    try {
      return await handleStripeWebhook(request, env);
    } catch (error) {
      console.error("stripe webhook failed", error);
      return json({ error: "Webhook failed" }, 400);
    }
  }

  try {
    const identity = await internalIdentity(request, env);

    if (path === "/api/summary" && request.method === "GET") {
      const year = Number(url.searchParams.get("year") ?? new Date().getUTCFullYear());
      const months = Number(url.searchParams.get("months") ?? 12);
      const summary = await getSalesSummary(env, identity.companyId, year, months);
      return json({ summary });
    }

    if (path === "/api/orders" && request.method === "GET") {
      const limit = Number(url.searchParams.get("limit") ?? 20);
      return json({ orders: await listOrders(env, identity.companyId, limit) });
    }

    if (path === "/api/orders" && request.method === "POST") {
      const body = (await request.json()) as {
        customer?: string;
        totalCents?: number;
        currency?: string;
        note?: string;
      };
      if (!body.customer || typeof body.totalCents !== "number" || body.totalCents < 0) {
        return json({ error: "customer and non-negative totalCents are required" }, 400);
      }
      const order = await createOrder(env, {
        companyId: identity.companyId,
        userId: identity.userId,
        customer: body.customer,
        totalCents: body.totalCents,
        currency: body.currency ?? "USD",
        note: body.note ?? "",
      });
      await emitOrderEvents(env, identity, {
        id: order.id,
        customer: order.customer,
        totalCents: order.totalCents,
        currency: body.currency ?? "USD",
      });
      return json({ order }, 201);
    }

    if (path === "/api/imports" && request.method === "POST") {
      const body = (await request.json()) as { csv?: string };
      if (!body.csv) return json({ error: "csv is required" }, 400);
      const rows = parseCsvOrders(body.csv);
      if (rows.length === 0) return json({ error: "CSV has no data rows" }, 400);
      if (rows.length > MAX_IMPORT_ROWS) {
        return json({ error: `Import at most ${MAX_IMPORT_ROWS} rows` }, 400);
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
      return json({ importId, totalRows: rows.length, status: "processing" }, 202);
    }

    const importMatch = /^\/api\/imports\/([^/]+)$/.exec(path);
    if (importMatch && request.method === "GET") {
      const record = await getImport(env, identity.companyId, importMatch[1]);
      if (!record) return json({ error: "Import not found" }, 404);
      return json({ import: record });
    }

    if (path === "/api/reports" && request.method === "POST") {
      const body = (await request.json()) as { year?: number; months?: number };
      const report = await startReport(
        env,
        identity,
        body.year ?? new Date().getUTCFullYear(),
        body.months ?? 12,
      );
      return json({ report }, 202);
    }

    if (path === "/api/reports" && request.method === "GET") {
      return json({ reports: await listReports(env, identity.companyId) });
    }

    const reportMatch = /^\/api\/reports\/([^/]+)$/.exec(path);
    if (reportMatch && request.method === "GET") {
      const report = await getReport(env, identity.companyId, reportMatch[1]);
      if (!report) return json({ error: "Report not found" }, 404);
      return json({ report });
    }

    const approveMatch = /^\/api\/reports\/([^/]+)\/approve$/.exec(path);
    if (approveMatch && request.method === "POST") {
      const member = await ensureCompanyMembership(env, identity);
      requireRole({ ...identity, role: member }, ["owner", "admin"]);
      const body = (await request.json()) as { approved?: boolean };
      const report = await getReport(env, identity.companyId, approveMatch[1]);
      if (!report) return json({ error: "Report not found" }, 404);
      const instance = await env.REPORTS.get(report.runId);
      await instance.sendEvent({
        type: "manager-approval",
        payload: { approved: body.approved !== false, approvedBy: identity.userId },
      });
      return json({ runId: report.runId, approved: body.approved !== false });
    }

    if (path === "/api/events" && request.method === "GET") {
      const limit = Number(url.searchParams.get("limit") ?? 20);
      return json({ events: await listEvents(env, identity.companyId, limit) });
    }

    if (path === "/api/metrics" && request.method === "GET") {
      const month = monthKey();
      const [orderCount, importCount, reportCount, eventCount, failedAuditCount] =
        await Promise.all([
          env.DB.prepare("SELECT COUNT(*) AS count FROM orders WHERE company_id = ?")
            .bind(identity.companyId)
            .first<{ count: number }>(),
          env.DB.prepare("SELECT COUNT(*) AS count FROM imports WHERE company_id = ?")
            .bind(identity.companyId)
            .first<{ count: number }>(),
          env.DB.prepare("SELECT COUNT(*) AS count FROM reports WHERE company_id = ?")
            .bind(identity.companyId)
            .first<{ count: number }>(),
          env.DB.prepare("SELECT COUNT(*) AS count FROM events WHERE company_id = ?")
            .bind(identity.companyId)
            .first<{ count: number }>(),
          env.DB.prepare(
            "SELECT COUNT(*) AS count FROM audit_log WHERE company_id = ? AND ok = 0",
          )
            .bind(identity.companyId)
            .first<{ count: number }>(),
        ]);
      const plan = await getCompanyPlan(env, identity.companyId);
      const meter = env.COMPANY_METER.get(
        env.COMPANY_METER.idFromName(identity.companyId),
      );
      const used = await meter.getUsage(month);
      return json({
        month,
        plan,
        usage: { used, limit: plan.limit, remaining: Math.max(0, plan.limit - used) },
        counts: {
          orders: orderCount?.count ?? 0,
          imports: importCount?.count ?? 0,
          reports: reportCount?.count ?? 0,
          events: eventCount?.count ?? 0,
          failedToolCalls: failedAuditCount?.count ?? 0,
        },
      });
    }

    if (path === "/api/plan" && request.method === "GET") {
      const plan = await getCompanyPlan(env, identity.companyId);
      const meter = env.COMPANY_METER.get(
        env.COMPANY_METER.idFromName(identity.companyId),
      );
      const used = await meter.getUsage(monthKey());
      return json({ ...plan, used, remaining: Math.max(0, plan.limit - used) });
    }

    if (path === "/api/checkout" && request.method === "POST") {
      const body = (await request.json()) as { plan?: PlanId };
      if (body.plan !== "pro" && body.plan !== "team") {
        return json({ error: "plan must be pro or team" }, 400);
      }
      const member = await ensureCompanyMembership(env, identity);
      requireRole({ ...identity, role: member }, ["owner"]);
      const stripeSecret = env.STRIPE_SECRET_KEY ?? env.STRIPE_SECRET;
      if (!stripeSecret) {
        if (env.DEV_TOKEN) {
          await setCompanyPlan(env, identity.companyId, body.plan);
          return json({ plan: body.plan, local: true });
        }
        return json({ error: "Billing is not configured" }, 503);
      }
      const price = body.plan === "pro" ? env.STRIPE_PRICE_PRO : env.STRIPE_PRICE_TEAM;
      if (!price) return json({ error: "Stripe price is not configured" }, 503);
      const checkoutBaseUrl = env.CHECKOUT_BASE_URL ?? "https://example.com";
      if (!checkoutBaseUrl.startsWith("https://")) {
        return json({ error: "CHECKOUT_BASE_URL must use HTTPS" }, 503);
      }
      const form = new URLSearchParams();
      form.set("mode", "subscription");
      form.set("line_items[0][price]", price);
      form.set("line_items[0][quantity]", "1");
      form.set("success_url", `${checkoutBaseUrl}/success`);
      form.set("cancel_url", `${checkoutBaseUrl}/cancel`);
      form.set("client_reference_id", identity.companyId);
      form.set("metadata[company_id]", identity.companyId);
      form.set("metadata[plan_id]", body.plan);
      const response = await fetch("https://api.stripe.com/v1/checkout/sessions", {
        method: "POST",
        headers: {
          authorization: `Bearer ${stripeSecret}`,
          "content-type": "application/x-www-form-urlencoded",
        },
        body: form,
      });
      if (!response.ok) return json({ error: "Stripe checkout failed" }, 502);
      const session = (await response.json()) as { id: string; url: string };
      await recordCheckout(env, identity.companyId, session.id, body.plan);
      return json({ plan: body.plan, checkoutId: session.id, url: session.url });
    }

    return json({ error: "Not found" }, 404);
  } catch (error) {
    return errorResponse(error);
  }
}
