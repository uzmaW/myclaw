import { createMcpHandler } from "@modelcontextprotocol/server";
import { HttpError, authenticatePrincipal, errorResponse, unauthorizedResponse } from "./auth";
import { createStockroomServer } from "./mcp";
import { handleQueue } from "./queue";
import { handleRest } from "./rest";
import { hostedWidgetPage, hostedUiPage, checkoutResultPage } from "./ui";
import type { AppEnv } from "./types";

export { UserState, CompanyMeter } from "./durable";
export { SalesReportWorkflow } from "./workflow";

export default {
  async fetch(request: Request, env: AppEnv): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/") {
      return Response.json({
        service: "stockroom-sales",
        mcp: "/mcp",
        rest: "/api",
        now: new Date().toISOString(),
      });
    }

    if (url.pathname === "/.well-known/oauth-protected-resource") {
      const resource = env.AUTH_AUDIENCE ?? `${url.origin}/mcp`;
      const metadata: Record<string, unknown> = {
        resource,
        bearer_methods_supported: ["header"],
        scopes_supported: ["openid", "profile", "email", "offline_access", "mcp:tools"],
      };
      if (env.AUTH_IDENTITY_URL) {
        try {
          metadata.authorization_servers = [new URL(env.AUTH_IDENTITY_URL).origin];
        } catch {
          // Leave the field out when the URL is malformed.
        }
      }
      return Response.json(metadata);
    }

    if (url.pathname.startsWith("/api/")) {
      return handleRest(request, env);
    }

    if (url.pathname === "/success") {
      return checkoutResultPage("success");
    }

    if (url.pathname === "/cancel") {
      return checkoutResultPage("cancel");
    }

    if (url.pathname === "/ui/dashboard" || url.pathname === "/ui") {
      return hostedUiPage();
    }

    if (url.pathname === "/ui/widget/dashboard") {
      return hostedWidgetPage("dashboard");
    }

    if (url.pathname === "/mcp" || url.pathname.startsWith("/mcp/")) {
      let identity;
      try {
        identity = await authenticatePrincipal(request, env);
      } catch (error) {
        if (error instanceof HttpError && error.status === 401) {
          return unauthorizedResponse(request, env);
        }
        return errorResponse(error);
      }
      const handler = createMcpHandler(() =>
        createStockroomServer(env, identity),
      );
      return handler.fetch(request, { authInfo: {
        token: request.headers.get("authorization")?.replace(/^Bearer\s+/i, "") ?? "",
        clientId: identity.clientId,
        scopes: identity.scopes,
        expiresAt: identity.expiresAt,
        resource: new URL(env.AUTH_AUDIENCE ?? `${url.origin}/mcp`),
        extra: {
          userId: identity.userId,
          companyId: identity.companyId,
          role: identity.role,
        },
      } });
    }

    return new Response("Not found", { status: 404 });
  },

  async queue(
    batch: MessageBatch<unknown>,
    env: AppEnv,
  ): Promise<void> {
    await handleQueue(batch, env);
  },
};
