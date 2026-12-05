import { DurableObject } from "cloudflare:workers";
import type { AppEnv, Draft } from "./types";

export interface RateLimitResult {
  allowed: boolean;
  limit: number;
  remaining: number;
  resetAt: number;
  retryAfterMs: number;
}

export interface Subscription {
  id: string;
  type: string;
  url: string;
  mode: "webhook" | "poll" | "push";
  secret?: string;
}

export interface UsageResult {
  allowed: boolean;
  used: number;
  limit: number;
  remaining: number;
}

export class UserState extends DurableObject<AppEnv> {
  constructor(ctx: DurableObjectState, env: AppEnv) {
    super(ctx, env);
    ctx.storage.sql.exec(`
      CREATE TABLE IF NOT EXISTS draft (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        data TEXT NOT NULL,
        updated_at TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS rate (
        tool TEXT PRIMARY KEY,
        window_start INTEGER NOT NULL,
        count INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS subscriptions (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        url TEXT NOT NULL,
        mode TEXT NOT NULL,
        secret TEXT
      );
    `);
  }

  async getDraft(): Promise<Draft | null> {
    const rows = [
      ...this.ctx.storage.sql.exec<{ data: string }>(
        "SELECT data FROM draft WHERE id = 1",
      ),
    ];
    return rows[0] ? (JSON.parse(rows[0].data) as Draft) : null;
  }

  async saveDraft(draft: Draft): Promise<Draft> {
    this.ctx.storage.sql.exec(
      `INSERT INTO draft (id, data, updated_at) VALUES (1, ?, ?)
       ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at`,
      JSON.stringify(draft),
      draft.updatedAt,
    );
    return draft;
  }

  async clearDraft(): Promise<void> {
    this.ctx.storage.sql.exec("DELETE FROM draft WHERE id = 1");
  }

  async checkRateLimit(input: {
    tool: string;
    limit: number;
    windowMs: number;
  }): Promise<RateLimitResult> {
    const now = Date.now();
    const rows = [
      ...this.ctx.storage.sql.exec<{ window_start: number; count: number }>(
        "SELECT window_start, count FROM rate WHERE tool = ?",
        input.tool,
      ),
    ];
    const current = rows[0];
    if (!current || now - current.window_start >= input.windowMs) {
      this.ctx.storage.sql.exec(
        `INSERT INTO rate (tool, window_start, count) VALUES (?, ?, 1)
         ON CONFLICT(tool) DO UPDATE SET window_start = excluded.window_start, count = 1`,
        input.tool,
        now,
      );
      return {
        allowed: true,
        limit: input.limit,
        remaining: input.limit - 1,
        resetAt: now + input.windowMs,
        retryAfterMs: 0,
      };
    }
    if (current.count >= input.limit) {
      const resetAt = current.window_start + input.windowMs;
      return {
        allowed: false,
        limit: input.limit,
        remaining: 0,
        resetAt,
        retryAfterMs: Math.max(0, resetAt - now),
      };
    }
    this.ctx.storage.sql.exec(
      "UPDATE rate SET count = count + 1 WHERE tool = ?",
      input.tool,
    );
    return {
      allowed: true,
      limit: input.limit,
      remaining: input.limit - current.count - 1,
      resetAt: current.window_start + input.windowMs,
      retryAfterMs: 0,
    };
  }

  async addSubscription(subscription: Subscription): Promise<Subscription[]> {
    this.ctx.storage.sql.exec(
      `INSERT INTO subscriptions (id, type, url, mode, secret) VALUES (?, ?, ?, ?, ?)
       ON CONFLICT(id) DO UPDATE SET type = excluded.type, url = excluded.url, mode = excluded.mode, secret = excluded.secret`,
      subscription.id,
      subscription.type,
      subscription.url,
      subscription.mode,
      subscription.secret ?? null,
    );
    return this.listSubscriptions();
  }

  async removeSubscription(id: string): Promise<Subscription[]> {
    this.ctx.storage.sql.exec("DELETE FROM subscriptions WHERE id = ?", id);
    return this.listSubscriptions();
  }

  async listSubscriptions(): Promise<Subscription[]> {
    return [
      ...this.ctx.storage.sql.exec<{
        id: string;
        type: string;
        url: string;
        mode: Subscription["mode"];
        secret: string | null;
      }>("SELECT id, type, url, mode, secret FROM subscriptions ORDER BY id"),
    ].map((row) => ({
      id: row.id,
      type: row.type,
      url: row.url,
      mode: row.mode,
      ...(row.secret ? { secret: row.secret } : {}),
    }));
  }
}

export class CompanyMeter extends DurableObject<AppEnv> {
  constructor(ctx: DurableObjectState, env: AppEnv) {
    super(ctx, env);
    ctx.storage.sql.exec(`
      CREATE TABLE IF NOT EXISTS usage (
        month TEXT PRIMARY KEY,
        used INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS subscribers (
        user_id TEXT PRIMARY KEY
      );
    `);
  }

  async consume(input: {
    month: string;
    limit: number;
    units?: number;
  }): Promise<UsageResult> {
    const units = Math.max(1, input.units ?? 1);
    const rows = [
      ...this.ctx.storage.sql.exec<{ used: number }>(
        "SELECT used FROM usage WHERE month = ?",
        input.month,
      ),
    ];
    const used = rows[0]?.used ?? 0;
    if (used + units > input.limit) {
      return {
        allowed: false,
        used,
        limit: input.limit,
        remaining: Math.max(0, input.limit - used),
      };
    }
    this.ctx.storage.sql.exec(
      `INSERT INTO usage (month, used) VALUES (?, ?)
       ON CONFLICT(month) DO UPDATE SET used = used + excluded.used`,
      input.month,
      units,
    );
    return {
      allowed: true,
      used: used + units,
      limit: input.limit,
      remaining: Math.max(0, input.limit - used - units),
    };
  }

  async getUsage(month: string): Promise<number> {
    const rows = [
      ...this.ctx.storage.sql.exec<{ used: number }>(
        "SELECT used FROM usage WHERE month = ?",
        month,
      ),
    ];
    return rows[0]?.used ?? 0;
  }

  async registerSubscriber(userId: string): Promise<void> {
    this.ctx.storage.sql.exec(
      "INSERT OR IGNORE INTO subscribers (user_id) VALUES (?)",
      userId,
    );
  }

  async unregisterSubscriber(userId: string): Promise<void> {
    this.ctx.storage.sql.exec(
      "DELETE FROM subscribers WHERE user_id = ?",
      userId,
    );
  }

  async listSubscribers(): Promise<string[]> {
    return [
      ...this.ctx.storage.sql.exec<{ user_id: string }>(
        "SELECT user_id FROM subscribers ORDER BY user_id",
      ),
    ].map((row) => row.user_id);
  }

  async reset(): Promise<void> {
    this.ctx.storage.sql.exec("DELETE FROM usage; DELETE FROM subscribers;");
  }
}
