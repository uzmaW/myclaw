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
  if (!response.ok) throw new Error(data.error_description || data.message || data.error || ("HTTP " + response.status));
  return data;
}
function showError(error) {
  const node = $("error");
  node.textContent = error?.message || String(error);
  node.hidden = false;
}
function redirect(data) {
  if (data.url) { location.href = data.url; return true; }
  if (data.redirect && data.url) { location.href = data.url; return true; }
  return false;
}
async function continueOAuth() {
  if (!oauthQuery) { location.href = "/account"; return; }
  const data = await api("/oauth2/continue", { postLogin: true, oauth_query: oauthQuery });
  if (!redirect(data)) location.href = "/account";
}
`;

const ACCOUNT_SCRIPT = String.raw`
async function loadAccount() {
  try {
    const session = await api("/get-session", null, "GET");
    $("identity").textContent = JSON.stringify(session, null, 2);
    const orgs = await api("/organization/list", null, "GET");
    $("organizations").textContent = orgs.map((org) => org.name + " (" + org.slug + ") — " + org.id).join("\n") || "No organizations yet";
  } catch (error) { showError(error); }
}
void loadAccount();
`;

const ORGANIZATION_SCRIPT = String.raw`
async function loadOrganizations() {
  try {
    const orgs = await api("/organization/list", null, "GET");
    const list = $("org-list");
    list.replaceChildren();
    for (const org of orgs) {
      const button = document.createElement("button");
      button.textContent = "Use " + org.name;
      button.addEventListener("click", async () => {
        try {
          await api("/organization/set-active", { organizationId: org.id });
          await continueOAuth();
        } catch (error) { showError(error); }
      });
      list.append(button);
    }
  } catch (error) { showError(error); }
}
$("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const name = $("org-name").value.trim();
    const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "company";
    const created = await api("/organization/create", { name, slug });
    const org = created.organization || created;
    await api("/organization/set-active", { organizationId: org.id });
    await continueOAuth();
  } catch (error) { showError(error); }
});
void loadOrganizations();
`;

function layout(title: string, body: string, script = APP_SCRIPT): Response {
	return new Response(
		`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title} · Claw Auth</title><style>body{max-width:680px;margin:40px auto;padding:0 18px;font:15px/1.5 system-ui;background:#f5f7fb;color:#182236}main{background:white;border:1px solid #dbe2ef;border-radius:14px;padding:24px}h1{margin-top:0}label{display:block;margin:14px 0 5px;font-weight:600}input{width:100%;padding:10px;border:1px solid #b8c3d6;border-radius:8px;box-sizing:border-box}button{display:inline-block;margin:8px 8px 0 0;padding:10px 14px;border:0;border-radius:8px;background:#3157d5;color:white;cursor:pointer}button.secondary{background:#e8edff;color:#182236}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eef2f8;padding:12px;border-radius:8px}.muted{color:#63708a}.error{color:#a52a3a}</style></head><body><main>${body}<p id="error" class="error" hidden></p></main><script>${script}</script></body></html>`,
		{ headers: { "content-type": "text/html; charset=utf-8" } },
	);
}

export function homePage(): Response {
	return layout(
		"Claw Auth",
		`<h1>Claw Auth</h1><p>OAuth 2.1, CIMD and organization-aware identity for the Claw MCP server.</p><p><a href="/sign-in">Sign in or create an account</a></p><p class="muted">Authorization metadata: <code>/.well-known/oauth-authorization-server</code><br>Protected resource metadata: <code>/.well-known/oauth-protected-resource</code></p>`,
	);
}

export function signInPage(): Response {
	const script = String.raw`
$("sign-in").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const data = await api("/sign-in/email", { email: $("email").value, password: $("password").value, oauth_query: oauthQuery });
    if (!redirect(data)) await continueOAuth();
  } catch (error) { showError(error); }
});
$("sign-up").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const data = await api("/sign-up/email", { name: $("name").value, email: $("new-email").value, password: $("new-password").value, oauth_query: oauthQuery });
    if (!redirect(data)) await continueOAuth();
  } catch (error) { showError(error); }
});
`;
	return layout(
		"Sign in",
		`<h1>Sign in</h1><form id="sign-in"><label for="email">Email</label><input id="email" type="email" required autocomplete="email"><label for="password">Password</label><input id="password" type="password" required autocomplete="current-password"><button type="submit">Sign in</button></form><hr><h2>Create an account</h2><form id="sign-up"><label for="name">Name</label><input id="name" required autocomplete="name"><label for="new-email">Email</label><input id="new-email" type="email" required autocomplete="email"><label for="new-password">Password (at least 8 characters)</label><input id="new-password" type="password" minlength="8" required autocomplete="new-password"><button type="submit">Create account</button></form>`,
		`${APP_SCRIPT}\n${script}`,
	);
}

export function organizationPage(): Response {
	return layout(
		"Choose a company",
		`<h1>Choose your company</h1><p>Your token will be scoped to the company you choose. Your role is checked again on every MCP request.</p><div id="org-list"></div><hr><h2>Create a company</h2><form id="create-form"><label for="org-name">Company name</label><input id="org-name" required><button type="submit">Create and continue</button></form>`,
		`${APP_SCRIPT}\n${ORGANIZATION_SCRIPT}`,
	);
}

export function accountPage(): Response {
	return layout(
		"Account",
		`<h1>Your account</h1><p class="muted">Session</p><pre id="identity">Loading…</pre><p class="muted">Companies</p><pre id="organizations">Loading…</pre><p><a href="/">Home</a></p>`,
		`${APP_SCRIPT}\n${ACCOUNT_SCRIPT}`,
	);
}

export function consentPage(input: {
	clientName: string;
	clientId: string;
	redirectUri: string;
	scope: string;
}): Response {
	const script = String.raw`
async function decide(accept) {
  try {
    const scope = $("scope").textContent;
    const data = await api("/oauth2/consent", { accept, scope, oauth_query: oauthQuery });
    if (!redirect(data)) location.href = "/account";
  } catch (error) { showError(error); }
}
$("allow").addEventListener("click", () => void decide(true));
$("deny").addEventListener("click", () => void decide(false));
`;
	const escape = (value: string) =>
		value.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);
	return layout(
		"Authorize MCP client",
		`<h1>Authorize MCP client</h1><p><strong>${escape(input.clientName)}</strong> wants to use Claw as you.</p><p class="muted">Client ID: <code>${escape(input.clientId)}</code><br>Redirect URI: <code>${escape(input.redirectUri)}</code></p><p>Requested scopes: <code id="scope">${escape(input.scope)}</code></p><p>Client names and links are self-declared. Check the client ID host and redirect URI before approving.</p><button id="allow" type="button">Allow</button><button id="deny" class="secondary" type="button">Deny</button>`,
		`${APP_SCRIPT}\n${script}`,
	);
}
