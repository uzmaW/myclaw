use axum::{
    extract::{Json, State},
    http::HeaderMap,
};
use bcrypt::{hash, verify, DEFAULT_COST};
use chrono::{Duration, Utc};
use jsonwebtoken::{decode, encode, DecodingKey, EncodingKey, Header, Validation};
use serde::{Deserialize, Serialize};
use sqlx::FromRow;
use uuid::Uuid;

use crate::error::AppError;
use crate::AppState;

#[derive(Debug, Serialize, Deserialize)]
pub struct SignupRequest {
    pub email: String,
    pub password: String,
    pub tenant_name: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct LoginRequest {
    pub email: String,
    pub password: String,
}

#[derive(Debug, Serialize)]
pub struct AuthResponse {
    pub token: String,
    pub user: UserResponse,
}

#[derive(Debug, Serialize)]
pub struct UserResponse {
    pub id: i32,
    pub email: String,
    pub tenant_id: Uuid,
    pub role: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct Claims {
    pub sub: String, // user_id
    pub email: String,
    pub tenant_id: String,
    pub role: String,
    pub exp: i64,
}

#[derive(Debug, FromRow)]
struct UserRow {
    id: i32,
    email: String,
    tenant_id: Uuid,
    role: String,
}

#[derive(Debug, FromRow)]
struct LoginUserRow {
    id: i32,
    email: String,
    password_hash: String,
    tenant_id: Uuid,
    role: String,
}

pub async fn signup(
    State(state): State<AppState>,
    Json(request): Json<SignupRequest>,
) -> Result<Json<AuthResponse>, AppError> {
    // Hash password
    let password_hash = hash(&request.password, DEFAULT_COST)
        .map_err(|e| AppError::Internal(format!("Password hashing failed: {}", e)))?;

    // Create tenant
    let tenant_id = Uuid::new_v4();
    sqlx::query(
        r#"
        INSERT INTO tenants (id, name, status, plan, created_at)
        VALUES ($1, $2, 'active', 'free', NOW())
        "#,
    )
    .bind(tenant_id)
    .bind(&request.tenant_name)
    .execute(&state.db)
    .await?;

    // Create user
    let user = sqlx::query_as::<_, UserRow>(
        r#"
        INSERT INTO users (email, password_hash, tenant_id, role, created_at)
        VALUES ($1, $2, $3, 'owner', NOW())
        RETURNING id, email, tenant_id, role
        "#,
    )
    .bind(&request.email)
    .bind(password_hash)
    .bind(tenant_id)
    .fetch_one(&state.db)
    .await?;

    // Generate JWT token
    let token = generate_token(
        user.id,
        &user.email,
        &user.tenant_id.to_string(),
        &user.role,
        &state.config.jwt_secret,
    )?;

    Ok(Json(AuthResponse {
        token,
        user: UserResponse {
            id: user.id,
            email: user.email,
            tenant_id: user.tenant_id,
            role: user.role,
        },
    }))
}

pub async fn login(
    State(state): State<AppState>,
    Json(request): Json<LoginRequest>,
) -> Result<Json<AuthResponse>, AppError> {
    // Find user
    let user = sqlx::query_as::<_, LoginUserRow>(
        r#"
        SELECT id, email, password_hash, tenant_id, role
        FROM users
        WHERE email = $1
        "#,
    )
    .bind(&request.email)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| AppError::Unauthorized("Invalid credentials".to_string()))?;

    // Verify password
    let valid = verify(&request.password, &user.password_hash)
        .map_err(|e| AppError::Internal(format!("Password verification failed: {}", e)))?;

    if !valid {
        return Err(AppError::Unauthorized("Invalid credentials".to_string()));
    }

    // Generate JWT token
    let token = generate_token(
        user.id,
        &user.email,
        &user.tenant_id.to_string(),
        &user.role,
        &state.config.jwt_secret,
    )?;

    Ok(Json(AuthResponse {
        token,
        user: UserResponse {
            id: user.id,
            email: user.email,
            tenant_id: user.tenant_id,
            role: user.role,
        },
    }))
}

pub async fn me(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<UserResponse>, AppError> {
    let token = extract_token(&headers)?;
    let claims = verify_token(&token, &state.config.jwt_secret)?;

    let user_id = claims
        .sub
        .parse::<i32>()
        .map_err(|_| AppError::Unauthorized("Invalid token".to_string()))?;
    let user = sqlx::query_as::<_, UserRow>(
        r#"
        SELECT id, email, tenant_id, role
        FROM users
        WHERE id = $1
        "#,
    )
    .bind(user_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| AppError::Unauthorized("User not found".to_string()))?;

    Ok(Json(UserResponse {
        id: user.id,
        email: user.email,
        tenant_id: user.tenant_id,
        role: user.role,
    }))
}

fn generate_token(
    user_id: i32,
    email: &str,
    tenant_id: &str,
    role: &str,
    secret: &str,
) -> Result<String, AppError> {
    let expiration = Utc::now()
        .checked_add_signed(Duration::hours(24))
        .ok_or_else(|| AppError::Internal("Failed to calculate expiration".to_string()))?
        .timestamp();

    let claims = Claims {
        sub: user_id.to_string(),
        email: email.to_string(),
        tenant_id: tenant_id.to_string(),
        role: role.to_string(),
        exp: expiration,
    };

    encode(
        &Header::default(),
        &claims,
        &EncodingKey::from_secret(secret.as_ref()),
    )
    .map_err(|e| AppError::Internal(format!("Token generation failed: {}", e)))
}

pub fn verify_token(token: &str, secret: &str) -> Result<Claims, AppError> {
    decode::<Claims>(
        token,
        &DecodingKey::from_secret(secret.as_ref()),
        &Validation::default(),
    )
    .map(|data| data.claims)
    .map_err(|e| AppError::Unauthorized(format!("Invalid token: {}", e)))
}

fn extract_token(headers: &HeaderMap) -> Result<String, AppError> {
    let auth_header = headers
        .get("authorization")
        .and_then(|h| h.to_str().ok())
        .ok_or_else(|| AppError::Unauthorized("Missing authorization header".to_string()))?;

    if let Some(token) = auth_header.strip_prefix("Bearer ") {
        Ok(token.to_string())
    } else {
        Err(AppError::Unauthorized(
            "Invalid authorization header".to_string(),
        ))
    }
}
