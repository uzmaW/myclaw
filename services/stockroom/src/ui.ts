import type { AppEnv } from "./types";
import { WIDGETS, widgetHtml } from "./widgets";

const HOSTED_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stockroom MCP App Host</title>
<style>
  :root {
    color-scheme: light dark;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  body {
    margin: 0;
    min-height: 100vh;
    background: #0f172a;
    color: #e2e8f0;
    padding: 24px;
  }
  main { max-width: 960px; margin: 0 auto; }
  h1 { font-size: 24px; margin: 0 0 6px; letter-spacing: -0.03em; }
  p { margin: 0 0 18px; color: #94a3b8; font-size: 14px; }
  .actions { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }
  button {
    border: 0;
    border-radius: 10px;
    padding: 11px 16px;
    font: inherit;
    font-weight: 600;
    background: #2563eb;
    color: white;
    cursor: pointer;
  }
  button.secondary { background: #1e293b; color: #cbd5e1; }
  button:disabled { opacity: 70%; cursor: progress; }
  iframe {
    width: 100%;
    min-height: 620px;
    border: 1px solid #1e293b;
    border-radius: 16px;
    background: #0f172a;
  }
  .error { margin-top: 16px; color: #fca5a5; font-size: 13px; }
  .status { margin-top: 16px; color: #94a3b8; font-size: 13px; }
</style>
</head>
<body>
<main>
  <h1>Stockroom MCP App Host</h1>
  <p>Hosted MCP Apps client with OAuth 2.1 + PKCE. The dashboard widget renders below after authorization and an MCP <code>tools/call</code> response.</p>
  <div class="actions">
    <button id="connect" type="button">Sign in / sign up</button>
    <button id="refresh" type="button" class="secondary" disabled>Refresh dashboard</button>
    <button id="upgrade-pro" type="button" disabled>Upgrade to Pro</button>
    <button id="upgrade-team" type="button" disabled>Upgrade to Team</button>
  </div>
  <div id="status" class="status">Loading hosted MCP App configuration…</div>
  <div id="error" class="error" hidden></div>
  <iframe id="widget" title="Stockroom dashboard MCP App"></iframe>
</main>
<script>
function base64UrlEncode(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
}
function randomUrlSafe(length) {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes).slice(0, length);
}
async function codeChallenge(verifier) {
  const bytes = new TextEncoder().encode(verifier);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return base64UrlEncode(new Uint8Array(digest));
}
const widgetFrame = document.getElementById("widget");
const statusNode = document.getElementById("status");
const errorNode = document.getElementById("error");
const connectButton = document.getElementById("connect");
const refreshButton = document.getElementById("refresh");
const upgradeProButton = document.getElementById("upgrade-pro");
const upgradeTeamButton = document.getElementById("upgrade-team");
const widgetUri = ${JSON.stringify(WIDGETS.dashboard)};

function showStatus(message) {
  statusNode.textContent = message;
  statusNode.hidden = false;
}

function showError(prefix, error) {
  errorNode.textContent = prefix + ": " + (error?.message || String(error));
  errorNode.hidden = false;
}

function hideError() {
  errorNode.hidden = true;
}

async function readJson(response) {
  const text = await response.text();
  try { return JSON.parse(text); } catch { return { raw: text }; }
}

async function readJsonRpc(response) {
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.includes("text/event-stream")) {
    return readJson(response);
  }
  const text = await response.text();
  let last = null;
  for (const line of text.split("\\n")) {
    if (!line.startsWith("data:")) continue;
    const frame = line.slice(5).trim();
    if (!frame) continue;
    try {
      const parsed = JSON.parse(frame);
      if (parsed.result || parsed.error) last = parsed;
    } catch (error) { /* ignore non-JSON comments */ }
  }
  if (!last) throw new Error("No JSON-RPC response frame in SSE payload");
  return last;
}

function saveSessionStorage(key, value) {
  sessionStorage.setItem(key, value);
}

function loadSessionStorage(key) {
  return sessionStorage.getItem(key);
}

function clearSessionStorage(...keys) {
  for (const key of keys) sessionStorage.removeItem(key);
}

async function protectedResource() {
  const response = await fetch("/.well-known/oauth-protected-resource", {
    headers: { accept: "application/json" },
  });
  if (!response.ok) throw new Error("Could not read protected resource metadata");
  return readJson(response);
}

async function authorize() {
  hideError();
  const metadata = await protectedResource();
  const authorizationServer = metadata?.authorization_servers?.[0];
  const resource = metadata?.resource;
  if (!authorizationServer || !resource) {
    throw new Error("Authorization server or resource is missing from MCP metadata");
  }
  const issuer = authorizationServer.endsWith("/") ? authorizationServer.slice(0, -1) : authorizationServer;
  const redirectUri = location.origin + "/ui/dashboard";
  const verifier = randomUrlSafe(64);
  const challenge = await codeChallenge(verifier);
  const state = randomUrlSafe(32);
  saveSessionStorage("stockroom.codeVerifier", verifier);
  saveSessionStorage("stockroom.state", state);
  saveSessionStorage("stockroom.redirectUri", redirectUri);

  const registration = await fetch(issuer + "/api/auth/oauth2/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      client_name: "Stockroom hosted MCP App",
      application_type: "web",
      redirect_uris: [redirectUri],
      response_types: ["code"],
      grant_types: ["authorization_code"],
      scope: "openid profile email mcp:tools",
      token_endpoint_auth_method: "none",
    }),
  });
  const client = await readJson(registration);
  if (!registration.ok || !client.client_id) {
    throw new Error(client.error_description || client.error || "Dynamic client registration failed");
  }
  saveSessionStorage("stockroom.clientId", client.client_id);
  saveSessionStorage("stockroom.resource", resource);

  const authorizeUrl = new URL(issuer + "/api/auth/oauth2/authorize");
  authorizeUrl.searchParams.set("client_id", client.client_id);
  authorizeUrl.searchParams.set("redirect_uri", redirectUri);
  authorizeUrl.searchParams.set("resource", resource);
  authorizeUrl.searchParams.set("response_type", "code");
  authorizeUrl.searchParams.set("scope", "openid profile email mcp:tools");
  authorizeUrl.searchParams.set("state", state);
  authorizeUrl.searchParams.set("code_challenge", challenge);
  authorizeUrl.searchParams.set("code_challenge_method", "S256");
  location.assign(authorizeUrl);
}

