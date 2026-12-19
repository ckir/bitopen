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
    let dedup = DedupEngine::new(config);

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
    let dedup = DedupEngine::new(config);

    let event1 = create_test_event("Title One", "Abstract one");
    let event2 = create_test_event("Title Two", "Abstract two");

    let result1 = dedup.process(event1).await;
    assert!(result1.is_some());

    let result2 = dedup.process(event2).await;
    assert!(result2.is_some(), "Different events should not be deduplicated");
}

#[tokio::test]
async fn test_deduplication_respects_time_window() {
    let mut config = DedupConfig::default();
    config.window_ms = 100; // Very short window for testing
    let dedup = DedupEngine::new(config);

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