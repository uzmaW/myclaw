import { cloudflareTest, readD1Migrations } from "@cloudflare/vitest-plugin";
import { defineConfig } from "vitest/config";

const allMigrations = await readD1Migrations("./migrations");
// Filter out pgvector migration (PostgreSQL-only, not for D1/SQLite)
const migrations = allMigrations.filter(m => !m.name.includes('pgvector'));

export default defineConfig({
  plugins: [
    cloudflareTest({
      wrangler: { configPath: "./wrangler.jsonc" },
      miniflare: {
        bindings: {
          DEV_TOKEN: "test-token",
          AUTH_AUDIENCE: "http://localhost/mcp",
          AUTH_IDENTITY_URL: "https://auth.test/identity",
          INTERNAL_TOKEN: "internal-test-token",
          STRIPE_WEBHOOK_SECRET: "whsec_test",
          STRIPE_SECRET_KEY: "sk_test",
          STRIPE_PRICE_PRO: "price_pro",
          STRIPE_PRICE_TEAM: "price_team",
          CHECKOUT_BASE_URL: "https://checkout.stripe.test",
          TEST_MIGRATIONS: migrations,
        },
      },
    }),
  ],
  test: {
    setupFiles: ["./test/setup.ts"],
  },
});
