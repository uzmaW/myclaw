use crate::config::Config;
use crate::error::AppError;
use async_openai::{
    config::OpenAIConfig,
    types::{CreateEmbeddingRequestArgs, EmbeddingInput},
    Client,
};
use std::sync::Arc;

pub async fn generate_embedding(text: &str, config: &Arc<Config>) -> Result<Vec<f32>, AppError> {
    if config.openai_api_key.is_none() && config.embedding_base_url.is_none() {
        return Err(AppError::Internal(
            "Configure OPENAI_API_KEY or CLAW_EMBED_BASE_URL for embeddings".to_string(),
        ));
    }

    let mut provider = OpenAIConfig::new();
    if let Some(api_key) = &config.openai_api_key {
        provider = provider.with_api_key(api_key);
    }
    if let Some(base_url) = &config.embedding_base_url {
        provider = provider.with_api_base(base_url);
    }
    let client = Client::with_config(provider);

    let request = CreateEmbeddingRequestArgs::default()
        .model(&config.embedding_model)
        .input(EmbeddingInput::String(text.to_string()))
        .build()
        .map_err(|e| AppError::Internal(format!("Failed to build embedding request: {}", e)))?;

    let response = client
        .embeddings()
        .create(request)
        .await
        .map_err(|e| AppError::Internal(format!("OpenAI API error: {}", e)))?;

    let mut embedding = response
        .data
        .first()
        .ok_or_else(|| AppError::Internal("No embedding returned".to_string()))?
        .embedding
        .clone();

    if embedding.len() > config.embedding_dimensions {
        return Err(AppError::Internal(format!(
            "Embedding has {} dimensions; configured maximum is {}",
            embedding.len(),
            config.embedding_dimensions
        )));
    }
    // Zero-padding preserves cosine similarity and lets CLAW's 384-dimensional
    // local model share the default 1536-dimensional pgvector column.
    embedding.resize(config.embedding_dimensions, 0.0);

    Ok(embedding)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    #[ignore] // Requires OPENAI_API_KEY
    async fn test_generate_embedding() {
        let config = Arc::new(Config {
            host: "localhost".to_string(),
            port: 8080,
            database_url: "".to_string(),
            jwt_secret: "test".to_string(),
            openai_api_key: std::env::var("OPENAI_API_KEY").ok(),
            stripe_secret_key: None,
            redis_url: None,
            embedding_base_url: None,
            embedding_model: "text-embedding-3-small".to_string(),
            embedding_dimensions: 1536,
            stockroom_internal_key: None,
            workspace_root: "./data".to_string(),
        });

        let result = generate_embedding("hello world", &config).await;
        assert!(result.is_ok());

        let embedding = result.unwrap();
        assert_eq!(embedding.len(), 1536); // text-embedding-3-small dimension
    }
}
