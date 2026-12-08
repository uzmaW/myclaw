use axum::{
    extract::{Json, Path as AxumPath, State},
    http::HeaderMap,
};
use serde::Serialize;
use serde_json::{json, Value};
use std::path::{Component, Path, PathBuf};

use crate::{
    error::AppError,
    semantic_search::{
        delete_source_documents, document_summaries, ingest_documents, search_documents,
        DocumentInput,
    },
    tenant::TenantContext,
    AppState,
};

const MAX_SOURCE_FILES: usize = 100;
const MAX_SOURCE_BYTES: u64 = 1_000_000;
const CHUNK_CHARS: usize = 800;

#[derive(Debug, Serialize)]
pub struct ToolInfo {
    pub name: String,
    pub description: String,
    pub parameters: Value,
}

#[derive(Debug, Serialize)]
pub struct ToolExecutionResponse {
    pub ok: bool,
    pub output: String,
    pub data: Option<Value>,
}

pub async fn list_tools(State(_state): State<AppState>) -> Result<Json<Vec<ToolInfo>>, AppError> {
    let tools = vec![
        ToolInfo {
            name: "read_file".to_string(),
            description: "Read file contents".to_string(),
            parameters: json!({
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"]
            }),
        },
        ToolInfo {
            name: "write_file".to_string(),
            description: "Write content to file".to_string(),
            parameters: json!({
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"}
                },
                "required": ["path", "content"]
            }),
        },
        ToolInfo {
            name: "list_files".to_string(),
            description: "List files in directory".to_string(),
            parameters: json!({
                "type": "object",
                "properties": {"path": {"type": "string", "default": "."}}
            }),
        },
        ToolInfo {
            name: "rag_ingest".to_string(),
            description: "Ingest workspace text documents for tenant-scoped semantic search"
                .to_string(),
            parameters: json!({
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "recursive": {"type": "boolean", "default": true}
                },
                "required": ["path"]
            }),
        },
        ToolInfo {
            name: "rag_search".to_string(),
            description: "Search the authenticated tenant's knowledge base".to_string(),
            parameters: json!({
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 5},
                    "min_score": {"type": "number", "default": 0.7}
                },
                "required": ["query"]
            }),
        },
        ToolInfo {
            name: "rag_documents".to_string(),
            description: "List the authenticated tenant's ingested documents".to_string(),
            parameters: json!({"type": "object", "properties": {}}),
        },
    ];

    Ok(Json(tools))
}

pub async fn execute_tool(
    State(state): State<AppState>,
    AxumPath(tool_name): AxumPath<String>,
    headers: HeaderMap,
    Json(request): Json<Value>,
) -> Result<Json<ToolExecutionResponse>, AppError> {
    // CLAW wraps arguments; Stockroom sends the argument object directly.
    let arguments = request.get("arguments").cloned().unwrap_or(request);

    let response = match tool_name.as_str() {
        "read_file" => execute_read_file(arguments).await?,
        "write_file" => execute_write_file(arguments).await?,
        "list_files" => execute_list_files(arguments).await?,
        "rag_ingest" | "rag_search" | "rag_documents" => {
            let tenant = TenantContext::from_headers(&headers, &state.config)?;
            match tool_name.as_str() {
                "rag_ingest" => stockroom_rag_ingest(&state, &tenant, arguments).await?,
                "rag_search" => stockroom_rag_search(&state, &tenant, arguments).await?,
                _ => stockroom_rag_documents(&state, &tenant).await?,
            }
        }
        _ => return Err(AppError::BadRequest(format!("Unknown tool: {}", tool_name))),
    };
    Ok(Json(response))
}

async fn execute_read_file(args: Value) -> Result<ToolExecutionResponse, AppError> {
    let path = required_string(&args, "path")?;
    let content = tokio::fs::read_to_string(&path)
        .await
        .map_err(|e| AppError::Internal(format!("Failed to read file: {}", e)))?;

    Ok(ToolExecutionResponse {
        ok: true,
        output: format!("Read {} bytes from {}", content.len(), path),
        data: Some(json!({"content": content})),
    })
}

async fn execute_write_file(args: Value) -> Result<ToolExecutionResponse, AppError> {
    let path = required_string(&args, "path")?;
    let content = required_string(&args, "content")?;
    tokio::fs::write(&path, &content)
        .await
        .map_err(|e| AppError::Internal(format!("Failed to write file: {}", e)))?;

    Ok(ToolExecutionResponse {
        ok: true,
        output: format!("Wrote {} bytes to {}", content.len(), path),
        data: None,
    })
}

