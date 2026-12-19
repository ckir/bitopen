use crate::models::{ClaimType, CryptanalyticEvent, NistConfig, Source};
use crate::rate_limiter::RateLimiter;
use anyhow::{Context, Result};
use chrono::Utc;
use reqwest::Client;
use std::sync::Arc;
use tracing::{debug, info, warn};

pub struct NistClient {
    client: Client,
    rate_limiter: Arc<RateLimiter>,
    config: NistConfig,
}

impl NistClient {
    pub fn new(config: NistConfig) -> Result<Self> {
        let client = Client::builder()
            .timeout(std::time::Duration::from_secs(30))
            .user_agent("crypto-risk-ingestion/0.1")
            .build()?;

        let rate_limiter = Arc::new(RateLimiter::new(
            config.rate_limit_per_sec,
            3,
        ));

        Ok(Self {
            client,
            rate_limiter,
            config,
        })
    }

    pub async fn fetch_recent(&self) -> Result<Vec<CryptanalyticEvent>> {
        if !self.config.enabled {
            return Ok(vec![]);
        }

        debug!("Fetching from NIST mailing list: {}", self.config.mailing_list_url);

        self.rate_limiter.until_ready().await;

        let response = self.client.get(&self.config.mailing_list_url).send().await
            .context("Failed to fetch from NIST")?;

        if !response.status().is_success() {
            warn!("NIST mailing list returned status: {}", response.status());
            return Ok(vec![]);
        }

        let html = response.text().await
            .context("Failed to read NIST response")?;

        let events = self.parse_mailing_list(&html).await;

        info!("Fetched {} events from NIST", events.len());
        Ok(events)
    }

    async fn parse_mailing_list(&self, html: &str) -> Vec<CryptanalyticEvent> {
        let mut events = Vec::new();

        for line in html.lines() {
            if line.contains("pqc-forum") || line.contains("PQC") || line.contains("post-quantum") {
                if let Some(event) = self.extract_event(line) {
                    events.push(event);
                }
            }
        }

        events
    }

    fn extract_event(&self, line: &str) -> Option<CryptanalyticEvent> {
        let title = line.trim().to_string();
        if title.len() < 10 {
            return None;
        }

        let url = self.config.mailing_list_url.clone();
        let abstract_text = format!("NIST PQC mailing list entry: {}", title);
        let published_at = Utc::now().timestamp_millis();

        let curves = self.extract_curves(&title, &abstract_text);
        let claim_type = ClaimType::NistMilestone;
        let (claimed_constant, previous_constant) = (None, None);

        Some(CryptanalyticEvent::new(
            Source::Nist,
            title,
            abstract_text,
            vec!["NIST".to_string()],
            url,
            published_at,
            curves,
            claim_type,
            claimed_constant,
            previous_constant,
        ))
    }

    fn extract_curves(&self, title: &str, abstract_text: &str) -> Vec<String> {
        let mut curves = Vec::new();
        let text = format!("{} {}", title, abstract_text).to_lowercase();

        let curve_keywords = [
            "p-256", "p-384", "p-521",
            "nist p-256", "nist p-384", "nist p-521",
            "ml-kem", "ml-dsa", "slh-dsa", "falcon", "sphincs",
        ];

        for curve in &curve_keywords {
            if text.contains(curve) {
                curves.push(curve.to_uppercase().replace("NIST ", "P-").replace("ML-", "ML-"));
            }
        }

        if curves.is_empty() {
            curves.push("P-256".to_string());
            curves.push("P-384".to_string());
        }

        curves.dedup();
        curves
    }
}