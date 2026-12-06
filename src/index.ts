import { requireMcpAuth } from "@better-auth/mcp";
import {
	oauthProviderAuthServerMetadata,
	verifyOAuthQueryParams,
} from "@better-auth/oauth-provider";
import { createAuth, resourceFor, type AuthEnv } from "./auth";
import { fetchClientMetadataResource } from "./cimd-transport";
import {
	accountPage,
	consentPage,
	homePage,
	organizationPage,
	signInPage,
} from "./pages";

interface Identity {
	user_id: string;
	tenant: string;
	role: string;
	client_id: string;
	scopes: string[];
	expires_at?: number;
}

class AuthorizationError extends Error {
	constructor(
		readonly status: number,
		message: string,
	) {
		super(message);
	}
}

function errorResponse(error: unknown): Response {
	const status = error instanceof AuthorizationError ? error.status : 500;
	return Response.json(
		{ error: status === 403 ? "forbidden" : "identity_error", message: String(error) },
		{ status },
	);
}

async function resolveIdentity(env: AuthEnv, claims: Record<string, unknown>): Promise<Identity> {
	if (!env.AUTH_DB) throw new AuthorizationError(500, "AUTH_DB is not bound");
	const userId = String(claims.sub || "");
	const tenant = String(claims.organization_id || claims.tenant || "");
	if (!userId || !tenant) {
		throw new AuthorizationError(403, "The token has no active organization");
	}
	const member = await env.AUTH_DB.prepare(
		"SELECT role FROM member WHERE user_id = ? AND organization_id = ?",
	)
		.bind(userId, tenant)
		.first<{ role: string }>();
	if (!member?.role) {
		throw new AuthorizationError(403, "You are no longer a member of this company");
	}
	return {
		user_id: userId,
		tenant,
		role: member.role,
		client_id: String(claims.azp || claims.client_id || ""),
		scopes: String(claims.scope || "")
			.split(" ")
			.filter(Boolean),
		expires_at: typeof claims.exp === "number" ? claims.exp : undefined,
	};
}

async function companyMembers(env: AuthEnv, identity: Identity) {
	if (!["admin", "owner"].includes(identity.role)) {
		throw new AuthorizationError(403, "Admin role required");
	}
	const { results } = await env.AUTH_DB!.prepare(
		`SELECT u.id AS user_id, u.name, u.email, m.role, o.id AS organization_id, o.name AS organization_name
		 FROM member m JOIN user u ON u.id = m.user_id JOIN organization o ON o.id = m.organization_id
		 WHERE m.organization_id = ? ORDER BY u.email`,
	)
		.bind(identity.tenant)
		.all();
	return results;
}

function withCors(request: Request, response: Response): Response {
	const origin = request.headers.get("origin");
	if (!origin) return response;
	const headers = new Headers(response.headers);
	headers.set("access-control-allow-origin", origin);
	headers.set("access-control-allow-headers", "authorization,content-type,mcp-protocol-version");
	headers.set("access-control-allow-methods", "GET,POST,OPTIONS");
	headers.set("access-control-expose-headers", "www-authenticate");
	headers.append("vary", "Origin");
	return new Response(response.body, {
		status: response.status,
		statusText: response.statusText,
		headers,
	});
}

function protectedHandler(auth: ReturnType<typeof createAuth>, resource: string, handler: (request: Request, claims: Record<string, unknown>) => Promise<Response>) {
	return requireMcpAuth(auth, handler, {
		resource,
		requiredScopes: ["mcp:tools"],
	});
}

const MCP_TOOLS = [
	{
		name: "whoami",
		description: "Return the verified user, company, role, client and token scopes.",
		inputSchema: { type: "object", properties: {}, required: [] },
	},
	{
		name: "list_company_members",
		description: "Admin only: list members of the caller's active company.",
		inputSchema: { type: "object", properties: {}, required: [] },
	},
];

function jsonRpc(id: unknown, result: unknown): Response {
	return Response.json({ jsonrpc: "2.0", id, result });
}

function jsonRpcError(id: unknown, code: number, message: string, status = 400): Response {
	return Response.json({ jsonrpc: "2.0", id, error: { code, message } }, { status });
}

