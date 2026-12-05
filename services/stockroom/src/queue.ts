import {
  createOrder,
  recordImportRow,
  refreshImportProgress,
} from "./db";
import { emitImportEvent } from "./lib/events";
import { signWebhook } from "./lib/webhook";
import type {
  AppEnv,
  BusinessEvent,
  EventMessage,
  ImportMessage,
  ImportRow,
} from "./types";

async function processImportRow(
  env: AppEnv,
  message: ImportMessage,
  row: ImportRow,
): Promise<void> {
  if (row.error) {
    await recordImportRow(env, message.importId, row.rowNumber, "failed", row.error);
    return;
  }
  await createOrder(env, {
    companyId: message.companyId,
    userId: message.userId,
    customer: row.customer,
    totalCents: row.totalCents,
    currency: row.currency,
    note: row.note,
    createdAt: row.createdAt,
    importId: message.importId,
    importRow: row.rowNumber,
  });
  await recordImportRow(env, message.importId, row.rowNumber, "done");
}

async function handleImportBatch(
  batch: MessageBatch<ImportMessage>,
  env: AppEnv,
): Promise<void> {
  for (const message of batch.messages) {
    const body = message.body;
    if (!body?.importId || !Array.isArray(body.rows)) {
      throw new Error("Invalid import queue message");
    }
    for (const row of body.rows) {
      await processImportRow(env, body, row);
    }
    const progress = await refreshImportProgress(env, body.importId);
    if (progress.status === "complete" || progress.status === "refused") {
      await emitImportEvent(
        env,
        body.companyId,
        body.importId,
        progress.done,
        progress.failed,
      );
    }
  }
}

async function deliverWebhook(
  subscription: { id: string; url: string; secret?: string },
  event: BusinessEvent,
): Promise<void> {
  const target = new URL(subscription.url);
  if (target.protocol !== "https:") {
    throw new Error("Webhook subscriptions must use https");
  }
  const messageId = `msg_${crypto.randomUUID().replaceAll("-", "")}`;
  const timestamp = Math.floor(Date.now() / 1000);
  const body = JSON.stringify({
    eventId: event.id,
    name: event.type,
    timestamp: event.createdAt,
    data: event.payload,
    cursor: event.id,
  });
  const headers: Record<string, string> = {
    "content-type": "application/json",
    "x-mcp-subscription-id": subscription.id,
    "webhook-id": messageId,
    "webhook-timestamp": String(timestamp),
  };
  if (subscription.secret) {
    headers["webhook-signature"] = await signWebhook({
      secret: subscription.secret,
      id: messageId,
      timestamp,
      body,
    });
  }
  const response = await fetch(target, { method: "POST", headers, body });
  if (!response.ok && response.status !== 410) {
    throw new Error(`Webhook delivery failed with ${response.status}`);
  }
}

export async function deliverEvent(
  env: AppEnv,
  event: BusinessEvent,
): Promise<void> {
  const meter = env.COMPANY_METER.get(
    env.COMPANY_METER.idFromName(event.companyId),
  );
  const subscribers = await meter.listSubscribers();
  const results = await Promise.allSettled(
    subscribers.map(async (userId) => {
      const user = env.USER_STATE.get(
        env.USER_STATE.idFromName(`${event.companyId}:${userId}`),
      );
      const subscriptions = await user.listSubscriptions();
      await Promise.all(
        subscriptions
          .filter(
            (subscription) =>
              subscription.mode === "webhook" &&
              (subscription.type === "all" || subscription.type === event.type),
          )
          .map((subscription) => deliverWebhook(subscription, event)),
      );
    }),
  );
  for (const result of results) {
    if (result.status === "rejected") {
      console.warn("stockroom webhook delivery failed", result.reason);
    }
  }
}

async function handleEventBatch(
  batch: MessageBatch<EventMessage>,
  env: AppEnv,
): Promise<void> {
  for (const message of batch.messages) {
    const body = message.body;
    if (!body?.event?.id) {
      throw new Error("Invalid event queue message");
    }
    await deliverEvent(env, body.event);
  }
}

export async function handleQueue(
  batch: MessageBatch<unknown>,
  env: AppEnv,
): Promise<void> {
  if (batch.queue === "stockroom-events") {
    await handleEventBatch(batch as MessageBatch<EventMessage>, env);
    return;
  }
  await handleImportBatch(batch as MessageBatch<ImportMessage>, env);
}
