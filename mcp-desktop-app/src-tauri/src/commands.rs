use crate::mcp_client::McpClient;
use crate::types::*;
use serde_json::json;
use std::collections::HashMap;
use std::sync::Arc;
use tauri::State;
use tokio::sync::Mutex;
use uuid::Uuid;

pub struct AppState {
    pub clients: Arc<Mutex<HashMap<String, McpClient>>>,
    pub servers: Arc<Mutex<Vec<ServerConfig>>>,
    pub rpc_log: Arc<Mutex<Vec<RpcLogEntry>>>,
}

impl AppState {
    pub fn new() -> Self {
        Self {
            clients: Arc::new(Mutex::new(HashMap::new())),
            servers: Arc::new(Mutex::new(Vec::new())),
            rpc_log: Arc::new(Mutex::new(Vec::new())),
        }
    }
}

#[tauri::command]
pub async fn connect_server(
    state: State<'_, AppState>,
    config: ServerConfig,
) -> Result<String, String> {
    let client = McpClient::new(config.url.clone(), config.token.clone());

    // Try to initialize
    client
        .initialize()
        .await
        .map_err(|e| format!("Failed to initialize: {}", e))?;

    // Store client
    let mut clients = state.clients.lock().await;
    clients.insert(config.id.clone(), client);

    // Store config
    let mut servers = state.servers.lock().await;
    servers.push(config.clone());

    Ok(config.id)
}

#[tauri::command]
pub async fn disconnect_server(
    state: State<'_, AppState>,
    server_id: String,
) -> Result<(), String> {
    let mut clients = state.clients.lock().await;
    clients.remove(&server_id);

    let mut servers = state.servers.lock().await;
    servers.retain(|s| s.id != server_id);

    Ok(())
}

#[tauri::command]
pub async fn list_servers(state: State<'_, AppState>) -> Result<Vec<ServerConfig>, String> {
    let servers = state.servers.lock().await;
    Ok(servers.clone())
}

#[tauri::command]
pub async fn list_tools(
    state: State<'_, AppState>,
    server_id: String,
) -> Result<Vec<McpTool>, String> {
    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let tools = client
        .list_tools()
        .await
        .map_err(|e| e.to_string())?;

    Ok(tools)
}

#[tauri::command]
pub async fn call_tool(
    state: State<'_, AppState>,
    server_id: String,
    tool_name: String,
    arguments: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let start = std::time::Instant::now();
    let log_id = Uuid::new_v4().to_string();

    // Log request
    {
        let mut log = state.rpc_log.lock().await;
        log.push(RpcLogEntry {
            id: log_id.clone(),
            timestamp: chrono::Utc::now().to_rfc3339(),
            method: format!("tools/call: {}", tool_name),
            request: json!({ "name": tool_name, "arguments": arguments }),
            response: None,
            error: None,
            duration_ms: None,
        });
    }

    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let result = client
        .call_tool(&tool_name, arguments)
        .await;

    let duration_ms = start.elapsed().as_millis() as u64;

    // Update log
    {
        let mut log = state.rpc_log.lock().await;
        if let Some(entry) = log.iter_mut().find(|e| e.id == log_id) {
            entry.duration_ms = Some(duration_ms);
            match &result {
                Ok(res) => entry.response = Some(res.clone()),
                Err(e) => entry.error = Some(e.to_string()),
            }
        }
    }

    result.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn list_resources(
    state: State<'_, AppState>,
    server_id: String,
) -> Result<Vec<McpResource>, String> {
    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let resources = client
        .list_resources()
        .await
        .map_err(|e| e.to_string())?;

    Ok(resources)
}

#[tauri::command]
pub async fn read_resource(
    state: State<'_, AppState>,
    server_id: String,
    uri: String,
) -> Result<serde_json::Value, String> {
    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let content = client
        .read_resource(&uri)
        .await
        .map_err(|e| e.to_string())?;

    Ok(content)
}

#[tauri::command]
pub async fn list_prompts(
    state: State<'_, AppState>,
    server_id: String,
) -> Result<Vec<McpPrompt>, String> {
    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let prompts = client
        .list_prompts()
        .await
        .map_err(|e| e.to_string())?;

    Ok(prompts)
}

#[tauri::command]
pub async fn get_prompt(
    state: State<'_, AppState>,
    server_id: String,
    prompt_name: String,
    arguments: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let clients = state.clients.lock().await;
    let client = clients
        .get(&server_id)
        .ok_or("Server not connected")?;

    let prompt = client
        .get_prompt(&prompt_name, arguments)
        .await
        .map_err(|e| e.to_string())?;

    Ok(prompt)
}

#[tauri::command]
pub async fn get_rpc_log(state: State<'_, AppState>) -> Result<Vec<RpcLogEntry>, String> {
    let log = state.rpc_log.lock().await;
    Ok(log.clone())
}

#[tauri::command]
pub async fn clear_rpc_log(state: State<'_, AppState>) -> Result<(), String> {
    let mut log = state.rpc_log.lock().await;
    log.clear();
    Ok(())
}
