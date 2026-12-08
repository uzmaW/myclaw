use axum::{
    extract::{Json, State},
    http::HeaderMap,
    response::sse::{Event, Sse},
};
use futures::stream::{self, Stream};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::convert::Infallible;

use crate::{
    error::AppError,
    semantic_search::{ingest_documents, DocumentInput},
    tenant::TenantContext,
    tools::{
        stockroom_rag_documents, stockroom_rag_ingest, stockroom_rag_search, ToolExecutionResponse,
    },
    AppState,
};

#[derive(Clone, Default)]
pub struct McpHandler;

impl McpHandler {
    pub fn new() -> Self {
        Self
    }

    pub async fn handle_request(
        &self,
        request: McpRequest,
        state: &AppState,
        tenant: Option<TenantContext>,
    ) -> Result<McpResponse, AppError> {
        match request.method.as_str() {
            "initialize" => Ok(McpResponse {
                result: json!({
                    "protocolVersion": "2025-03-26",
                    "capabilities": {
                        "tools": {},
                        "resources": {},
                        "prompts": {}
                    },
                    "serverInfo": {
                        "name": "claw-mcp-server",
                        "version": env!("CARGO_PKG_VERSION")
                    }
                }),
            }),
            "ping" => Ok(McpResponse { result: json!({}) }),
            "notifications/initialized" => Ok(McpResponse { result: json!({}) }),
            "tools/list" => self.list_tools().await,
            "tools/call" => {
                let tenant = tenant.ok_or_else(|| {
                    AppError::Unauthorized("Tool calls require authentication".to_string())
                })?;
                self.call_tool(state, &tenant, request.params).await
            }
            "resources/list" => self.list_resources().await,
            "resources/read" => self.read_resource(request.params).await,
            "prompts/list" => self.list_prompts().await,
            _ => Err(AppError::BadRequest(format!(
                "Unknown method: {}",
                request.method
            ))),
        }
    }

    async fn list_tools(&self) -> Result<McpResponse, AppError> {
        let tools = vec![
            Tool {
                name: "ingest_documents".to_string(),
                description: "Ingest workspace files or supplied documents for semantic search"
                    .to_string(),
                input_schema: json!({
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "recursive": {"type": "boolean", "default": true},
                        "documents": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "content": {"type": "string"},
                                    "metadata": {"type": "object"},
                                    "path": {"type": "string"},
                                    "chunk_index": {"type": "integer"}
                                },
                                "required": ["content"]
                            }
                        }
                    }
                }),
            },
            Tool {
                name: "semantic_search".to_string(),
                description: "Search the authenticated tenant's documents by meaning".to_string(),
                input_schema: json!({
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
                        "minScore": {"type": "number", "default": 0.7}
                    },
                    "required": ["query"]
                }),
            },
            Tool {
                name: "list_knowledge_documents".to_string(),
                description: "List documents ingested for the authenticated tenant".to_string(),
                input_schema: json!({"type": "object", "properties": {}}),
            },
        ];

        Ok(McpResponse {
            result: json!({"tools": tools}),
        })
    }

    async fn call_tool(
        &self,
        state: &AppState,
        tenant: &TenantContext,
        params: Option<Value>,
    ) -> Result<McpResponse, AppError> {
        let params = params.ok_or_else(|| AppError::BadRequest("Missing params".to_string()))?;
        let tool_name = params["name"]
            .as_str()
            .ok_or_else(|| AppError::BadRequest("Missing tool name".to_string()))?;
        let arguments = params["arguments"].clone();

        let response = match tool_name {
            "ingest_documents" => {
                if arguments.get("path").is_some() {
                    stockroom_rag_ingest(state, tenant, arguments).await?
                } else {
                    let documents: Vec<DocumentInput> =
                        serde_json::from_value(arguments["documents"].clone()).map_err(|_| {
                            AppError::BadRequest(
                                "Provide path or a valid documents array".to_string(),
                            )
                        })?;
                    let count = ingest_documents(state, &tenant.tenant_id, documents).await?;
                    ToolExecutionResponse {
                        ok: true,
                        output: format!("Ingested {} document chunk(s)", count),
                        data: Some(json!({"ingested": count, "chunks": count})),
                    }
                }
            }
            "semantic_search" => stockroom_rag_search(state, tenant, arguments).await?,
            "list_knowledge_documents" => stockroom_rag_documents(state, tenant).await?,
            _ => return Err(AppError::BadRequest(format!("Unknown tool: {}", tool_name))),
        };

        Ok(McpResponse {
            result: mcp_tool_result(response),
        })
    }

    async fn list_resources(&self) -> Result<McpResponse, AppError> {
        Ok(McpResponse {
            result: json!({"resources": []}),
        })
    }

    async fn read_resource(&self, _params: Option<Value>) -> Result<McpResponse, AppError> {
        Ok(McpResponse {
            result: json!({"contents": []}),
        })
    }

    async fn list_prompts(&self) -> Result<McpResponse, AppError> {
        Ok(McpResponse {
            result: json!({"prompts": []}),
        })
    }
}

fn mcp_tool_result(response: ToolExecutionResponse) -> Value {
    json!({
        "content": [{"type": "text", "text": response.output}],
        "structuredContent": response.data,
        "isError": !response.ok,
    })
}

#[derive(Debug, Deserialize)]
pub struct McpRequest {
    pub jsonrpc: String,
    pub id: Option<Value>,
    pub method: String,
    pub params: Option<Value>,
}

#[derive(Debug, Serialize)]
pub struct McpResponse {
    pub result: Value,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct Tool {
    name: String,
    description: String,
    input_schema: Value,
}

pub async fn handle_mcp_request(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(request): Json<McpRequest>,
) -> Result<Json<Value>, AppError> {
    let id = request.id.clone();
    let tenant = if request.method == "tools/call" {
        Some(TenantContext::from_headers(&headers, &state.config)?)
    } else {
        None
    };
    let response = state
        .mcp_handler
        .handle_request(request, &state, tenant)
        .await?;

    Ok(Json(json!({
        "jsonrpc": "2.0",
        "id": id,
        "result": response.result
    })))
}

pub async fn handle_mcp_sse(
    State(_state): State<AppState>,
) -> Sse<impl Stream<Item = Result<Event, Infallible>>> {
    let stream = stream::once(async { Ok(Event::default().data("Connected to CLAW MCP Server")) });
    Sse::new(stream)
}
