"""MCP surface tests — no model, no database."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastmcp import Client
from fastmcp.server.auth import RemoteAuthProvider

from claw.config import Settings
from claw.mcp_auth import RemoteIdentityVerifier
from claw.mcp_server import (
    AGENT_OUTPUT_SCHEMA,
    APP_RESOURCE_URI,
    TOOL_OUTPUT_SCHEMA,
    create_mcp,
)
from claw.tools.base import get_tools


def _server(tmp_path: Path):
    return create_mcp(Settings(workspace=tmp_path))


def test_mcp_exposes_registry_tools_and_agent(tmp_path: Path):
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            tools = await client.list_tools()
            names = {tool.name for tool in tools}
            assert names == {entry.name for entry in get_tools()} | {
                "ask_claw",
                "claw_identity",
                "open_claw_app",
            }

            by_name = {tool.name: tool for tool in tools}
            for entry in get_tools():
                assert by_name[entry.name].inputSchema == entry.parameters
                assert by_name[entry.name].outputSchema == TOOL_OUTPUT_SCHEMA

            agent = by_name["ask_claw"]
            assert agent.inputSchema["required"] == ["message"]
            assert agent.inputSchema["properties"]["auto_approve"]["default"] is False
            assert agent.outputSchema == AGENT_OUTPUT_SCHEMA

    asyncio.run(main())


def test_mcp_can_call_safe_tools(tmp_path: Path):
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            wrote = await client.call_tool(
                "write_file", {"path": "outputs/hi.md", "content": "# hi"}
            )
            assert wrote.is_error is False
            assert wrote.structured_content["ok"] is True

            read = await client.call_tool("read_file", {"path": "outputs/hi.md"})
            assert read.is_error is False
            assert "# hi" in read.content[0].text

            listed = await client.call_tool("list_files", {})
            assert listed.is_error is False
            assert "outputs/" in listed.content[0].text
            assert listed.structured_content["data"]["count"] >= 1

    asyncio.run(main())


def test_mcp_privileged_tool_denied_without_approval(tmp_path: Path):
    server = _server(tmp_path)
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "gone.txt").write_text("x", encoding="utf-8")

    async def main():
        async with Client(server) as client:
            result = await client.call_tool(
                "delete_file", {"path": "outputs/gone.txt"}, raise_on_error=False
            )
            assert result.is_error is True
            assert "denied" in result.content[0].text.lower()
            assert (tmp_path / "outputs" / "gone.txt").exists()

    asyncio.run(main())


def test_mcp_registry_risk_is_reflected_in_annotations(tmp_path: Path):
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            assert tools["list_files"].annotations.readOnlyHint is True
            assert tools["read_file"].annotations.readOnlyHint is True
            assert tools["write_file"].annotations.destructiveHint is True
            assert tools["run_shell"].annotations.destructiveHint is True
            assert tools["send_email"].annotations.openWorldHint is True
            assert tools["ask_claw"].annotations.destructiveHint is True
            assert tools["claw_identity"].annotations.readOnlyHint is True
            assert tools["open_claw_app"].annotations.readOnlyHint is True

    asyncio.run(main())


def test_mcp_static_token_auth_assigns_tenant(tmp_path: Path):
    server = create_mcp(
        Settings(
            workspace=tmp_path,
            mcp_token="test-secret",
            mcp_tenant="acme",
            mcp_auth_issuer="",
            mcp_identity_url="",
            mcp_public_url="",
            _env_file=None,
        )
    )

    async def main():
        token = await server.auth.verify_token("test-secret")
        assert token is not None
        assert token.claims["tenant"] == "acme"
        assert await server.auth.verify_token("wrong") is None

    asyncio.run(main())


def test_remote_identity_verifier_maps_worker_claims():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer good-token"
        return httpx.Response(
            200,
            json={
                "user_id": "user-1",
                "tenant": "org-1",
                "organization_id": "org-1",
                "role": "admin",
                "client_id": "claude",
                "scopes": ["openid", "mcp:tools"],
                "expires_at": 4_000_000_000,
            },
        )

    verifier = RemoteIdentityVerifier(
        "https://auth.example/identity",
        transport=httpx.MockTransport(handler),
    )
    token = asyncio.run(verifier.verify_token("good-token"))
    assert token is not None
    assert token.subject == "user-1"
    assert token.client_id == "claude"
    assert token.scopes == ["openid", "mcp:tools"]
    assert token.claims["tenant"] == "org-1"
    assert token.claims["role"] == "admin"


def test_remote_identity_verifier_rejects_bad_identity():
    async def forbidden(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    verifier = RemoteIdentityVerifier(
        "https://auth.example/identity",
        transport=httpx.MockTransport(forbidden),
    )
    assert asyncio.run(verifier.verify_token("bad-token")) is None

    async def missing_scope(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "user_id": "user-1",
                "tenant": "org-1",
                "role": "member",
                "scopes": ["openid"],
            },
        )

    verifier = RemoteIdentityVerifier(
        "https://auth.example/identity",
        transport=httpx.MockTransport(missing_scope),
    )
    assert asyncio.run(verifier.verify_token("good-token")) is None


def test_mcp_oauth_configuration_builds_remote_provider(tmp_path: Path):
    server = create_mcp(
        Settings(
            workspace=tmp_path,
            mcp_auth_issuer="https://auth.example/api/auth",
            mcp_public_url="https://claw.example",
        )
    )
    assert isinstance(server.auth, RemoteAuthProvider)
    assert [str(item) for item in server.auth.authorization_servers] == [
        "https://auth.example/api/auth"
    ]


def test_mcp_oauth_metadata_and_challenge(tmp_path: Path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    server = create_mcp(
        Settings(
            workspace=tmp_path,
            mcp_auth_issuer="https://auth.example/api/auth",
            mcp_public_url="https://claw.example",
        )
    )
    mcp_app = server.http_app(path="/mcp")
    app = FastAPI(lifespan=mcp_app.lifespan)
    app.mount("/", mcp_app)

    with TestClient(app) as client:
        metadata = client.get("/.well-known/oauth-protected-resource/mcp")
        assert metadata.status_code == 200
        body = metadata.json()
        assert body["resource"] == "https://claw.example/mcp"
        assert body["authorization_servers"] == ["https://auth.example/api/auth"]

        challenge = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2026-07-28",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
        )
        assert challenge.status_code == 401
        assert "resource_metadata=" in challenge.headers["www-authenticate"]


def test_mcp_identity_is_anonymous_without_auth(tmp_path: Path):
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            result = await client.call_tool("claw_identity", {})
            assert result.is_error is False
            assert result.structured_content["data"]["tenant"] == "default"
            assert result.structured_content["data"]["authenticated"] is False

    asyncio.run(main())


def test_mcp_privileged_tool_can_be_approved(tmp_path: Path):
    server = _server(tmp_path)
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "gone.txt").write_text("x", encoding="utf-8")

    async def approve(message, response_type, params, context):
        return True

    async def main():
        async with Client(server, elicitation_handler=approve) as client:
            result = await client.call_tool(
                "delete_file", {"path": "outputs/gone.txt"}, raise_on_error=False
            )
            assert result.is_error is False
            assert "Deleted" in result.content[0].text
            assert not (tmp_path / "outputs" / "gone.txt").exists()

    asyncio.run(main())


def test_ask_claw_returns_agent_answer(tmp_path: Path, monkeypatch):
    class FakeAgent:
        def __init__(self, ctx=None, auto_approve=False):
            self.ctx = ctx

        async def run(self, message, session_id=None):
            self.ctx.session_id = session_id or 7
            yield {
                "type": "done",
                "session_id": self.ctx.session_id,
                "text": f"echo: {message}",
                "steps": 1,
            }

    from claw import mcp_server

    monkeypatch.setattr(mcp_server, "Agent", FakeAgent)
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            result = await client.call_tool("ask_claw", {"message": "hello"})
            assert result.is_error is False
            assert result.content[0].text == "echo: hello"
            assert result.structured_content["ok"] is True
            assert result.structured_content["text"] == "echo: hello"
            assert result.structured_content["session_id"] == 7

    asyncio.run(main())


def test_mcp_exposes_workspace_resources_and_prompts(tmp_path: Path):
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "hello.md").write_text("# hi\n", encoding="utf-8")
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            resources = {str(item.uri) for item in await client.list_resources()}
            assert {"claw://workspace", "claw://skills"} <= resources

            templates = {
                item.uriTemplate for item in await client.list_resource_templates()
            }
            assert {
                "claw://workspace/{path*}",
                "claw://sessions/{session_id}",
                "claw://skills/{name}",
            } <= templates

            workspace = await client.read_resource("claw://workspace")
            assert "uploads/hello.md" in workspace[0].text
            assert workspace[0].mimeType == "application/json"

            file = await client.read_resource("claw://workspace/uploads/hello.md")
            assert file[0].text == "# hi\n"
            assert file[0].mimeType == "text/markdown"

            skills = await client.read_resource("claw://skills")
            assert "csv-analysis" in skills[0].text

            prompts = {item.name for item in await client.list_prompts()}
            assert {
                "summarize-workspace",
                "analyze-csv",
                "grounded-answer",
                "ask-claw",
            } <= prompts

            prompt = await client.get_prompt(
                "analyze-csv", {"path": "uploads/hello.md", "question": "what changed?"}
            )
            text = prompt.messages[0].content.text
            assert "uploads/hello.md" in text
            assert "what changed?" in text

    asyncio.run(main())


def test_mcp_apps_ui_resource_and_entry_tool(tmp_path: Path):
    server = _server(tmp_path)

    async def main():
        async with Client(server) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            entry = tools["open_claw_app"]
            assert entry.meta["ui"]["resourceUri"] == APP_RESOURCE_URI
            assert entry.meta["ui"]["visibility"] == ["model"]

            opened = await client.call_tool("open_claw_app", {})
            assert opened.is_error is False
            assert opened.structured_content["data"]["resource_uri"] == APP_RESOURCE_URI
            assert "ui://claw/app" in opened.content[0].text

            resources = {str(item.uri): item for item in await client.list_resources()}
            assert APP_RESOURCE_URI in resources
            assert resources[APP_RESOURCE_URI].mimeType == "text/html;profile=mcp-app"

            html = await client.read_resource(APP_RESOURCE_URI)
            text = html[0].text
            assert html[0].mimeType == "text/html;profile=mcp-app"
            assert "<title>Claw MCP App</title>" in text
            assert "globalThis.MCPApps" in text
            assert "callServerTool" in text
            assert "ask_claw" in text
            assert "@modelcontextprotocol/sdk/shared/protocol.js" not in text
            assert "/*__MCP_APP_MODULE__*/" not in text

    asyncio.run(main())


def test_existing_web_ui_and_mcp_app_preview_coexist(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from claw.config import get_settings

    monkeypatch.setenv("CLAW_WORKSPACE", str(tmp_path))
    get_settings.cache_clear()
    from claw.web.app import app

    with TestClient(app) as client:
        root = client.get("/")
        preview = client.get("/mcp-app")
        assert root.status_code == 200
        assert preview.status_code == 200
        assert "globalThis.MCPApps" not in root.text
        assert "<title>Claw MCP App</title>" in preview.text
        assert "globalThis.MCPApps" in preview.text
    get_settings.cache_clear()
