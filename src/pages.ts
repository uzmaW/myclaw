const APP_SCRIPT = String.raw`
const $ = (id) => document.getElementById(id);
const oauthQuery = new URLSearchParams(location.search).get("oauth_query") || location.search.slice(1);

async function api(path, body, method = "POST") {
  const response = await fetch("/api/auth" + path, {
    method,
    credentials: "same-origin",
    headers: body === null ? undefined : { "content-type": "application/json" },
    body: body === null ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error_description || data.message || data.error || ("HTTP " + response.status));
  }
  return data;
}

function showError(error, prefix = "Sign-in failed") {
  const node = $("error");
  node.innerHTML = "";
  const title = document.createElement("strong");
  title.textContent = prefix + ": ";
  const text = document.createElement("span");
  text.textContent = error?.message || String(error);
  node.append(title, text);
  node.hidden = false;
}

function showStatus(message) {
  const node = $("status");
  node.textContent = message;
  node.hidden = false;
}

function redirect(data) {
  if (data?.url) { location.href = data.url; return true; }
  if (data?.redirect && data?.url) { location.href = data.url; return true; }
  return false;
}

async function continueOAuth() {
  if (!oauthQuery) {
    if (location.pathname === "/account") return;
    location.href = "/account";
    return;
  }
  const data = await api("/oauth2/continue", { postLogin: true, oauth_query: oauthQuery });
  if (!redirect(data)) {
    if (location.pathname === "/account") return;
    location.href = "/account";
  }
}

async function hasSession() {
  try {
    const data = await api("/get-session", null, "GET");
    return Boolean(data?.session || data?.user);
  } catch {
    return false;
  }
}

function busy(button, busyLabel) {
  if (!button) return () => {};
  const idleLabel = button.textContent;
  button.disabled = true;
  button.textContent = busyLabel;
  return () => {
    button.disabled = false;
    button.textContent = idleLabel;
  };
}

async function submitAuth(form, path, payload, busyLabel) {
  const button = form.querySelector("button[type=submit]");
  const done = busy(button, busyLabel);
  try {
    const data = await api(path, payload);
    if (!redirect(data)) await continueOAuth();
  } catch (error) {
    if (await hasSession()) {
      showStatus("You are signed in. Continuing…");
      await continueOAuth();
      return;
    }
    showError(error);
  } finally {
    done();
  }
}

async function resumeExistingSession() {
  if (!(await hasSession())) return;
  if (!oauthQuery || location.pathname === "/account") {
    showStatus("You are already signed in.");
    return;
  }
  showStatus("You are already signed in. Continuing…");
  try {
    await continueOAuth();
  } catch (error) {
    showError(error, "Continue failed");
  }
}
void resumeExistingSession();
`;

const SCRIPT = String.raw`
$("sign-in").addEventListener("submit", async (event) => {
  event.preventDefault();
  await submitAuth(
    event.currentTarget,
    "/sign-in/email",
    {
      email: $("email").value.trim(),
      password: $("password").value,
      oauth_query: oauthQuery,
    },
    "Signing in…",
  );
});

$("sign-up").addEventListener("submit", async (event) => {
  event.preventDefault();
  await submitAuth(
    event.currentTarget,
    "/sign-up/email",
    {
      name: $("name").value.trim(),
      email: $("new-email").value.trim(),
      password: $("new-password").value,
      oauth_query: oauthQuery,
    },
    "Creating account…",
  );
});
`;

const ACCOUNT_SCRIPT = String.raw`
async function loadAccount() {
  try {
    const session = await api("/get-session", null, "GET");
    $("identity").textContent = JSON.stringify(session, null, 2);
    const orgs = await api("/organization/list", null, "GET");
    $("organizations").textContent =
      orgs.map((org) => org.name + " (" + org.slug + ") — " + org.id).join("\n") || "No organizations yet";
  } catch (error) {
    showError(error, "Could not load account");
  }
}
void loadAccount();
`;