async function token(authorizationServer, resource, clientId, verifier, redirectUri, code) {
  const issuer = authorizationServer.replace(/\\/$/, "");
  const form = new URLSearchParams();
  form.set("grant_type", "authorization_code");
  form.set("code", code);
  form.set("redirect_uri", redirectUri);
  form.set("client_id", clientId);
  form.set("code_verifier", verifier);
  form.set("resource", resource);
  const response = await fetch(issuer + "/api/auth/oauth2/token", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: form,
  });
  const body = await readJson(response);
  if (!response.ok || !body.access_token) {
    throw new Error(body.error_description || body.error || "Token exchange failed");
  }
  return body.access_token;
}

async function postWidgetMessage(structuredContent) {
  const widgetWindow = widgetFrame.contentWindow;
  if (!widgetWindow) throw new Error("Widget frame is unavailable");
  widgetWindow.postMessage({ structuredContent }, location.origin);
}

async function callMcpTool(name, args, requestId = 1) {
  const accessToken = loadSessionStorage("stockroom.accessToken");
  if (!accessToken) {
    throw new Error("Sign in before calling MCP tools");
  }
  const response = await fetch("/mcp", {
    method: "POST",
    headers: {
      authorization: "Bearer " + accessToken,
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
      "mcp-protocol-version": "2025-11-25",
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: requestId,
      method: "tools/call",
      params: {
        name,
        arguments: args,
      },
    }),
  });
  const payload = await readJsonRpc(response);
  if (payload.error) {
    throw new Error(payload.error.message || "MCP tools/call failed");
  }
  const result = payload.result;
  if (result?.isError) {
    throw new Error(result?.content?.[0]?.text || "MCP tool returned an error");
  }
  return result;
}

async function loadDashboard() {
  hideError();
  const accessToken = loadSessionStorage("stockroom.accessToken");
  if (!accessToken) {
    showStatus("Not signed in. Use “Sign in / sign up” to authorize the hosted MCP App.");
    return;
  }
  showStatus("Calling MCP tools/call get_dashboard…");
  const result = await callMcpTool("get_dashboard", {});
  const structured = result?.structuredContent ?? result?.output?.structuredContent;
  if (!structured) throw new Error("MCP tool result has no structured content");
  await postWidgetMessage(structured);
  showStatus("Dashboard rendered.");
}

