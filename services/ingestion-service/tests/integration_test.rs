use ingestion_service::{DedupEngine, DedupConfig, models::{CryptanalyticEvent, ClaimType, Source}};
use uuid::Uuid;

fn create_test_event(title: &str, abstract_text: &str) -> CryptanalyticEvent {
    CryptanalyticEvent::new(
        Source::Arxiv,
        title.to_string(),
        abstract_text.to_string(),
        vec!["Test Author".to_string()],
        "https://example.com/test".to_string(),
        chrono::Utc::now().timestamp_millis(),
        vec!["secp256k1".to_string()],
        ClaimType::BoundImprovement,
        Some(2.0),
        Some(3.46),
    )
}

#[tokio::test]
async fn test_deduplication_removes_duplicates() {
    let config = DedupConfig::default();
    let dedup = DedupEngine::new(config).unwrap();

    let event1 = create_test_event("Same Title", "Same abstract");
    let event2 = create_test_event("Same Title", "Same abstract");

    let result1 = dedup.process(event1).await;
    assert!(result1.is_some(), "First event should pass");

    let result2 = dedup.process(event2).await;
    assert!(result2.is_none(), "Duplicate should return None");
}

#[tokio::test]
async fn test_different_events_not_deduplicated() {
    let config = DedupConfig::default();
    let dedup = DedupEngine::new(config).unwrap();

    let mut event1 = create_test_event("Title One", "Abstract one");
    event1.url = "https://example.com/1".to_string();
    let mut event2 = create_test_event("Title Two", "Abstract two");
    event2.url = "https://example.com/2".to_string();

    let result1 = dedup.process(event1).await;
    assert!(result1.is_some());

    let result2 = dedup.process(event2).await;
    assert!(result2.is_some(), "Different events should not be deduplicated");
}

#[tokio::test]
async fn test_deduplication_respects_time_window() {
    let mut config = DedupConfig::default();
    config.window_ms = 100; // Very short window for testing
    let dedup = DedupEngine::new(config).unwrap();

    let event1 = create_test_event("Same Title", "Same abstract");
    let result1 = dedup.process(event1).await;
    assert!(result1.is_some());

    // Wait for window to expire
    tokio::time::sleep(std::time::Duration::from_millis(150)).await;

    let event2 = create_test_event("Same Title", "Same abstract");
    let result2 = dedup.process(event2).await;
    assert!(result2.is_some(), "After window expiry, should not be deduplicated");
}

#[tokio::test]
async fn test_event_creation_has_unique_id() {
    let event1 = create_test_event("Test", "Abstract");
    let event2 = create_test_event("Test", "Abstract");

    assert_ne!(event1.event_id, event2.event_id, "Each event should have unique ID");
    assert!(!event1.event_id.is_nil());
    assert!(!event2.event_id.is_nil());
}

#[tokio::test]
async fn test_event_has_required_fields() {
    let event = create_test_event("Test Title", "Test Abstract");

    assert!(!event.title.is_empty());
    assert!(!event.abstract_text.is_empty());
    assert!(event.published_at > 0);
    assert!(!event.curves.is_empty());
    assert!(!event.authors.is_empty());
}

#[tokio::test]
async fn test_hamming_distance_threshold() {
    let config = DedupConfig::default();
    assert_eq!(config.max_hamming_distance, 3);
    assert_eq!(config.window_ms, 604_800_000);
    let dedup = DedupEngine::new(config).unwrap();

    let base_text = "Efficient elliptic curve discrete logarithm computation on secp256k1 using baby-step giant-step and Pollard rho";
    let e1 = CryptanalyticEvent::new(
        Source::Arxiv,
        "Fast ECDLP on secp256k1".to_string(),
        base_text.to_string(),
        vec!["Alice".to_string()],
        "https://example.com/e1".to_string(),
        chrono::Utc::now().timestamp_millis(),
        vec!["secp256k1".to_string()],
        ClaimType::BoundImprovement,
        Some(2.0),
        Some(3.0),
    );
    let e2 = CryptanalyticEvent::new(
        Source::Arxiv,
        "Fast ECDLP on secp256k1".to_string(),
        base_text.to_string(),
        vec!["Alice".to_string()],
        "https://example.com/e2".to_string(),
        chrono::Utc::now().timestamp_millis(),
        vec!["secp256k1".to_string()],
        ClaimType::BoundImprovement,
        Some(2.0),
        Some(3.0),
    );
    let h1 = dedup.compute_simhash(&e1);
    let h2 = dedup.compute_simhash(&e2);
    assert!((h1 ^ h2).count_ones() <= 3);

    dedup.record(&e1).await;
    assert!(dedup.is_duplicate(&e2).await, "Hamming distance <= 3 should be deduplicated");

    let e3 = CryptanalyticEvent::new(
        Source::Arxiv,
        "Post-quantum lattice reduction with BKZ-2.0".to_string(),
        "Completely unrelated abstract about ML-KEM and NTRU lattices".to_string(),
        vec!["Bob".to_string()],
        "https://example.com/e3".to_string(),
        chrono::Utc::now().timestamp_millis(),
        vec!["ML-KEM".to_string()],
        ClaimType::BoundImprovement,
        None,
        None,
    );
    let h3 = dedup.compute_simhash(&e3);
    assert!((h1 ^ h3).count_ones() >= 10);
    assert!(!dedup.is_duplicate(&e3).await, "Hamming distance >= 10 should not be deduplicated");
}

