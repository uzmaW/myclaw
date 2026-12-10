import { betterAuth } from "better-auth";
import { drizzleAdapter } from "@better-auth/drizzle-adapter";
import { drizzle } from "drizzle-orm/d1";
import { jwt, organization } from "better-auth/plugins";
import { mcp } from "@better-auth/mcp";
import { cimd } from "@better-auth/cimd";
import { sso } from "@better-auth/sso";
import { fetchClientMetadataResource } from "./cimd-transport";
import * as authSchema from "./auth-schema";

export interface AuthEnv {
	AUTH_DB?: D1Database;
	BETTER_AUTH_SECRET?: string;
	MCP_RESOURCE_URL?: string;
	ENABLE_DCR?: string;
	DEV_CIMD_TEST?: string;
}

export function resourceFor(env: AuthEnv | undefined, baseURL: string): string {
	return env?.MCP_RESOURCE_URL || `${new URL(baseURL).origin}/mcp`;
}

export function createAuth(env: AuthEnv | undefined, baseURL: string) {
	const origin = new URL(baseURL).origin;
	const resource = resourceFor(env, baseURL);
	const database = env?.AUTH_DB
		? drizzleAdapter(drizzle(env.AUTH_DB, { schema: authSchema }), {
				provider: "sqlite",
				schema: authSchema,
			})
		: // The CLI imports this without a D1 binding only to generate SQL.
			drizzleAdapter({} as never, { provider: "sqlite", schema: authSchema });

	let auth: any;
	auth = betterAuth({
		baseURL,
		secret: env?.BETTER_AUTH_SECRET || "dev-only-not-a-production-secret-change-me",
		database,
		disabledPaths: ["/token"],
		trustedOrigins: [origin],
		emailAndPassword: {
			enabled: true,
			requireEmailVerification: false,
		},
		session: {
			storeSessionInDatabase: true,
		},
		rateLimit: {
			enabled: true,
		},
		plugins: [
			jwt({ disableSettingJwtHeader: true }),
			organization({
				allowUserToCreateOrganization: true,
			}),
			mcp({
				loginPage: "/sign-in",
				consentPage: "/consent",
				resource,
				scopes: ["openid", "profile", "email", "offline_access", "mcp:tools"],
				allowDynamicClientRegistration: env?.ENABLE_DCR !== "false",
				allowUnauthenticatedClientRegistration: env?.ENABLE_DCR !== "false",
				clientRegistrationDefaultApplicationType: "infer",
				clientRegistrationDefaultScopes: [
					"openid",
					"profile",
					"email",
					"offline_access",
					"mcp:tools",
				],
				postLogin: {
					page: "/select-organization",
					shouldRedirect: async ({ headers, session, isContinuation }): Promise<boolean> => {
						const organizations: Array<{ id: string }> = await auth.api.listOrganizations({ headers });
						if (!organizations.length) return true;
						if (!organizations.some((org) => org.id === session.activeOrganizationId)) {
							return true;
						}
						return !isContinuation && organizations.length > 1;
					},
					consentReferenceId: ({ session }) =>
						(session.activeOrganizationId as string | undefined) ?? undefined,
				},
				customAccessTokenClaims: ({ referenceId }) => ({
					organization_id: referenceId,
					tenant: referenceId,
				}),
			}),
			cimd({
				fetchClientMetadataResource,
				metadataProfile: "mcp-2026-07-28",
				metadataStaleIfError: "6h",
			}),
			// SSO schema is ready, but runtime registration is closed until an
			// operator configures a trusted company IdP and its allowed domains.
			sso({ providersLimit: 0 }),
		],
	});
	return auth;
}

