use crate::types::*;
use anyhow::Result;
use reqwest::Client;
use serde_json::json;
use std::time::{Duration, Instant};

pub struct McpClient {
    client: Client,
    base_url: String,
    token: Option<String>,
    request_id: std::sync::atomic::AtomicI64,
}

impl McpClient {
    pub fn new(url: String, token: Option<String>) -> Self {
        let client = Client::builder()
            .timeout(Duration::from_secs(30))
            .build()
            .unwrap();

        Self {
            client,
            base_url: url,
            token,
            request_id: std::sync::atomic::AtomicI64::new(1),
        }
    }

    fn next_id(&self) -> i64 {
        self.request_id
            .fetch_add(1, std::sync::atomic::Ordering::SeqCst)
    }

    async fn send_request(
        &self,
        method: &str,
        params: serde_json::Value,
    ) -> Result<JsonRpcResponse> {
        let id = self.next_id();
        let request = JsonRpcRequest {
            jsonrpc: "2.0".to_string(),
            id,
            method: method.to_string(),
            params,
        };

        let mut req = self.client.post(&self.base_url).json(&request);

        if let Some(token) = &self.token {
            req = req.header("Authorization", format!("Bearer {}", token));
        }

        req = req
            .header("Content-Type", "application/json")
            .header("Accept", "application/json, text/event-stream")
            .header("MCP-Protocol-Version", "2026-07-28");

        let response = req.send().await?;
        let body: JsonRpcResponse = response.json().await?;

        Ok(body)
    }

    pub async fn initialize(&self) -> Result<serde_json::Value> {
        let params = json!({
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {
                    "name": "mcp-desktop-app",
                    "version": "0.1.0"
                },
                "io.modelcontextprotocol/clientCapabilities": {}
            }
        });

        let response = self.send_request("initialize", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("Initialize failed: {}", error.message);
        }

        Ok(response.result.unwrap_or(json!({})))
    }

    pub async fn list_tools(&self) -> Result<Vec<McpTool>> {
        let params = json!({
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        let response = self.send_request("tools/list", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("List tools failed: {}", error.message);
        }

        let result = response.result.unwrap_or(json!({}));
        let tools: Vec<McpTool> = serde_json::from_value(
            result.get("tools").cloned().unwrap_or(json!([]))
        )?;

        Ok(tools)
    }

    pub async fn call_tool(
        &self,
        name: &str,
        arguments: serde_json::Value,
    ) -> Result<serde_json::Value> {
        let params = json!({
            "name": name,
            "arguments": arguments,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        let response = self.send_request("tools/call", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("Tool call failed: {}", error.message);
        }

        Ok(response.result.unwrap_or(json!({})))
    }

    pub async fn list_resources(&self) -> Result<Vec<McpResource>> {
        let params = json!({
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        let response = self.send_request("resources/list", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("List resources failed: {}", error.message);
        }

        let result = response.result.unwrap_or(json!({}));
        let resources: Vec<McpResource> = serde_json::from_value(
            result.get("resources").cloned().unwrap_or(json!([]))
        )?;

        Ok(resources)
    }

    pub async fn read_resource(&self, uri: &str) -> Result<serde_json::Value> {
        let params = json!({
            "uri": uri,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        let response = self.send_request("resources/read", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("Read resource failed: {}", error.message);
        }

        Ok(response.result.unwrap_or(json!({})))
    }

    pub async fn list_prompts(&self) -> Result<Vec<McpPrompt>> {
        let params = json!({
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        let response = self.send_request("prompts/list", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("List prompts failed: {}", error.message);
        }

        let result = response.result.unwrap_or(json!({}));
        let prompts: Vec<McpPrompt> = serde_json::from_value(
            result.get("prompts").cloned().unwrap_or(json!([]))
        )?;

        Ok(prompts)
    }

    pub async fn get_prompt(
        &self,
        name: &str,
        arguments: Option<serde_json::Value>,
    ) -> Result<serde_json::Value> {
        let mut params = json!({
            "name": name,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28"
            }
        });

        if let Some(args) = arguments {
            params["arguments"] = args;
        }

        let response = self.send_request("prompts/get", params).await?;

        if let Some(error) = response.error {
            anyhow::bail!("Get prompt failed: {}", error.message);
        }

        Ok(response.result.unwrap_or(json!({})))
    }
}