#[tokio::test]
async fn test_dedup_recorded_only_after_ack() {
    let dedup = DedupEngine::new(DedupConfig::default()).unwrap();
    let event = create_test_event("Unacked Event", "Should not be recorded on send failure");

    assert!(!dedup.is_duplicate(&event).await);
    // Simulate failed producer.send_event: do NOT call dedup.record(&event).
    assert!(!dedup.is_duplicate(&event).await, "Unrecorded event must not be marked duplicate");

    // Simulate successful producer.send_event: call dedup.record(&event).
    dedup.record(&event).await;
    assert!(dedup.is_duplicate(&event).await, "Recorded event must be marked duplicate");
}

#[test]
fn test_dedup_max_entries_zero_returns_err() {
    let mut config = DedupConfig::default();
    config.max_entries = 0;
    assert!(DedupEngine::new(config).is_err());
}

#[test]
fn test_rate_limiter_rejects_non_positive_rate() {
    assert!(ingestion_service::RateLimiter::new(0.0, 1).is_err());
    assert!(ingestion_service::RateLimiter::new(-1.5, 1).is_err());
    assert!(ingestion_service::RateLimiter::new(f64::NAN, 1).is_err());
    assert!(ingestion_service::RateLimiter::new(1.0, 1).is_ok());
}

#[tokio::test]
async fn test_http_health_returns_200() {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let metrics = std::sync::Arc::new(ingestion_service::http::Metrics::default());

    tokio::spawn(async move {
        let _ = ingestion_service::http::serve_listener(listener, None, metrics).await;
    });

    let resp = reqwest::get(format!("http://{addr}/health")).await.unwrap();
    assert_eq!(resp.status(), reqwest::StatusCode::OK);
}

#[test]
fn test_github_empty_token_omits_authorization() {
    let headers_none = ingestion_service::github::GithubClient::build_default_headers(None).unwrap();
    assert!(!headers_none.contains_key(reqwest::header::AUTHORIZATION));

    let headers_empty = ingestion_service::github::GithubClient::build_default_headers(Some("   ")).unwrap();
    assert!(!headers_empty.contains_key(reqwest::header::AUTHORIZATION));

    let headers_valid = ingestion_service::github::GithubClient::build_default_headers(Some("ghp_test")).unwrap();
    assert!(headers_valid.contains_key(reqwest::header::AUTHORIZATION));
}

#[test]
fn test_arxiv_uses_https_and_submitted_date_range() {
    let url = ingestion_service::arxiv::ArxivClient::build_query_url(
        "cs.CR",
        "20261201",
        "20261202",
        50,
    );
    assert!(url.starts_with("https://export.arxiv.org/api/query?"));
    assert!(url.contains("submittedDate:[202612010000+TO+202612022359]"));
}

#[tokio::test]
async fn test_response_body_over_10_mib_rejected() {
    use tokio::io::AsyncWriteExt;

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();

    tokio::spawn(async move {
        if let Ok((mut stream, _)) = listener.accept().await {
            let over_limit = ingestion_service::MAX_RESPONSE_BYTES + 1;
            let resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Length: {over_limit}\r\nConnection: close\r\n\r\n"
            );
            let _ = stream.write_all(resp.as_bytes()).await;
        }
    });

    let resp = reqwest::get(format!("http://{addr}/")).await.unwrap();
    let res = ingestion_service::read_response_bytes_limited(resp).await;
    assert!(res.is_err(), "Response > 10 MiB should be rejected");
}