const ORGANIZATION_SCRIPT = String.raw`
async function loadOrganizations() {
  try {
    const orgs = await api("/organization/list", null, "GET");
    const list = $("org-list");
    list.replaceChildren();
    if (orgs.length === 0) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No company yet. Create your first company below.";
      list.append(empty);
      return;
    }
    for (const org of orgs) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "full";
      button.textContent = "Use " + org.name;
      button.addEventListener("click", async () => {
        try {
          await api("/organization/set-active", { organizationId: org.id });
          await continueOAuth();
        } catch (error) {
          showError(error, "Could not select company");
        }
      });
      list.append(button);
    }
  } catch (error) {
    showError(error, "Could not load companies");
  }
}

$("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  const done = busy(button, "Creating…");
  try {
    const name = $("org-name").value.trim();
    const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "company";
    const created = await api("/organization/create", { name, slug });
    const org = created.organization || created;
    await api("/organization/set-active", { organizationId: org.id });
    await continueOAuth();
  } catch (error) {
    showError(error, "Could not create company");
  } finally {
    done();
  }
});

void loadOrganizations();
`;

const CONSENT_SCRIPT = String.raw`
async function decide(accept) {
  try {
    const scope = $("scope").textContent;
    const data = await api("/oauth2/consent", { accept, scope, oauth_query: oauthQuery });
    if (!redirect(data)) location.href = "/account";
  } catch (error) {
    showError(error, "Authorization failed");
  }
}
$("allow").addEventListener("click", () => void decide(true));
$("deny").addEventListener("click", () => void decide(false));
`;

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);
}

function layout(title: string, body: string, script = APP_SCRIPT): Response {
  return new Response(
    `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)} · Claw MCP Auth</title>
<style>
  :root {
    color-scheme: light dark;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  body {
    margin: 0;
    min-height: 100vh;
    padding: 32px 18px;
    background: #f4f7fc;
    color: #16233a;
  }
  main { width: min(1120px, 100%); margin: 0 auto; }
  .brand {
    display: flex;
    gap: 12px;
    align-items: center;
    margin-bottom: 24px;
  }
  .mark {
    width: 40px;
    height: 40px;
    border-radius: 12px;
    background: linear-gradient(135deg, #1d4ed8, #22d3ee);
    color: white;
    font-weight: 700;
    display: grid;
    place-items: center;
  }
  h1 { margin: 0; font-size: 28px; letter-spacing: -0.02em; }
  .sub { margin: 2px 0 0; color: #54617a; font-size: 13px; }
  .card {
    background: #fff;
    border: 1px solid #dbe3f0;
    border-radius: 16px;
    box-shadow: 0 10px 30px rgb(22 35 58 / 8%);
    padding: 24px;
  }
  .grid { display: grid; gap: 20px; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); align-items: start; }
  .panel h2 { margin: 0 0 4px; font-size: 17px; }
  .panel p { margin: 0 0 18px; color: #57617a; font-size: 13px; }
  .hint { color: #6c7891; font-size: 12px; margin-top: 6px; }
  label { display: block; margin: 14px 0 6px; font-weight: 600; font-size: 13px; }
  input {
    width: 100%;
    padding: 11px 12px;
    border: 1px solid #c8d2e4;
    border-radius: 10px;
    box-sizing: border-box;
    font: inherit;
    background: #fff;
    color: inherit;
  }
  input:focus-visible, button:focus-visible { outline: 3px solid rgba(59, 130, 246, 40%); outline-offset: 1px; }
  button {
    margin-top: 16px;
    padding: 11px 16px;
    border: 0;
    border-radius: 10px;
    background: #1d4ed8;
    color: #fff;
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  button:hover { background: #1a45c0; }
  button:disabled { opacity: 70%; cursor: progress; }
  button.secondary { background: #e5ecff; color: #16233a; }
  button.full { width: 100%; }
  pre {
    margin: 0;
    padding: 12px;
    border-radius: 10px;
    background: #f3f6fd;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: 12px;
  }
  .muted { color: #66728a; font-size: 13px; }
  .error {
    margin-top: 18px;
    color: #a4263b;
    background: #fdf2f4;
    border: 1px solid #f3c7ce;
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 13px;
  }
  .status {
    margin-top: 18px;
    color: #10555d;
    background: #ecfdfc;
    border: 1px solid #b6e9e6;
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 13px;
  }
  .links { margin-top: 18px; font-size: 13px; color: #66728a; }
  code { background: #f3f6fd; border-radius: 6px; padding: 2px 5px; }
  .empty { color: #66728a; font-size: 13px; }
</style>
</head>
<body>
<main>
  <div class="brand">
    <div class="mark" aria-hidden="true">MCP</div>
    <div>
      <h1>${escapeHtml(title)}</h1>
      <p class="sub">Organization-aware OAuth 2.1 identity</p>
    </div>
  </div>
  ${body}
  <p id="error" class="error" hidden></p>
  <p id="status" class="status" hidden></p>
</main>
<script>${script}</script>
</body>
</html>`,
    { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } },
  );
}