async fn execute_list_files(args: Value) -> Result<ToolExecutionResponse, AppError> {
    let path = args.get("path").and_then(Value::as_str).unwrap_or(".");
    let mut entries = tokio::fs::read_dir(path)
        .await
        .map_err(|e| AppError::Internal(format!("Failed to read directory: {}", e)))?;
    let mut files = Vec::new();
    while let Some(entry) = entries
        .next_entry()
        .await
        .map_err(|e| AppError::Internal(format!("Failed to read directory entry: {}", e)))?
    {
        files.push(entry.file_name().to_string_lossy().to_string());
    }

    Ok(ToolExecutionResponse {
        ok: true,
        output: format!("Found {} files in {}", files.len(), path),
        data: Some(json!({"files": files})),
    })
}

pub async fn stockroom_rag_ingest(
    state: &AppState,
    tenant: &TenantContext,
    args: Value,
) -> Result<ToolExecutionResponse, AppError> {
    let requested_path = required_string(&args, "path")?;
    let recursive = args
        .get("recursive")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let root = std::fs::canonicalize(&state.config.workspace_root)
        .map_err(|e| AppError::BadRequest(format!("Workspace is not available: {}", e)))?;
    let target = resolve_workspace_path(&root, &requested_path)?;
    let candidates = collect_source_files(&target, recursive)?;

    let mut ingested = 0;
    let mut skipped = 0;
    let mut failed = 0;
    let mut chunks_written = 0;
    let mut names = Vec::new();

    for path in candidates {
        if !is_supported_text_file(&path) {
            skipped += 1;
            continue;
        }
        let canonical = match std::fs::canonicalize(&path) {
            Ok(path) if path.starts_with(&root) => path,
            _ => {
                failed += 1;
                continue;
            }
        };
        let metadata = match std::fs::metadata(&canonical) {
            Ok(metadata) if metadata.len() <= MAX_SOURCE_BYTES => metadata,
            _ => {
                skipped += 1;
                continue;
            }
        };
        let _ = metadata;
        let relative = canonical
            .strip_prefix(&root)
            .unwrap_or(&canonical)
            .to_string_lossy()
            .to_string();
        let content = match tokio::fs::read_to_string(&canonical).await {
            Ok(content) => content,
            Err(_) => {
                failed += 1;
                continue;
            }
        };
        let documents: Vec<DocumentInput> = chunk_text(&content, CHUNK_CHARS)
            .into_iter()
            .enumerate()
            .map(|(index, chunk)| DocumentInput {
                content: chunk,
                metadata: Some(json!({"ingested_by": tenant.user_id})),
                path: Some(relative.clone()),
                chunk_index: Some(index as i32),
            })
            .collect();
        if documents.is_empty() {
            skipped += 1;
            continue;
        }

        delete_source_documents(&state.db, &tenant.tenant_id, &relative).await?;
        let count = documents.len();
        ingest_documents(state, &tenant.tenant_id, documents).await?;
        ingested += 1;
        chunks_written += count;
        names.push(relative);
    }

    let ok = ingested > 0 || (failed == 0 && skipped > 0);
    Ok(ToolExecutionResponse {
        ok,
        output: if ingested > 0 {
            format!("Ingested {} file(s): {}", ingested, names.join(", "))
        } else {
            format!(
                "No documents ingested ({} skipped, {} failed)",
                skipped, failed
            )
        },
        data: Some(json!({
            "ingested": ingested,
            "skipped": skipped,
            "failed": failed,
            "chunks": chunks_written,
        })),
    })
}

pub async fn stockroom_rag_search(
    state: &AppState,
    tenant: &TenantContext,
    args: Value,
) -> Result<ToolExecutionResponse, AppError> {
    let query = required_string(&args, "query")?;
    let limit = args.get("limit").and_then(Value::as_i64).unwrap_or(5) as i32;
    let min_score = args
        .get("min_score")
        .or_else(|| args.get("minScore"))
        .and_then(Value::as_f64)
        .unwrap_or(0.7);
    let outcome = search_documents(state, &tenant.tenant_id, &query, limit, min_score).await?;
    let passages: Vec<Value> = outcome
        .results
        .into_iter()
        .map(|result| {
            json!({
                "path": result.source_path,
                "chunk_index": result.chunk_index,
                "content": result.content,
                "score": result.similarity,
                "metadata": result.metadata,
            })
        })
        .collect();
    let abstained = passages.is_empty();
    let output = if abstained {
        "No relevant documents".to_string()
    } else {
        format!("Found {} passages", passages.len())
    };

    Ok(ToolExecutionResponse {
        ok: true,
        output,
        data: Some(json!({
            "passages": passages,
            "abstained": abstained,
            "best_score": outcome.best_score,
            "min_score": min_score,
        })),
    })
}

