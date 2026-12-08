import { expect, test, openApp, connectServer, selectServer, pause, MCP_URL, SECURE_MCP_URL } from "./helpers";

test("01 server validation and connection errors", async ({ page }) => {
  await openApp(page);

  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".error")).toContainText("Name and URL are required");
  await pause();

  await page.getByPlaceholder("Server name (e.g., CLAW)").fill("Broken Server");
  await page.getByPlaceholder("URL (e.g., http://localhost:8787/mcp)").fill("http://127.0.0.1:9999/not-mcp");
  await pause();
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".error")).toContainText("Failed to connect");
  await expect(page.locator(".server-item")).toHaveCount(0);
  await pause();
});

test("02 multi-server connect select disconnect reconnect", async ({ page }) => {
  await openApp(page);
  await connectServer(page, { name: "Primary", description: "Playwright mock MCP" });
  await selectServer(page, "Primary");
  await expect(page.getByRole("button", { name: "Tools (2)", exact: true })).toBeEnabled();

  await connectServer(page, { name: "Secondary", description: "Second server" });
  await expect(page.locator(".server-item")).toHaveCount(2);
  await selectServer(page, "Secondary");
  await page.locator(".server-item", { hasText: "Secondary" }).getByRole("button", { name: "Disconnect", exact: true }).click();
  await expect(page.locator(".server-item")).toHaveCount(1);
  await expect(page.getByRole("button", { name: /Tools \(/u })).toBeDisabled();
  await pause();

  await selectServer(page, "Primary");
  await page.locator(".server-item", { hasText: "Primary" }).getByRole("button", { name: "Disconnect", exact: true }).click();
  await expect(page.locator(".server-item")).toHaveCount(0);
  await expect(page.getByText("No servers connected")).toBeVisible();
  await pause();

  await connectServer(page, { name: "Primary", description: "Reconnected" });
  await selectServer(page, "Primary");
  await expect(page.getByRole("button", { name: "Tools (2)", exact: true })).toBeEnabled();
  await pause();
});

test("03 tool browser and invocation", async ({ page }) => {
  await openApp(page);
  await connectServer(page, { name: "Tools Server" });
  await selectServer(page, "Tools Server");

  await page.getByRole("button", { name: "Tools (2)", exact: true }).click();
  await expect(page.locator(".tool-item", { hasText: "echo" })).toBeVisible();
  await expect(page.locator(".tool-item", { hasText: "calculate" })).toBeVisible();
  await expect(page.locator(".badge.read-only")).toContainText("Read-only");
  await pause();

  await page.locator(".tool-item", { hasText: "echo" }).click();
  await page.locator(".tool-invoker textarea").fill('{"message":"Hello from Playwright!"}');
  await pause();
  await page.getByRole("button", { name: "Invoke Tool", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("Echo: Hello from Playwright!");
  await pause();

  await page.locator(".tool-item", { hasText: "calculate" }).click();
  await page.locator(".tool-invoker textarea").fill('{"operation":"add","a":5,"b":3}');
  await pause();
  await page.getByRole("button", { name: "Invoke Tool", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("Result: 8");
  await pause();
});

test("04 resource browser and read", async ({ page }) => {
  await openApp(page);
  await connectServer(page, { name: "Resources Server" });
  await selectServer(page, "Resources Server", 2);

  await page.getByRole("button", { name: "Resources (3)", exact: true }).click();
  await expect(page.locator(".resource-item", { hasText: "note://test" })).toBeVisible();
  await expect(page.locator(".resource-item", { hasText: "skill://demo" })).toBeVisible();
  await expect(page.locator(".resource-item", { hasText: "ui://demo-widget" })).toBeVisible();
  await pause();

  await page.locator(".resource-item", { hasText: "Test Note" }).getByRole("button", { name: "Read Resource", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("This is a reproducible MCP test note.");
  await pause();

  await page.locator(".resource-item", { hasText: "Demo Skill" }).getByRole("button", { name: "Read Resource", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("Demo skill");
  await pause();
});

test("05 prompt browser and get prompt", async ({ page }) => {
  await openApp(page);
  await connectServer(page, { name: "Prompts Server" });
  await selectServer(page, "Prompts Server");

  await page.getByRole("button", { name: "Prompts (1)", exact: true }).click();
  await expect(page.locator(".tool-item", { hasText: "greeting" })).toBeVisible();
  await expect(page.locator(".tool-item", { hasText: "name (required)" })).toBeVisible();
  await pause();

  await page.locator(".tool-item", { hasText: "greeting" }).click();
  await page.locator(".tool-invoker textarea").fill('{"name":"Ada"}');
  await pause();
  await page.getByRole("button", { name: "Get Prompt", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("Please greet Ada warmly.");
  await pause();
});

test("06 RPC log inspect and clear", async ({ page }) => {
  await openApp(page);
  await connectServer(page, { name: "RPC Server" });
  await selectServer(page, "RPC Server");

  await page.getByRole("button", { name: "Tools (2)", exact: true }).click();
  await page.locator(".tool-item", { hasText: "echo" }).click();
  await page.locator(".tool-invoker textarea").fill('{"message":"rpc-log-demo"}');
  await page.getByRole("button", { name: "Invoke Tool", exact: true }).click();
  await expect(page.locator(".result pre")).toContainText("Echo: rpc-log-demo");

  await page.getByRole("button", { name: "RPC Log (1)", exact: true }).click();
  const summary = page.locator(".log-entry summary", { hasText: "tools/call: echo" });
  await expect(summary).toBeVisible();
  await expect(summary.locator(".duration")).toBeVisible();
  await summary.click();
  await expect(page.locator(".log-details")).toBeVisible();
  await expect(page.locator(".log-details pre").first()).toContainText('"name": "echo"');
  await expect(page.locator(".log-details pre").nth(1)).toContainText("Echo: rpc-log-demo");
  await pause();

  await page.getByRole("button", { name: "Clear Log", exact: true }).click();
  await expect(page.getByRole("button", { name: "RPC Log (0)", exact: true })).toBeVisible();
  await expect(page.getByText("No RPC calls yet")).toBeVisible();
  await pause();
});

test("07 bearer token authentication", async ({ page }) => {
  await openApp(page);

  await page.getByPlaceholder("Server name (e.g., CLAW)").fill("Secure Server");
  await page.getByPlaceholder("URL (e.g., http://localhost:8787/mcp)").fill(SECURE_MCP_URL);
  await page.getByPlaceholder("Bearer token (optional)").fill("wrong-token");
  await pause();
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".error")).toContainText("Failed to connect");
  await expect(page.locator(".error")).toContainText("valid bearer token");
  await pause();

  await page.getByPlaceholder("Bearer token (optional)").fill("demo-token");
  await pause();
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".server-item", { hasText: "Secure Server" })).toBeVisible();
  await selectServer(page, "Secure Server");
  await expect(page.getByRole("button", { name: "Tools (2)", exact: true })).toBeEnabled();
  await pause();
});