async function mcpHandler(request: Request, identity: Identity, members: () => Promise<unknown>): Promise<Response> {
	let message: any;
	try {
		message = await request.json();
	} catch {
		return jsonRpcError(null, -32700, "Parse error", 400);
	}
	const id = message.id;
	if (message.jsonrpc !== "2.0" || typeof message.method !== "string") {
		return jsonRpcError(id ?? null, -32600, "Invalid Request", 400);
	}
	if (id === undefined) return new Response(null, { status: 202 });
	switch (message.method) {
		case "initialize":
			return jsonRpc(id, {
				protocolVersion: message.params?.protocolVersion || "2026-07-28",
				capabilities: { tools: { listChanged: false } },
				serverInfo: { name: "claw-auth", version: "1.0.0" },
				instructions: "Identity and company tools for the authenticated Claw user.",
			});
		case "ping":
			return jsonRpc(id, {});
		case "tools/list":
			return jsonRpc(id, { tools: MCP_TOOLS });
		case "tools/call": {
			const name = message.params?.name;
			if (name === "whoami") {
				return jsonRpc(id, {
					content: [{ type: "text", text: JSON.stringify(identity, null, 2) }],
					structuredContent: identity,
				});
			}
			if (name === "list_company_members") {
				if (!["admin", "owner"].includes(identity.role)) {
					return jsonRpc(id, {
						isError: true,
						content: [{ type: "text", text: "403: Admin role required" }],
					});
				}
				const rows = await members();
				return jsonRpc(id, {
					content: [{ type: "text", text: JSON.stringify(rows, null, 2) }],
					structuredContent: { members: rows },
				});
			}
			return jsonRpcError(id, -32602, `Unknown tool: ${name}`, 404);
		}
		default:
			return jsonRpcError(id, -32601, `Method not found: ${message.method}`, 404);
	}
}

export default {
	async fetch(request: Request, env: AuthEnv): Promise<Response> {
		const url = new URL(request.url);
		const path = url.pathname;
		const baseURL = `${url.origin}/api/auth`;
		const resource = resourceFor(env, baseURL);
		const auth = createAuth(env, baseURL);

		if (request.method === "OPTIONS") {
			return new Response(null, {
				status: 204,
				headers: {
					"access-control-allow-origin": "*",
					"access-control-allow-methods": "GET,POST,OPTIONS",
					"access-control-allow-headers": "authorization,content-type,mcp-protocol-version",
					"access-control-expose-headers": "www-authenticate",
				},
			});
		}

		if (path === "/health") {
			return Response.json({ ok: true, issuer: baseURL, resource });
		}
		if (path === "/_dev/cimd-fetch" && env.DEV_CIMD_TEST === "1") {
			const target = url.searchParams.get("url");
			if (!target) return new Response("url parameter required", { status: 400 });
			return fetchClientMetadataResource(target);
		}
		if (path === "/" && request.method === "GET") return homePage();
		if (path === "/sign-in" && request.method === "GET") return signInPage();
		if (path === "/select-organization" && request.method === "GET") {
			return organizationPage();
		}
		if (path === "/account" && request.method === "GET") return accountPage();
		if (path === "/consent" && request.method === "GET") {
			const params = url.searchParams;
			const signed = new Set(["sig", "ba_param", ...params.getAll("ba_param")]);
			const query = new URLSearchParams(
				[...params].filter(([key]) => signed.has(key)),
			).toString();
			const { secret } = await auth.$context;
			if (!(await verifyOAuthQueryParams(query, secret))) {
				return new Response("Invalid or expired OAuth query", { status: 400 });
			}
			const verified = new URLSearchParams(query);
			const client = await auth.api.getOAuthClientPublic({
				query: { client_id: verified.get("client_id")! },
				headers: request.headers,
			});
			const redirectUris = client.redirectUris || client.redirect_uris || [];
			return consentPage({
				clientName: client.name || client.client_name || "MCP client",
				clientId: verified.get("client_id") || "",
				redirectUri: redirectUris[0] || verified.get("redirect_uri") || "",
				scope: verified.get("scope") || "",
			});
		}

		if (path.startsWith("/api/auth/")) return withCors(request, await auth.handler(request));
		if (
			path === "/.well-known/oauth-authorization-server" ||
			path === "/.well-known/oauth-authorization-server/api/auth"
		) {
			return oauthProviderAuthServerMetadata(auth, {
				headers: { "access-control-allow-origin": "*" },
			})(request);
		}
		if (
			path === "/.well-known/oauth-protected-resource" ||
			path === "/.well-known/oauth-protected-resource/mcp"
		) {
			return withCors(request, await auth.handler(request));
		}

		if (path === "/identity" && request.method === "GET") {
			const identityResponse = await protectedHandler(auth, resource, async (_request, claims) => {
				try {
					const identity = await resolveIdentity(env, claims);
					return Response.json({ ...identity, audience: resource });
				} catch (error) {
					return errorResponse(error);
				}
			})(request);
			return withCors(request, identityResponse);
		}
		if (path === "/company-members" && request.method === "GET") {
			const membersResponse = await protectedHandler(auth, resource, async (_request, claims) => {
				try {
					const identity = await resolveIdentity(env, claims);
					return Response.json({ members: await companyMembers(env, identity) });
				} catch (error) {
					return errorResponse(error);
				}
			})(request);
			return withCors(request, membersResponse);
		}
		if (path === "/mcp" && request.method === "POST") {
			return protectedHandler(auth, resource, async (incoming, claims) => {
				try {
					const identity = await resolveIdentity(env, claims);
					return await mcpHandler(incoming, identity, () => companyMembers(env, identity));
				} catch (error) {
					return errorResponse(error);
				}
			})(request);
		}

		return new Response("Not found", { status: 404 });
	},
} satisfies ExportedHandler<AuthEnv>;