export function homePage(): Response {
  return layout(
    "Claw MCP Auth",
    `<div class="card">
      <h2>Claw MCP Auth</h2>
      <p>OAuth 2.1, CIMD and organization-aware identity for MCP clients.</p>
      <div class="grid">
        <div class="panel">
          <p><strong>Sign in or create an account</strong></p>
          <p class="muted">Continue to enterprise identity, company selection and consent.</p>
          <a href="/sign-in"><button type="button">Open sign in</button></a>
        </div>
        <div class="panel">
          <p><strong>Authorization metadata</strong></p>
          <p class="muted">
            Authorization server:<br>
            <code>/.well-known/oauth-authorization-server</code><br><br>
            Protected resource:<br>
            <code>/.well-known/oauth-protected-resource</code>
          </p>
        </div>
      </div>
    </div>`,
  );
}

export function signInPage(): Response {
  return layout(
    "Sign in or create account",
    `<div class="grid">
      <div class="card panel">
        <h2>Sign in</h2>
        <p>Use your existing work account.</p>
        <form id="sign-in" novalidate>
          <label for="email">Work email</label>
          <input id="email" name="email" type="email" autocomplete="email" required placeholder="name@company.com">
          <label for="password">Password</label>
          <input id="password" name="password" type="password" autocomplete="current-password" required placeholder="Your password">
          <p class="hint">Least-privilege company tokens are issued after company selection.</p>
          <button type="submit">Sign in</button>
        </form>
      </div>
      <div class="card panel">
        <h2>Create account</h2>
        <p>Create a personal account and your first company.</p>
        <form id="sign-up" novalidate>
          <label for="name">Full name</label>
          <input id="name" name="name" type="text" autocomplete="name" required placeholder="Your name">
          <label for="new-email">Work email</label>
          <input id="new-email" name="new-email" type="email" autocomplete="email" required placeholder="name@company.com">
          <label for="new-password">Password</label>
          <input id="new-password" name="new-password" type="password" autocomplete="new-password" required minlength="8" placeholder="At least 8 characters">
          <p class="hint">Create-account also continues your OAuth request.</p>
          <button type="submit" class="secondary">Create account</button>
        </form>
      </div>
    </div>`,
    `${APP_SCRIPT}\n${SCRIPT}`,
  );
}

export function organizationPage(): Response {
  return layout(
    "Choose a company",
    `<div class="card panel">
      <h2>Choose your company</h2>
      <p>Your token will be scoped to the company you choose. Your role is checked again on every MCP request.</p>
      <div id="org-list"></div>
    </div>
    <div class="card panel">
      <h2>Create a company</h2>
      <p>Create the company this MCP client will access.</p>
      <form id="create-form" novalidate>
        <label for="org-name">Company name</label>
        <input id="org-name" name="org-name" type="text" autocomplete="organization" required placeholder="Company name">
        <button type="submit">Create and continue</button>
      </form>
    </div>`,
    `${APP_SCRIPT}\n${ORGANIZATION_SCRIPT}`,
  );
}

export function accountPage(): Response {
  return layout(
    "Your account",
    `<div class="card panel">
      <h2>Your account</h2>
      <p class="muted">Session</p>
      <pre id="identity">Loading…</pre>
      <p class="muted">Companies</p>
      <pre id="organizations">Loading…</pre>
      <div class="links"><a href="/">Auth home</a></div>
    </div>`,
    `${APP_SCRIPT}\n${ACCOUNT_SCRIPT}`,
  );
}

export function consentPage(input: {
  clientName: string;
  clientId: string;
  redirectUri: string;
  scope: string;
}): Response {
  return layout(
    "Authorize MCP client",
    `<div class="card panel">
      <h2>Authorize MCP client</h2>
      <p><strong>${escapeHtml(input.clientName)}</strong> wants to use Claw as you.</p>
      <p class="muted">Client ID: <code>${escapeHtml(input.clientId)}</code><br>Redirect URI: <code>${escapeHtml(input.redirectUri)}</code></p>
      <p>Requested scopes: <code id="scope">${escapeHtml(input.scope)}</code></p>
      <p class="hint">Client names and links are self-declared. Check the client ID host and redirect URI before approving.</p>
      <button id="allow" type="button">Allow</button>
      <button id="deny" type="button" class="secondary">Deny</button>
    </div>`,
    `${APP_SCRIPT}\n${CONSENT_SCRIPT}`,
  );
}