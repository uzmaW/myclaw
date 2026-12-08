use axum::http::HeaderMap;

use crate::{auth::verify_token, config::Config, error::AppError};

#[derive(Debug, Clone)]
pub struct TenantContext {
    pub tenant_id: String,
    pub user_id: String,
    pub role: String,
}

impl TenantContext {
    pub fn new(tenant_id: String, user_id: String, role: String) -> Self {
        Self {
            tenant_id,
            user_id,
            role,
        }
    }

    pub fn is_admin(&self) -> bool {
        self.role == "admin" || self.role == "owner"
    }

    /// Resolve either a Stockroom internal request or a normal CLAW JWT.
    pub fn from_headers(headers: &HeaderMap, config: &Config) -> Result<Self, AppError> {
        let stockroom_company = header(headers, "x-stockroom-company");
        let stockroom_key = header(headers, "x-stockroom-key");

        if stockroom_company.is_some() || stockroom_key.is_some() {
            let expected = config.stockroom_internal_key.as_deref().ok_or_else(|| {
                AppError::Unauthorized("Stockroom authentication is not configured".to_string())
            })?;
            if stockroom_key.as_deref() != Some(expected) {
                return Err(AppError::Unauthorized(
                    "Invalid Stockroom internal key".to_string(),
                ));
            }
            let tenant_id = stockroom_company.ok_or_else(|| {
                AppError::Unauthorized("Missing x-stockroom-company header".to_string())
            })?;
            if tenant_id.is_empty() || tenant_id.len() > 200 {
                return Err(AppError::BadRequest(
                    "Invalid x-stockroom-company header".to_string(),
                ));
            }
            return Ok(Self::new(
                tenant_id,
                header(headers, "x-stockroom-user").unwrap_or_else(|| "stockroom".to_string()),
                header(headers, "x-stockroom-role").unwrap_or_else(|| "member".to_string()),
            ));
        }

        let authorization = header(headers, "authorization")
            .ok_or_else(|| AppError::Unauthorized("Missing authorization header".to_string()))?;
        let token = authorization
            .strip_prefix("Bearer ")
            .ok_or_else(|| AppError::Unauthorized("Invalid authorization header".to_string()))?;
        let claims = verify_token(token, &config.jwt_secret)?;
        Ok(Self::new(claims.tenant_id, claims.sub, claims.role))
    }
}

fn header(headers: &HeaderMap, name: &str) -> Option<String> {
    headers
        .get(name)
        .and_then(|value| value.to_str().ok())
        .map(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderValue;

    fn config() -> Config {
        Config {
            host: "localhost".to_string(),
            port: 8080,
            database_url: String::new(),
            jwt_secret: "test-secret".to_string(),
            openai_api_key: None,
            stripe_secret_key: None,
            redis_url: None,
            embedding_base_url: None,
            embedding_model: "embed".to_string(),
            embedding_dimensions: 1536,
            stockroom_internal_key: Some("internal-test-key".to_string()),
            workspace_root: "./data".to_string(),
        }
    }

    #[test]
    fn resolves_stockroom_tenant() {
        let mut headers = HeaderMap::new();
        headers.insert(
            "x-stockroom-key",
            HeaderValue::from_static("internal-test-key"),
        );
        headers.insert("x-stockroom-company", HeaderValue::from_static("company-a"));
        headers.insert("x-stockroom-user", HeaderValue::from_static("alice"));

        let tenant = TenantContext::from_headers(&headers, &config()).unwrap();
        assert_eq!(tenant.tenant_id, "company-a");
        assert_eq!(tenant.user_id, "alice");
    }

    #[test]
    fn rejects_invalid_stockroom_key() {
        let mut headers = HeaderMap::new();
        headers.insert("x-stockroom-key", HeaderValue::from_static("wrong"));
        headers.insert("x-stockroom-company", HeaderValue::from_static("company-a"));

        assert!(TenantContext::from_headers(&headers, &config()).is_err());
    }
}