pub async fn stockroom_rag_documents(
    state: &AppState,
    tenant: &TenantContext,
) -> Result<ToolExecutionResponse, AppError> {
    let documents = document_summaries(&state.db, &tenant.tenant_id).await?;
    let total = documents.len();
    Ok(ToolExecutionResponse {
        ok: true,
        output: format!("{} document(s)", total),
        data: Some(json!({
            "documents": documents,
            "total": total,
        })),
    })
}

fn required_string(args: &Value, name: &str) -> Result<String, AppError> {
    args.get(name)
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .map(str::to_string)
        .ok_or_else(|| AppError::BadRequest(format!("Missing {}", name)))
}

fn resolve_workspace_path(root: &Path, requested: &str) -> Result<PathBuf, AppError> {
    let relative = Path::new(requested);
    if relative.is_absolute()
        || relative.components().any(|part| {
            matches!(
                part,
                Component::ParentDir | Component::RootDir | Component::Prefix(_)
            )
        })
    {
        return Err(AppError::BadRequest(
            "RAG paths must stay inside the workspace".to_string(),
        ));
    }
    let target = std::fs::canonicalize(root.join(relative))
        .map_err(|e| AppError::BadRequest(format!("Invalid workspace path: {}", e)))?;
    if !target.starts_with(root) {
        return Err(AppError::BadRequest(
            "RAG paths must stay inside the workspace".to_string(),
        ));
    }
    Ok(target)
}

fn collect_source_files(target: &Path, recursive: bool) -> Result<Vec<PathBuf>, AppError> {
    if target.is_file() {
        return Ok(vec![target.to_path_buf()]);
    }
    let mut pending = vec![target.to_path_buf()];
    let mut files = Vec::new();
    while let Some(directory) = pending.pop() {
        let entries = std::fs::read_dir(directory)
            .map_err(|e| AppError::BadRequest(format!("Cannot read source directory: {}", e)))?;
        for entry in entries {
            let path = entry
                .map_err(|e| AppError::BadRequest(format!("Cannot read source entry: {}", e)))?
                .path();
            if path.is_dir() {
                if recursive {
                    pending.push(path);
                }
            } else if path.is_file() {
                files.push(path);
                if files.len() > MAX_SOURCE_FILES {
                    return Err(AppError::BadRequest(format!(
                        "RAG ingestion is limited to {} files",
                        MAX_SOURCE_FILES
                    )));
                }
            }
        }
    }
    files.sort();
    Ok(files)
}

fn is_supported_text_file(path: &Path) -> bool {
    path.extension()
        .and_then(|extension| extension.to_str())
        .map(|extension| {
            matches!(
                extension.to_ascii_lowercase().as_str(),
                "txt"
                    | "md"
                    | "csv"
                    | "json"
                    | "jsonl"
                    | "log"
                    | "xml"
                    | "html"
                    | "htm"
                    | "yaml"
                    | "yml"
            )
        })
        .unwrap_or(false)
}

fn chunk_text(content: &str, max_chars: usize) -> Vec<String> {
    let mut chunks = Vec::new();
    let mut current = String::new();
    for character in content.chars() {
        current.push(character);
        if current.chars().count() == max_chars {
            chunks.push(current);
            current = String::new();
        }
    }
    if !current.trim().is_empty() {
        chunks.push(current);
    }
    chunks
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chunks_utf8_without_losing_content() {
        let chunks = chunk_text(&"é".repeat(10), 4);
        assert_eq!(chunks, vec!["éééé", "éééé", "éé"]);
    }

    #[test]
    fn supports_text_sources_only() {
        assert!(is_supported_text_file(Path::new("sales.csv")));
        assert!(is_supported_text_file(Path::new("notes.md")));
        assert!(!is_supported_text_file(Path::new("binary.pdf")));
    }
}
