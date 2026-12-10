use axum::{
    extract::{Json, Path, State},
    http::HeaderMap,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{
    types::chrono::{DateTime, Utc},
    FromRow, PgPool,
};
use uuid::Uuid;

use crate::{embeddings::generate_embedding, error::AppError, tenant::TenantContext, AppState};

#[derive(Debug, Serialize, Deserialize)]
pub struct IngestRequest {
    pub documents: Vec<DocumentInput>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct DocumentInput {
    pub content: String,
    pub metadata: Option<Value>,
    #[serde(default)]
    pub path: Option<String>,
    #[serde(default)]
    pub chunk_index: Option<i32>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct SearchRequest {
    pub query: String,
    #[serde(default = "default_limit")]
    pub limit: i32,
    #[serde(default)]
    pub min_score: f64,
}

fn default_limit() -> i32 {
    10
}

#[derive(Debug, Serialize, FromRow)]
pub struct SearchResult {
    pub id: Uuid,
    pub content: String,
    pub metadata: Option<Value>,
    pub source_path: String,
    pub chunk_index: i32,
    pub similarity: f64,
}

#[derive(Debug, Serialize, FromRow)]
pub struct Document {
    pub id: Uuid,
    pub content: String,
    pub metadata: Option<Value>,
    pub source_path: String,
    pub chunk_index: i32,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Serialize, FromRow)]
pub struct DocumentSummary {
    pub path: String,
    pub chunks: i64,
    pub ingested_at: DateTime<Utc>,
}

#[derive(Debug)]
pub struct SearchOutcome {
    pub results: Vec<SearchResult>,
    pub best_score: f64,
}

pub async fn ingest_documents(
    state: &AppState,
    tenant_id: &str,
    documents: Vec<DocumentInput>,
) -> Result<usize, AppError> {
    let mut ingested = 0;

    for doc in documents {
        if doc.content.trim().is_empty() {
            return Err(AppError::BadRequest(
                "Document content cannot be empty".to_string(),
            ));
        }
        let embedding = generate_embedding(&doc.content, &state.config).await?;

        sqlx::query(
            r#"
            INSERT INTO documents
                (id, tenant_id, content, embedding, metadata, source_path, chunk_index, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, NOW())
            "#,
        )
        .bind(Uuid::new_v4())
        .bind(tenant_id)
        .bind(doc.content)
        .bind(pgvector::Vector::from(embedding))
        .bind(doc.metadata)
        .bind(doc.path.unwrap_or_default())
        .bind(doc.chunk_index.unwrap_or(0))
        .execute(&state.db)
        .await?;

        ingested += 1;
    }

    state
        .metrics
        .track_storage_operation("ingest", "success")
        .await;
    Ok(ingested)
}

pub async fn delete_source_documents(
    db: &PgPool,
    tenant_id: &str,
    source_path: &str,
) -> Result<(), AppError> {
    sqlx::query("DELETE FROM documents WHERE tenant_id = $1 AND source_path = $2")
        .bind(tenant_id)
        .bind(source_path)
        .execute(db)
        .await?;
    Ok(())
}

pub async fn search_documents(
    state: &AppState,
    tenant_id: &str,
    query: &str,
    limit: i32,
    min_score: f64,
) -> Result<SearchOutcome, AppError> {
    if query.trim().is_empty() {
        return Err(AppError::BadRequest(
            "Search query cannot be empty".to_string(),
        ));
    }
    if !(0.0..=1.0).contains(&min_score) {
        return Err(AppError::BadRequest(
            "min_score must be between 0 and 1".to_string(),
        ));
    }
    let query_embedding = generate_embedding(query, &state.config).await?;
    let rows = sqlx::query_as::<_, SearchResult>(
        r#"
        SELECT
            id,
            content,
            metadata,
            source_path,
            chunk_index,
            1 - (embedding <=> $1) AS similarity
        FROM documents
        WHERE tenant_id = $2
        ORDER BY embedding <=> $1
        LIMIT $3
        "#,
    )
    .bind(pgvector::Vector::from(query_embedding))
    .bind(tenant_id)
    .bind(i64::from(limit.clamp(1, 100)))
    .fetch_all(&state.db)
    .await?;

    let best_score = rows.first().map(|row| row.similarity).unwrap_or(0.0);
    let results = rows
        .into_iter()
        .filter(|row| row.similarity >= min_score)
        .collect();

    state
        .metrics
        .track_storage_operation("search", "success")
        .await;
    Ok(SearchOutcome {
        results,
        best_score,
    })
}

pub async fn document_summaries(
    db: &PgPool,
    tenant_id: &str,
) -> Result<Vec<DocumentSummary>, AppError> {
    let documents = sqlx::query_as::<_, DocumentSummary>(
        r#"
        SELECT
            source_path AS path,
            COUNT(*)::BIGINT AS chunks,
            MAX(created_at) AS ingested_at
        FROM documents
        WHERE tenant_id = $1 AND source_path <> ''
        GROUP BY source_path
        ORDER BY MAX(created_at) DESC
        LIMIT 100
        "#,
    )
    .bind(tenant_id)
    .fetch_all(db)
    .await?;
    Ok(documents)
}

pub async fn ingest_document(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(request): Json<IngestRequest>,
) -> Result<Json<Value>, AppError> {
    let tenant = TenantContext::from_headers(&headers, &state.config)?;
    let ingested = ingest_documents(&state, &tenant.tenant_id, request.documents).await?;
    Ok(Json(serde_json::json!({
        "success": true,
        "ingested": ingested
    })))
}

pub async fn semantic_search(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(request): Json<SearchRequest>,
) -> Result<Json<Vec<SearchResult>>, AppError> {
    let tenant = TenantContext::from_headers(&headers, &state.config)?;
    let outcome = search_documents(
        &state,
        &tenant.tenant_id,
        &request.query,
        request.limit,
        request.min_score,
    )
    .await?;
    Ok(Json(outcome.results))
}

pub async fn list_documents(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<Vec<Document>>, AppError> {
    let tenant = TenantContext::from_headers(&headers, &state.config)?;
    let documents = sqlx::query_as::<_, Document>(
        r#"
        SELECT id, content, metadata, source_path, chunk_index, created_at
        FROM documents
        WHERE tenant_id = $1
        ORDER BY created_at DESC
        LIMIT 100
        "#,
    )
    .bind(&tenant.tenant_id)
    .fetch_all(&state.db)
    .await?;
    Ok(Json(documents))
}

pub async fn get_document(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<Uuid>,
) -> Result<Json<Document>, AppError> {
    let tenant = TenantContext::from_headers(&headers, &state.config)?;
    let document = sqlx::query_as::<_, Document>(
        r#"
        SELECT id, content, metadata, source_path, chunk_index, created_at
        FROM documents
        WHERE id = $1 AND tenant_id = $2
        "#,
    )
    .bind(id)
    .bind(&tenant.tenant_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| AppError::NotFound("Document not found".to_string()))?;
    Ok(Json(document))
}
