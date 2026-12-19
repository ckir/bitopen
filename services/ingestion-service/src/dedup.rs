use crate::models::{CryptanalyticEvent, DedupConfig};
use anyhow::{anyhow, Result};
use lru::LruCache;
use std::num::NonZeroUsize;
use std::sync::Arc;
use tokio::sync::Mutex;

pub struct DedupEngine {
    recent: Arc<Mutex<LruCache<u64, i64>>>,
    canonical_urls: Arc<Mutex<LruCache<String, i64>>>,
    config: DedupConfig,
}

impl DedupEngine {
    pub fn new(config: DedupConfig) -> Result<Self> {
        let capacity = NonZeroUsize::new(config.max_entries)
            .ok_or_else(|| anyhow!("dedup max_entries must be greater than 0"))?;
        Ok(Self {
            recent: Arc::new(Mutex::new(LruCache::new(capacity))),
            canonical_urls: Arc::new(Mutex::new(LruCache::new(capacity))),
            config,
        })
    }

    pub async fn is_duplicate(&self, event: &CryptanalyticEvent) -> bool {
        let now = chrono::Utc::now().timestamp_millis();
        let canonical = Self::canonicalize_url(&event.url);
        if !canonical.is_empty() {
            let mut urls = self.canonical_urls.lock().await;
            if let Some(&ts) = urls.get(&canonical) {
                if now - ts < self.config.window_ms {
                    tracing::debug!(
                        event_id = %event.event_id,
                        url = %canonical,
                        "Duplicate canonical URL/DOI detected, skipping"
                    );
                    return true;
                }
            }
        }

        let hash = self.compute_simhash(event);
        let cache = self.recent.lock().await;
        for (&existing_hash, &ts) in cache.iter() {
            if now - ts < self.config.window_ms
                && (existing_hash ^ hash).count_ones() <= self.config.max_hamming_distance
            {
                tracing::debug!(
                    event_id = %event.event_id,
                    hamming = (existing_hash ^ hash).count_ones(),
                    "Near-duplicate event detected, skipping"
                );
                return true;
            }
        }

        false
    }

    pub async fn record(&self, event: &CryptanalyticEvent) {
        let now = chrono::Utc::now().timestamp_millis();
        let canonical = Self::canonicalize_url(&event.url);
        if !canonical.is_empty() {
            let mut urls = self.canonical_urls.lock().await;
            urls.put(canonical, now);
        }

        let hash = self.compute_simhash(event);
        let mut cache = self.recent.lock().await;
        cache.put(hash, now);
    }

    pub async fn process(&self, event: CryptanalyticEvent) -> Option<CryptanalyticEvent> {
        if self.is_duplicate(&event).await {
            return None;
        }
        self.record(&event).await;
        Some(event)
    }

    fn canonicalize_url(url: &str) -> String {
        url.trim().trim_end_matches('/').to_lowercase()
    }

    pub fn compute_simhash(&self, event: &CryptanalyticEvent) -> u64 {
        let content = format!("{} {}", event.title, event.abstract_text);
        simhash::simhash(&content)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{ClaimType, Source};

    fn create_test_event(title: &str, abstract_text: &str, url: &str) -> CryptanalyticEvent {
        CryptanalyticEvent::new(
            Source::Arxiv,
            title.to_string(),
            abstract_text.to_string(),
            vec!["Test Author".to_string()],
            url.to_string(),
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

        let event1 = create_test_event("Same Title", "Same abstract", "https://example.com/1");
        let event2 = create_test_event("Same Title", "Same abstract", "https://example.com/2");

        let result1 = dedup.process(event1).await;
        assert!(result1.is_some());

        let result2 = dedup.process(event2).await;
        assert!(result2.is_none(), "Duplicate should return None");
    }

    #[tokio::test]
    async fn test_different_events_not_deduplicated() {
        let config = DedupConfig::default();
        let dedup = DedupEngine::new(config).unwrap();

        let event1 = create_test_event("Title One", "Abstract one", "https://example.com/1");
        let event2 = create_test_event("Title Two", "Abstract two", "https://example.com/2");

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

        let event1 = create_test_event("Same Title", "Same abstract", "https://example.com/1");
        let result1 = dedup.process(event1).await;
        assert!(result1.is_some());

        // Wait for window to expire
        tokio::time::sleep(std::time::Duration::from_millis(150)).await;

        let event2 = create_test_event("Same Title", "Same abstract", "https://example.com/1");
        let result2 = dedup.process(event2).await;
        assert!(result2.is_some(), "After window expiry, should not be deduplicated");
    }
}
