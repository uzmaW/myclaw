import { SELF } from "cloudflare:test";

export const BASE = "https://stockroom.test";

export interface Principal {
  company?: string;
  user?: string;
  role?: "owner" | "admin" | "member";
  token?: string;
}

let nextId = 1;

export function authHeaders(principal: Principal = {}): Record<string, string> {
  return {
    authorization: `Bearer ${principal.token ?? "test-token"}`,
    "x-dev-company": principal.company ?? "acme",
    "x-dev-user": principal.user ?? "alice",
    "x-dev-role": principal.role ?? "owner",
  };
}

export function internalHeaders(principal: Principal = {}): Record<string, string> {
  return {
    "x-stockroom-key": "internal-test-token",
    "x-stockroom-company": principal.company ?? "acme",
    "x-stockroom-user": principal.user ?? "alice",
    "x-stockroom-role": principal.role ?? "owner",
  };
}

async function parseResponse(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("text/event-stream")) {
    const body = await response.text();
    const frames = body
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trim())
      .filter(Boolean);
    for (const frame of frames.reverse()) {
      try {
        const parsed = JSON.parse(frame) as Record<string, unknown>;
        if ("result" in parsed || "error" in parsed) return parsed;
      } catch {
        // Skip non-JSON frames.
      }
    }
    throw new Error(`No JSON-RPC frame in SSE response: ${body.slice(0, 300)}`);
  }
  const text = await response.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`Non-JSON response (${response.status}): ${text.slice(0, 300)}`);
  }
}

export async function mcp(
  method: string,
  params: Record<string, unknown>,
  principal: Principal = {},
): Promise<Record<string, unknown>> {
  const response = await SELF.fetch(`${BASE}/mcp`, {
    method: "POST",
    headers: {
      ...authHeaders(principal),
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
      "mcp-protocol-version": "2025-11-25",
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: nextId++,
      method,
      params,
    }),
  });
  return (await parseResponse(response)) as Record<string, unknown>;
}

export async function mcpFrames(
  method: string,
  params: Record<string, unknown>,
  principal: Principal = {},
): Promise<Array<Record<string, unknown>>> {
  const response = await SELF.fetch(`${BASE}/mcp`, {
    method: "POST",
    headers: {
      ...authHeaders(principal),
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
      "mcp-protocol-version": "2025-11-25",
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: nextId++,
      method,
      params,
    }),
  });
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream")) {
    const body = await response.text();
    throw new Error(`Expected SSE response, got ${contentType}: ${body.slice(0, 300)}`);
  }
  const body = await response.text();
  const frames = body
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim())
    .filter(Boolean);
  return frames.map((frame) => JSON.parse(frame) as Record<string, unknown>);
}

export async function mcpResult(
  method: string,
  params: Record<string, unknown>,
  principal: Principal = {},
): Promise<Record<string, unknown>> {
  const response = await mcp(method, params, principal);
  if ("error" in response) {
    throw new Error(JSON.stringify(response.error));
  }
  return response.result as Record<string, unknown>;
}

export async function callTool(
  name: string,
  args: Record<string, unknown> = {},
  principal: Principal = {},
): Promise<Record<string, unknown>> {
  return mcpResult("tools/call", { name, arguments: args }, principal);
}

export async function api(
  path: string,
  init: RequestInit = {},
  principal: Principal = {},
): Promise<Response> {
  return SELF.fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      ...internalHeaders(principal),
      ...(init.body ? { "content-type": "application/json" } : {}),
      ...(init.headers ?? {}),
    },
  });
}
