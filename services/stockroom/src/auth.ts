import { ensureCompanyMembership } from "./db";
import type { AppEnv, Identity, Role } from "./types";

export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function role(value: unknown): Role {
  return value === "owner" || value === "admin" ? value : "member";
}

function constantTimeEqual(left: string, right: string): boolean {
  if (left.length !== right.length) return false;
  let mismatch = 0;
  for (let index = 0; index < left.length; index += 1) {
    mismatch |= left.charCodeAt(index) ^ right.charCodeAt(index);
  }
  return mismatch === 0;
}

function bearerToken(request: Request): string | null {
  const header = request.headers.get("authorization") ?? "";
  const match = /^Bearer\s+(.+)$/i.exec(header);
  return match?.[1]?.trim() || null;
}

function devIdentity(request: Request): Identity {
  const userId = request.headers.get("x-dev-user") ?? "dev-user";
  const companyId = request.headers.get("x-dev-company") ?? "dev-company";
  return {
    userId,
    companyId,
    role: role(request.headers.get("x-dev-role") ?? "owner"),
    scopes: ["openid", "profile", "email", "offline_access", "mcp:tools"],
    clientId: "dev-client",
    email: `${userId}@example.test`,
  };
}

async function remoteIdentity(
  env: AppEnv,
  request: Request,
  token: string,
): Promise<Identity> {
  if (!env.AUTH && !env.AUTH_IDENTITY_URL) {
    throw new HttpError(401, "Authentication is not configured");
  }
  let response: Response | undefined;
  const identityTraceId = crypto.randomUUID();

  if (env.AUTH) {
    try {
      response = await env.AUTH.fetch(env.AUTH_IDENTITY_URL ?? "https://auth.internal/identity", {
        method: "GET",
        headers: {
          authorization: `Bearer ${token}`,
          accept: "application/json",
        },
      });
      if (!response.ok && response.status >= 500) {
        console.error(
          JSON.stringify({
            traceId: identityTraceId,
            component: "stockroom.remoteIdentity",
            phase: "serviceBindingUnavailable",
            status: response.status,
          }),
        );
        response = undefined;
      }
    } catch (error) {
      console.error(
        JSON.stringify({
          traceId: identityTraceId,
          component: "stockroom.remoteIdentity",
          phase: "serviceBinding",
          errorType: error instanceof Error ? error.name : "Error",
        }),
      );
      response = undefined;
    }
  }

  if (!response) {
    if (!env.AUTH_IDENTITY_URL) {
      throw new HttpError(502, "The identity service is unavailable");
    }
    try {
      response = await fetch(env.AUTH_IDENTITY_URL, {
        headers: {
          authorization: `Bearer ${token}`,
          accept: "application/json",
        },
      });
    } catch (error) {
      console.error(
        JSON.stringify({
          traceId: identityTraceId,
          component: "stockroom.remoteIdentity",
          phase: "fetch",
          errorType: error instanceof Error ? error.name : "Error",
        }),
      );
      throw new HttpError(502, "The identity service is unavailable");
    }
  }
  if (response.status === 401 || response.status === 403) {
    throw new HttpError(401, "The bearer token is not valid for this server");
  }
  if (!response.ok) {
    console.error(
      JSON.stringify({
        traceId: identityTraceId,
        component: "stockroom.remoteIdentity",
        phase: "response",
        status: response.status,
      }),
    );
    throw new HttpError(502, "The identity service is unavailable");
  }
  const body = (await response.json()) as Record<string, unknown>;
  if (env.AUTH_AUDIENCE) {
    const audience = String(body.audience ?? body.resource ?? "").replace(/\/$/, "");
    const expected = env.AUTH_AUDIENCE.replace(/\/$/, "");
    if (!audience || audience !== expected) {
      throw new HttpError(401, "The bearer token is for a different resource");
    }
  }
  const userId = String(body.user_id ?? body.sub ?? "");
  const companyId = String(body.tenant ?? body.organization_id ?? "");
  if (!userId || !companyId) {
    throw new HttpError(403, "The token has no active company");
  }
  const rawScopes = body.scopes;
  const scopes = Array.isArray(rawScopes)
    ? rawScopes.map(String)
    : String(rawScopes ?? "").split(" ").filter(Boolean);
  if (!scopes.includes("mcp:tools")) {
    throw new HttpError(403, "The token is missing the mcp:tools scope");
  }
  const expiresAt =
    typeof body.expires_at === "number"
      ? body.expires_at
      : typeof body.exp === "number"
        ? body.exp
        : undefined;
  if (expiresAt !== undefined && expiresAt < Math.floor(Date.now() / 1000)) {
    throw new HttpError(401, "The bearer token has expired");
  }
  return {
    userId,
    companyId,
    role: role(body.role),
    scopes,
    clientId: String(body.client_id ?? ""),
    expiresAt,
  };
}

export async function authenticate(
  request: Request,
  env: AppEnv,
): Promise<Identity> {
  const token = bearerToken(request);
  if (!token) {
    throw new HttpError(401, "A bearer token is required");
  }
  if (env.DEV_TOKEN && constantTimeEqual(token, env.DEV_TOKEN)) {
    return devIdentity(request);
  }
  return remoteIdentity(env, request, token);
}

export async function authenticatePrincipal(
  request: Request,
  env: AppEnv,
): Promise<Identity> {
  const identity = await authenticate(request, env);
  const role = await ensureCompanyMembership(env, identity);
  return { ...identity, role };
}

export function requireRole(identity: Identity, roles: Role[]): void {
  if (!roles.includes(identity.role)) {
    throw new HttpError(403, `Requires one of these roles: ${roles.join(", ")}`);
  }
}

export function requireInternal(request: Request, env: AppEnv): Identity {
  const supplied =
    request.headers.get("x-stockroom-key") ??
    bearerToken(request) ??
    "";
  if (!env.INTERNAL_TOKEN || !constantTimeEqual(supplied, env.INTERNAL_TOKEN)) {
    throw new HttpError(401, "A valid internal service key is required");
  }
  const companyId = request.headers.get("x-stockroom-company");
  const userId = request.headers.get("x-stockroom-user");
  if (!companyId || !userId) {
    throw new HttpError(400, "x-stockroom-company and x-stockroom-user are required");
  }
  return {
    companyId,
    userId,
    role: role(request.headers.get("x-stockroom-role") ?? "member"),
    scopes: ["mcp:tools"],
    clientId: "claw",
  };
}

export function unauthorizedResponse(request: Request, env: AppEnv): Response {
  const origin = new URL(request.url).origin;
  const metadata = env.AUTH_AUDIENCE
    ? new URL("/.well-known/oauth-protected-resource", origin).href
    : undefined;
  return Response.json(
    { error: "unauthorized", message: "Sign in to use Stockroom." },
    {
      status: 401,
      headers: metadata
        ? { "www-authenticate": `Bearer resource_metadata="${metadata}"` }
        : {},
    },
  );
}

export function errorResponse(error: unknown): Response {
  if (error instanceof HttpError) {
    return Response.json(
      { error: error.status === 403 ? "forbidden" : "request_error", message: error.message },
      { status: error.status },
    );
  }
  console.error("stockroom request failed", error);
  return Response.json(
    { error: "internal_error", message: "The request could not be completed." },
    { status: 500 },
  );
}
