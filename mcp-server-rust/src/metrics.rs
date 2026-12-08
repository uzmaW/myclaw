use axum::{
    extract::State,
    response::{IntoResponse, Response},
};
use prometheus::{
    opts, register_counter_with_registry, register_histogram_with_registry, Counter, Encoder,
    Histogram, Registry, TextEncoder,
};
use std::sync::Arc;

use crate::AppState;

pub struct MetricsState {
    registry: Arc<Registry>,
    http_requests_total: Counter,
    http_request_duration: Histogram,
    storage_operations_total: Counter,
}

impl MetricsState {
    pub fn new() -> Self {
        let registry = Registry::new();

        let http_requests_total = register_counter_with_registry!(
            opts!("http_requests_total", "Total HTTP requests"),
            registry
        )
        .unwrap();

        let http_request_duration = register_histogram_with_registry!(
            "http_request_duration_seconds",
            "HTTP request duration in seconds",
            registry
        )
        .unwrap();

        let storage_operations_total = register_counter_with_registry!(
            opts!("storage_operations_total", "Total storage operations"),
            registry
        )
        .unwrap();

        Self {
            registry: Arc::new(registry),
            http_requests_total,
            http_request_duration,
            storage_operations_total,
        }
    }

    pub async fn track_http_request(&self) {
        self.http_requests_total.inc();
    }

    pub async fn track_http_duration(&self, duration: f64) {
        self.http_request_duration.observe(duration);
    }

    pub async fn track_storage_operation(&self, _operation: &str, _status: &str) {
        self.storage_operations_total.inc();
    }

    pub fn gather_metrics(&self) -> String {
        let encoder = TextEncoder::new();
        let metric_families = self.registry.gather();

        let mut buffer = vec![];
        encoder.encode(&metric_families, &mut buffer).unwrap();

        String::from_utf8(buffer).unwrap()
    }
}

pub async fn metrics_handler(State(state): State<AppState>) -> Response {
    let metrics = state.metrics.gather_metrics();

    ([("content-type", "text/plain; version=0.0.4")], metrics).into_response()
}
