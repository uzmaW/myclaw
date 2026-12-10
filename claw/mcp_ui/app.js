const { App } = globalThis.MCPApps || {};

const state = {
  app: null,
  connected: false,
  sessionId: null,
  busy: false,
};

const $ = (id) => document.getElementById(id);
const messages = $("messages");
const form = $("chat-form");
const input = $("message");
const sendButton = $("send");

function setStatus(text) {
  $("status").textContent = text;
}

function appendMessage(label, text, kind = "") {
  const article = document.createElement("article");
  article.className = `message ${kind}`.trim();
  const heading = document.createElement("div");
  heading.className = "label";
  heading.textContent = label;
  const body = document.createElement("pre");
  body.textContent = text;
  article.append(heading, body);
  messages.append(article);
  article.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return body;
}

function setBusy(value) {
  state.busy = value;
  sendButton.disabled = value;
  input.disabled = value;
  document.querySelectorAll(".actions button").forEach((button) => {
    button.disabled = value;
  });
  sendButton.textContent = value ? "Working…" : "Send";
}

function resultText(result) {
  const content = Array.isArray(result?.content) ? result.content : [];
  const text = content.map((part) => part?.text || "").filter(Boolean).join("\n");
  const structured = result?.structuredContent || result?.structured_content || {};
  return {
    text: text || structured.text || structured.output || structured.error || "Tool returned no text.",
    structured,
    isError: Boolean(result?.isError || result?.is_error),
  };
}

function showResult(result, label = "Claw") {
  const parsed = resultText(result);
  if (parsed.structured?.session_id != null) {
    state.sessionId = parsed.structured.session_id;
  }
  appendMessage(label, parsed.text, parsed.isError ? "error" : "");
  return parsed;
}

async function callHostTool(name, args = {}) {
  if (!state.app || !state.connected) {
    throw new Error("The MCP host bridge is not connected.");
  }
  const result = await state.app.callServerTool({ name, arguments: args });
  return showResult(result, name === "ask_claw" ? "Claw" : name);
}

async function sendStandalone(message) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ message, session_id: state.sessionId, auto_approve: false }),
  });
  if (!response.ok) {
    throw new Error(`Chat API returned HTTP ${response.status}`);
  }
  if (!response.body) {
    throw new Error("Chat API returned no stream");
  }

  const answer = appendMessage("Claw", "");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  const consume = (line) => {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "start") {
      state.sessionId = event.session_id;
    } else if (event.type === "token") {
      text += event.text || "";
      answer.textContent = text;
    } else if (event.type === "done") {
      state.sessionId = event.session_id ?? state.sessionId;
      text = event.text || text;
      answer.textContent = text;
    } else if (event.type === "error") {
      throw new Error(event.message || "Claw agent error");
    } else if (event.type === "approval_request") {
      appendMessage("Approval required", `Approve ${event.tool} in the main Claw UI, then retry.`, "error");
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";
    lines.forEach(consume);
    if (done) break;
  }
  consume(buffer);
  if (!text) answer.textContent = "Claw returned no answer.";
}

async function submit(message) {
  const clean = message.trim();
  if (!clean || state.busy) return;
  setBusy(true);
  appendMessage("You", clean, "user");
  input.value = "";
  try {
    if (state.connected) {
      const args = { message: clean, auto_approve: false };
      if (state.sessionId != null) args.session_id = state.sessionId;
      await callHostTool("ask_claw", args);
    } else {
      await sendStandalone(clean);
    }
  } catch (error) {
    appendMessage("Error", error?.message || String(error), "error");
  } finally {
    setBusy(false);
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void submit(input.value);
});

document.querySelectorAll(".actions button").forEach((button) => {
  button.addEventListener("click", async () => {
    const tool = button.dataset.tool;
    const prompt = button.dataset.prompt || tool;
    if (!state.connected) {
      input.value = prompt;
      await submit(prompt);
      return;
    }
    setBusy(true);
    try {
      await callHostTool(tool, tool === "list_sessions" ? { limit: 10 } : {});
    } catch (error) {
      appendMessage("Error", error?.message || String(error), "error");
    } finally {
      setBusy(false);
    }
  });
});

async function connectHost() {
  // A direct browser preview has no host iframe. Keep the standalone path
  // usable instead of waiting forever for a postMessage handshake.
  if (window.parent === window) {
    setStatus("Standalone browser");
    return;
  }
  if (!App) {
    setStatus("Bridge unavailable");
    appendMessage("Error", "The vendored MCP Apps bridge could not be loaded.", "error");
    return;
  }
  try {
    const app = new App({ name: "claw-mcp-app", version: "0.1.0" }, {}, { autoResize: true });
    state.app = app;
    app.ontoolinput = (params) => {
      $("connection").textContent = JSON.stringify({ toolInput: params?.arguments || {} }, null, 2);
    };
    app.ontoolresult = (params) => {
      if (!state.busy) showResult(params, "Tool result");
    };
    app.onhostcontextchanged = (params) => {
      if (params?.theme === "dark" || params?.theme === "light") {
        document.documentElement.dataset.theme = params.theme;
      }
    };
    app.onteardown = async () => {
      state.connected = false;
      setStatus("Closed by host");
      return {};
    };
    await app.connect();
    state.connected = true;
    setStatus("MCP host connected");
    const capabilities = app.getHostCapabilities?.() || {};
    $("connection").textContent = JSON.stringify(capabilities, null, 2);
  } catch (error) {
    state.app = null;
    state.connected = false;
    setStatus("Host bridge unavailable");
    appendMessage("Connection", `MCP host handshake failed: ${error?.message || error}. Open this page directly for standalone mode.`, "error");
  }
}

void connectHost();