async function upgradePlan(plan) {
  hideError();
  const button = plan === "pro" ? upgradeProButton : upgradeTeamButton;
  const idleLabel = button.textContent;
  button.disabled = true;
  button.textContent = "Opening Stripe…";
  try {
    showStatus("Creating Stripe checkout session…");
    const result = await callMcpTool("upgrade_plan", { plan }, 2);
    const structured = result?.structuredContent ?? result?.output?.structuredContent ?? {};
    if (!structured.url) {
      throw new Error("Stripe checkout URL is unavailable");
    }
    showStatus("Redirecting to Stripe checkout…");
    location.assign(structured.url);
  } catch (error) {
    showError("Upgrade failed", error);
  } finally {
    button.disabled = false;
    button.textContent = idleLabel;
  }
}

connectButton.addEventListener("click", async () => {
  try { await authorize(); }
  catch (error) { showError("Authorization failed", error); }
});

refreshButton.addEventListener("click", async () => {
  try { await loadDashboard(); }
  catch (error) { showError("Dashboard failed", error); }
});

upgradeProButton.addEventListener("click", async () => {
  await upgradePlan("pro");
});

upgradeTeamButton.addEventListener("click", async () => {
  await upgradePlan("team");
});

(async function init() {
  const params = new URLSearchParams(location.search);
  const code = params.get("code");
  const state = params.get("state");
  const issuer = await protectedResource().then((metadata) => metadata?.authorization_servers?.[0]).catch(() => null);

  if (code) {
    const expectedState = loadSessionStorage("stockroom.state");
    const expectedClientId = loadSessionStorage("stockroom.clientId");
    const resource = loadSessionStorage("stockroom.resource");
    const redirectUri = loadSessionStorage("stockroom.redirectUri");
    const verifier = loadSessionStorage("stockroom.codeVerifier");
    if (!expectedState || state !== expectedState) {
      showError("Authorization failed", new Error("State does not match the authorization request"));
      return;
    }
    if (!expectedClientId || !resource || !redirectUri || !verifier || !issuer) {
      showError("Authorization failed", new Error("Hosted OAuth session is incomplete"));
      return;
    }
    try {
      const accessToken = await token(issuer, resource, expectedClientId, verifier, redirectUri, code);
      saveSessionStorage("stockroom.accessToken", accessToken);
      refreshButton.disabled = false;
      upgradeProButton.disabled = false;
      upgradeTeamButton.disabled = false;
      history.replaceState({}, document.title, location.pathname);
      showStatus("Signed in. Rendering dashboard…");
      await loadDashboard();
    } catch (error) {
      showError("Authorization failed", error);
    }
    return;
  }

  widgetFrame.src = "/ui/widget/dashboard";
  refreshButton.disabled = false;
  if (loadSessionStorage("stockroom.accessToken")) {
    upgradeProButton.disabled = false;
    upgradeTeamButton.disabled = false;
    showStatus("Signed in. Rendering dashboard…");
    try { await loadDashboard(); }
    catch (error) { showError("Dashboard failed", error); }
  } else {
    showStatus("Not signed in. Use “Sign in / sign up” to authorize the hosted MCP App.");
  }
})();
</script>
</body>
</html>`;

export function hostedUiPage(): Response {
  return new Response(HOSTED_HTML, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

export function checkoutResultPage(result: "success" | "cancel"): Response {
  const title = result === "success" ? "Checkout complete" : "Checkout canceled";
  const message =
    result === "success"
      ? "Stripe checkout completed. Plan changes are applied by the Stripe webhook."
      : "Stripe checkout was canceled. Your plan was not changed.";
  return new Response(
    `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f172a;color:#e2e8f0;font:15px/1.5 system-ui}.card{background:#111827;border:1px solid #334155;border-radius:16px;padding:28px;max-width:520px}h1{margin-top:0}a{color:#7dd3fc}</style></head><body><main class="card"><h1>${title}</h1><p>${message}</p><p><a href="/ui/dashboard">Return to Stockroom dashboard</a></p></main></body></html>`,
    {
      headers: {
        "content-type": "text/html; charset=utf-8",
        "cache-control": "no-store",
      },
    },
  );
}

export function hostedWidgetPage(widget = "dashboard" as "dashboard"): Response {
  return new Response(widgetHtml(widget), {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "content-security-policy": "frame-ancestors 'self'",
      "cache-control": "public, max-age=300",
    },
  });
}

export function uiPageForEnv(env: AppEnv): Response {
  void env;
  return hostedUiPage();
}