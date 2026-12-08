use anyhow::Result;
use axum::{
    extract::{Json, State},
    routing::{get, post},
    Router,
};
use sqlx::{postgres::PgPoolOptions, PgPool};
use std::sync::Arc;
use tower_http::cors::CorsLayer;
use tower_http::trace::TraceLayer;
use tracing::{info, Level};
use tracing_subscriber;

mod auth;
mod config;
mod embeddings;
mod error;
mod mcp;
mod metrics;
mod semantic_search;
mod tenant;
mod tools;

use config::Config;
use error::AppError;
use mcp::McpHandler;
use metrics::MetricsState;

#[derive(Clone)]
pub struct AppState {
    pub db: PgPool,
    pub config: Arc<Config>,
    pub mcp_handler: Arc<McpHandler>,
    pub metrics: Arc<MetricsState>,
}

#[tokio::main]
async fn main() -> Result<()> {
    // Initialize tracing
    tracing_subscriber::fmt()
        .with_max_level(Level::INFO)
        .with_target(false)
        .compact()
        .init();

    info!("Starting CLAW MCP Server");

    // Load configuration
    dotenv::dotenv().ok();
    let config = Arc::new(Config::from_env()?);

    info!("Connecting to PostgreSQL");

    // Create database pool
    let db = PgPoolOptions::new()
        .max_connections(20)
        .connect(&config.database_url)
        .await?;

    info!("Database connected successfully");

    // Run migrations
    sqlx::migrate!("./migrations").run(&db).await?;

    info!("Migrations completed");

    // Initialize MCP handler
    let mcp_handler = Arc::new(McpHandler::new());

    // Initialize metrics
    let metrics = Arc::new(MetricsState::new());

    // Create app state
    let state = AppState {
        db,
        config: Arc::clone(&config),
        mcp_handler,
        metrics,
    };

    // Build router
    let app = Router::new()
        // Health and info
        .route("/", get(root))
        .route("/health", get(health))
        .route("/api/health", get(health))
        .route("/metrics", get(metrics::metrics_handler))
        // MCP endpoints
        .route("/mcp", post(mcp::handle_mcp_request))
        .route("/mcp/sse", get(mcp::handle_mcp_sse))
        // Semantic search (Stockroom compatibility)
        .route("/api/ingest", post(semantic_search::ingest_document))
        .route("/api/search", post(semantic_search::semantic_search))
        .route("/api/documents", get(semantic_search::list_documents))
        .route("/api/documents/:id", get(semantic_search::get_document))
        // CLAW tools
        .route("/api/tools", get(tools::list_tools))
        .route("/api/tools/:name", post(tools::execute_tool))
        // Auth endpoints
        .route("/auth/signup", post(auth::signup))
        .route("/auth/login", post(auth::login))
        .route("/auth/me", get(auth::me))
        // State
        .with_state(state)
        // Middleware
        .layer(CorsLayer::permissive())
        .layer(TraceLayer::new_for_http());

    // Start server
    let addr = format!("{}:{}", config.host, config.port);
    info!("Server listening on http://{}", addr);

    let listener = tokio::net::TcpListener::bind(&addr).await?;
    axum::serve(listener, app).await?;

    Ok(())
}

async fn root() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "service": "claw-mcp-server",
        "version": env!("CARGO_PKG_VERSION"),
        "description": "High-performance MCP server for CLAW and Stockroom",
        "endpoints": {
            "mcp": "/mcp",
            "api": "/api",
            "health": "/health",
            "metrics": "/metrics"
        }
    }))
}

async fn health(State(state): State<AppState>) -> Result<Json<serde_json::Value>, AppError> {
    // Check database
    let db_ok = sqlx::query("SELECT 1").fetch_one(&state.db).await.is_ok();

    let status = if db_ok { "healthy" } else { "unhealthy" };

    Ok(Json(serde_json::json!({
        "status": status,
        "checks": {
            "database": if db_ok { "ok" } else { "failed" }
        }
    })))
}
