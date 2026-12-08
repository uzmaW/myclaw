import { test as base, expect, type Page, type TestInfo } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";

declare global {
  interface Window {
    __TAURI_INTERNALS__?: any;
  }
}

export const test = base;
export { expect };

export const MCP_URL = "http://127.0.0.1:9999/mcp";
export const SECURE_MCP_URL = "http://127.0.0.1:9999/mcp/secure";

export function pause(ms = 350): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function installBrowserIpc(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const state: {
      servers: Map<string, any>;
      rpcLog: any[];
      requestId: number;
    } = {
      servers: new Map<string, any>(),
      rpcLog: [],
      requestId: 1,
    };

    async function send(config: any, method: string, params: any) {
      const id = state.requestId++;
      const response = await fetch(config.url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json, text/event-stream",
          "MCP-Protocol-Version": "2026-07-28",
          ...(config.token ? { Authorization: `Bearer ${config.token}` } : {}),
        },
        body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
      });
      const text = await response.text();
      let payload: any;
      try {
        payload = JSON.parse(text);
      } catch {
        throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
      }
      if (!response.ok) {
        throw new Error(payload?.error?.message || `HTTP ${response.status}: ${text || response.statusText}`);
      }
      if (payload.error) {
        throw new Error(payload.error.message);
      }
      return payload.result ?? {};
    }

    async function invoke(cmd: string, args: any = {}) {
      switch (cmd) {
        case "list_servers":
          return [...state.servers.values()];
        case "connect_server": {
          const config = args.config;
          await send(config, "initialize", {
            _meta: {
              "io.modelcontextprotocol/protocolVersion": "2026-07-28",
              "io.modelcontextprotocol/clientInfo": { name: "mcp-desktop-app", version: "0.1.0" },
            },
          });
          state.servers.set(config.id, config);
          return config.id;
        }
        case "disconnect_server":
          state.servers.delete(args.serverId);
          return null;
        case "list_tools": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          return (await send(config, "tools/list", { _meta: {} })).tools ?? [];
        }
        case "call_tool": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          const logId = crypto.randomUUID();
          const started = performance.now();
          state.rpcLog.push({
            id: logId,
            timestamp: new Date().toISOString(),
            method: `tools/call: ${args.toolName}`,
            request: { name: args.toolName, arguments: args.arguments },
            response: undefined,
            error: undefined,
            duration_ms: undefined,
          });
          try {
            const result = await send(config, "tools/call", {
              name: args.toolName,
              arguments: args.arguments,
              _meta: {},
            });
            const entry = state.rpcLog.find((item) => item.id === logId);
            if (entry) {
              entry.response = result;
              entry.duration_ms = Math.max(1, Math.round(performance.now() - started));
            }
            return result;
          } catch (error: any) {
            const entry = state.rpcLog.find((item) => item.id === logId);
            if (entry) {
              entry.error = String(error?.message || error);
              entry.duration_ms = Math.max(1, Math.round(performance.now() - started));
            }
            throw error;
          }
        }
        case "list_resources": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          return (await send(config, "resources/list", { _meta: {} })).resources ?? [];
        }
        case "read_resource": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          return send(config, "resources/read", { uri: args.uri, _meta: {} });
        }
        case "list_prompts": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          return (await send(config, "prompts/list", { _meta: {} })).prompts ?? [];
        }
        case "get_prompt": {
          const config = state.servers.get(args.serverId);
          if (!config) throw new Error("Server not connected");
          return send(config, "prompts/get", { name: args.promptName, arguments: args.arguments, _meta: {} });
        }
        case "get_rpc_log":
          return state.rpcLog;
        case "clear_rpc_log":
          state.rpcLog = [];
          return null;
        default:
          throw new Error(`Unsupported browser IPC command: ${cmd}`);
      }
    }

    window.__TAURI_INTERNALS__ = {
      invoke,
      transformCallback: () => 0,
      unregisterCallback: () => {},
      plugins: {},
    };
  });
}

export async function openApp(page: Page): Promise<void> {
  await installBrowserIpc(page);
  await page.goto("/");
  await expect(page.locator("h1")).toContainText("MCP Desktop");
  await expect(page.getByRole("button", { name: "Servers", exact: true })).toBeVisible();
  await pause(400);
}

export async function connectServer(
  page: Page,
  options: { name: string; url?: string; token?: string; description?: string },
): Promise<void> {
  await page.getByPlaceholder("Server name (e.g., CLAW)").fill(options.name);
  await page.getByPlaceholder("URL (e.g., http://localhost:8787/mcp)").fill(options.url ?? MCP_URL);
  if (options.token !== undefined) {
    await page.getByPlaceholder("Bearer token (optional)").fill(options.token);
  }
  if (options.description !== undefined) {
    await page.getByPlaceholder("Description (optional)").fill(options.description);
  }
  await pause();
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.locator(".server-item", { hasText: options.name })).toBeVisible();
  await pause();
}

export async function selectServer(page: Page, name: string, expectedTools = 2): Promise<void> {
  await page.locator(".server-item", { hasText: name }).locator(".server-info").click();
  await expect(page.getByRole("button", { name: new RegExp(`Tools \\(${expectedTools}\\)`, "u") })).toBeEnabled();
  await pause();
}

test.afterEach(async ({ page }, testInfo: TestInfo) => {
  const video = page.video();
  if (!video) return;
  await page.context().close();
  const fileName = testInfo.title
    .toLowerCase()
    .replace(/[^a-z0-9]+/gu, "-")
    .replace(/^-|-$/gu, "");
  const target = path.resolve("videos", `${fileName}.webm`);
  await fs.mkdir(path.dirname(target), { recursive: true });
  await video.saveAs(target);
  await testInfo.attach("video", { path: target, contentType: "video/webm" });
});
