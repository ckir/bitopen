use crate::models::{CryptanalyticEvent, DedupConfig};
use lru::LruCache;
use std::num::NonZeroUsize;
use std::sync::Arc;
use tokio::sync::Mutex;

pub struct DedupEngine {
    recent: Arc<Mutex<LruCache<u64, i64>>>,
    config: DedupConfig,
}

impl DedupEngine {
    pub fn new(config: DedupConfig) -> Self {
        let capacity = NonZeroUsize::new(config.max_entries).unwrap();
        Self {
            recent: Arc::new(Mutex::new(LruCache::new(capacity))),
            config,
        }
    }

    pub async fn process(&self, event: CryptanalyticEvent) -> Option<CryptanalyticEvent> {
        let hash = self.compute_simhash(&event);
        let now = chrono::Utc::now().timestamp_millis();

        let mut cache = self.recent.lock().await;

        if let Some(&ts) = cache.get(&hash) {
            if now - ts < self.config.window_ms {
                tracing::debug!(
                    event_id = %event.event_id,
                    "Duplicate event detected, skipping"
                );
                return None;
            }
        }

        cache.put(hash, now);
        Some(event)
    }

    fn compute_simhash(&self, event: &CryptanalyticEvent) -> u64 {
        let content = format!("{} {}", event.title, event.abstract_text);
        simhash::simhash(&content)
    }

    pub async fn clear_expired(&self, older_than_ms: i64) {
        let mut cache = self.recent.lock().await;
        let now = chrono::Utc::now().timestamp_millis();
        // LruCache doesn't have retain, so we rebuild
        let mut new_cache = LruCache::new(
            std::num::NonZeroUsize::new(self.config.max_entries).unwrap()
        );
        for (k, &v) in cache.iter() {
            if now - v < older_than_ms {
                new_cache.put(*k, v);
            }
        }
        *cache = new_cache;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{ClaimType, Source};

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
        assert!(result1.is_some());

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
}