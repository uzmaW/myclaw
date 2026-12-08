use anyhow::{Context, Result};
use serde::Deserialize;
use std::env;

#[derive(Debug, Clone, Deserialize)]
pub struct Config {
    pub host: String,
    pub port: u16,
    pub database_url: String,
    pub jwt_secret: String,
    pub openai_api_key: Option<String>,
    pub stripe_secret_key: Option<String>,
    pub redis_url: Option<String>,
    pub embedding_base_url: Option<String>,
    pub embedding_model: String,
    pub embedding_dimensions: usize,
    pub stockroom_internal_key: Option<String>,
    pub workspace_root: String,
}

impl Config {
    pub fn from_env() -> Result<Self> {
        Ok(Self {
            host: env::var("HOST").unwrap_or_else(|_| "0.0.0.0".to_string()),
            port: env::var("PORT")
                .unwrap_or_else(|_| "8080".to_string())
                .parse()
                .context("Invalid PORT")?,
            database_url: env::var("DATABASE_URL")
                .or_else(|_| env::var("DB_URL"))
                .context("DATABASE_URL or DB_URL must be set")?,
            jwt_secret: env::var("CLAW_SECRET_KEY")
                .or_else(|_| env::var("JWT_SECRET"))
                .context("CLAW_SECRET_KEY or JWT_SECRET must be set")?,
            openai_api_key: env::var("OPENAI_API_KEY").ok(),
            stripe_secret_key: env::var("STRIPE_SECRET_KEY").ok(),
            redis_url: env::var("REDIS_URL").ok(),
            embedding_base_url: env::var("CLAW_EMBED_BASE_URL")
                .or_else(|_| env::var("OPENAI_API_BASE"))
                .ok(),
            embedding_model: env::var("CLAW_EMBED_MODEL_NAME").unwrap_or_else(|_| {
                if env::var("CLAW_EMBED_BASE_URL").is_ok() {
                    "embed".to_string()
                } else {
                    "text-embedding-3-small".to_string()
                }
            }),
            embedding_dimensions: env::var("EMBEDDING_DIMENSIONS")
                .unwrap_or_else(|_| "1536".to_string())
                .parse()
                .context("Invalid EMBEDDING_DIMENSIONS")?,
            stockroom_internal_key: env::var("CLAW_STOCKROOM_INTERNAL_KEY").ok(),
            workspace_root: env::var("CLAW_WORKSPACE").unwrap_or_else(|_| "./data".to_string()),
        })
    }
}
