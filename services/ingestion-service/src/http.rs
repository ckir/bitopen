use crate::kafka_producer::EventProducer;
use anyhow::Result;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tracing::{debug, warn};

#[derive(Default)]
pub struct Metrics {
    pub events_ingested: AtomicU64,
    pub events_deduplicated: AtomicU64,
    pub events_failed: AtomicU64,
    pub poll_errors: AtomicU64,
}

impl Metrics {
    pub fn render_prometheus(&self) -> String {
        format!(
            "# HELP ingestion_events_ingested_total Total events sent to Kafka\n\
             # TYPE ingestion_events_ingested_total counter\n\
             ingestion_events_ingested_total {}\n\
             # HELP ingestion_events_deduplicated_total Total duplicate events skipped\n\
             # TYPE ingestion_events_deduplicated_total counter\n\
             ingestion_events_deduplicated_total {}\n\
             # HELP ingestion_events_failed_total Total events failed to send\n\
             # TYPE ingestion_events_failed_total counter\n\
             ingestion_events_failed_total {}\n\
             # HELP ingestion_poll_errors_total Total source polling errors\n\
             # TYPE ingestion_poll_errors_total counter\n\
             ingestion_poll_errors_total {}\n",
            self.events_ingested.load(Ordering::Relaxed),
            self.events_deduplicated.load(Ordering::Relaxed),
            self.events_failed.load(Ordering::Relaxed),
            self.poll_errors.load(Ordering::Relaxed),
        )
    }
}

pub async fn serve_http(
    addr: &str,
    producer: Option<Arc<EventProducer>>,
    metrics: Arc<Metrics>,
) -> Result<()> {
    let listener = TcpListener::bind(addr).await?;
    serve_listener(listener, producer, metrics).await
}

pub async fn serve_listener(
    listener: TcpListener,
    producer: Option<Arc<EventProducer>>,
    metrics: Arc<Metrics>,
) -> Result<()> {
    loop {
        let (stream, _) = listener.accept().await?;
        let producer = producer.clone();
        let metrics = metrics.clone();
        tokio::spawn(async move {
            if let Err(e) = handle_connection(stream, producer, metrics).await {
                debug!(error = %e, "HTTP connection error");
            }
        });
    }
}

async fn handle_connection(
    mut stream: TcpStream,
    producer: Option<Arc<EventProducer>>,
    metrics: Arc<Metrics>,
) -> Result<()> {
    let (reader, mut writer) = stream.split();
    let mut buf_reader = BufReader::new(reader);
    let mut request_line = String::new();
    if buf_reader.read_line(&mut request_line).await? == 0 {
        return Ok(());
    }

    let path = request_line
        .split_whitespace()
        .nth(1)
        .unwrap_or("/");

    let (status, content_type, body) = match path {
        "/health" => (200, "application/json", r#"{"status":"ok"}"#.to_string()),
        "/ready" => match producer.as_deref() {
            Some(p) => match p.check_ready() {
                Ok(()) => (200, "application/json", r#"{"status":"ready"}"#.to_string()),
                Err(e) => {
                    warn!(error = %e, "Readiness check failed");
                    (
                        503,
                        "application/json",
                        format!(r#"{{"status":"not_ready","error":"{}"}}"#, e),
                    )
                }
            },
            None => (503, "application/json", r#"{"status":"not_ready"}"#.to_string()),
        },
        "/metrics" => (
            200,
            "text/plain; version=0.0.4",
            metrics.render_prometheus(),
        ),
        _ => (404, "text/plain", "Not Found".to_string()),
    };

    let status_text = match status {
        200 => "OK",
        404 => "Not Found",
        503 => "Service Unavailable",
        _ => "Internal Server Error",
    };

    let response = format!(
        "HTTP/1.1 {status} {status_text}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    writer.write_all(response.as_bytes()).await?;
    writer.flush().await?;
    Ok(())
}
