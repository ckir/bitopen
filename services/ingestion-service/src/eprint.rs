use crate::models::{ClaimType, CryptanalyticEvent, EprintConfig, Source};
use crate::rate_limiter::RateLimiter;
use anyhow::{Context, Result};
use chrono::{DateTime, Utc};
use reqwest::Client;
use rss::Channel;
use std::sync::Arc;
use tracing::{debug, info, warn};

pub struct EprintClient {
    client: Client,
    rate_limiter: Arc<RateLimiter>,
    config: EprintConfig,
}

impl EprintClient {
    pub fn new(config: EprintConfig) -> Result<Self> {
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

        debug!("Fetching from ePrint RSS: {}", self.config.rss_url);

        self.rate_limiter.until_ready().await;

        let response = self.client.get(&self.config.rss_url).send().await
            .context("Failed to fetch from ePrint")?;

        if !response.status().is_success() {
            warn!("ePrint RSS returned status: {}", response.status());
            return Ok(vec![]);
        }

        let xml = response.text().await
            .context("Failed to read ePrint response")?;

        let channel = Channel::read_from(xml.as_bytes())
            .context("Failed to parse ePrint RSS")?;

        let mut events = Vec::new();

        for item in channel.items {
            if let Some(event) = self.parse_item(item).await {
                events.push(event);
            }
        }

        info!("Fetched {} events from ePrint", events.len());
        Ok(events)
    }

    async fn parse_item(&self, item: rss::Item) -> Option<CryptanalyticEvent> {
        let title = item.title?;
        let abstract_text = item.description.unwrap_or_default();
        let url = item.link.unwrap_or_default();

        let published_at = item.pub_date
            .and_then(|d| DateTime::parse_from_rfc2822(&d).ok())
            .map(|dt| dt.timestamp_millis())
            .unwrap_or_else(|| Utc::now().timestamp_millis());

        let authors = item.author
            .map(|a| vec![a])
            .unwrap_or_default();

        let curves = self.extract_curves(&title, &abstract_text);
        let claim_type = self.classify_claim(&title, &abstract_text);
        let (claimed_constant, previous_constant) = self.extract_constants(&title, &abstract_text);

        Some(CryptanalyticEvent::new(
            Source::Eprint,
            title,
            abstract_text,
            authors,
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
            "secp256k1", "p-256", "p-384", "p-521",
            "nist p-256", "nist p-384", "nist p-521",
            "ed25519", "curve25519", "bn254", "bls12-381",
        ];

        for curve in &curve_keywords {
            if text.contains(curve) {
                curves.push(curve.to_uppercase().replace("NIST ", "P-"));
            }
        }

        if curves.is_empty() {
            curves.push("secp256k1".to_string());
            curves.push("P-256".to_string());
        }

        curves.dedup();
        curves
    }

    fn classify_claim(&self, title: &str, abstract_text: &str) -> ClaimType {
        let text = format!("{} {}", title, abstract_text).to_lowercase();

        if text.contains("practical attack") || text.contains("break") || text.contains("vulnerability") {
            ClaimType::PracticalAttack
        } else if text.contains("implementation") || text.contains("implemented") || text.contains("code") {
            ClaimType::Implementation
        } else if text.contains("bound") || text.contains("l[1/2]") || text.contains("constant") {
            ClaimType::BoundImprovement
        } else if text.contains("nist") && (text.contains("pqc") || text.contains("standard")) {
            ClaimType::NistMilestone
        } else {
            ClaimType::Other("unknown".to_string())
        }
    }

    fn extract_constants(&self, title: &str, abstract_text: &str) -> (Option<f64>, Option<f64>) {
        let text = format!("{} {}", title, abstract_text);

        let claimed = Self::find_constant(&text, &["c =", "constant", "l[1/2", "l_q[1/2"]);
        let previous = Self::find_constant(&text, &["previous", "was", "from", "improved from"]);

        (claimed, previous)
    }

    fn find_constant(text: &str, keywords: &[&str]) -> Option<f64> {
        let text_lower = text.to_lowercase();

        for keyword in keywords {
            if let Some(pos) = text_lower.find(keyword) {
                let after = &text[pos + keyword.len()..];
                if let Some(num_str) = Self::extract_number(after) {
                    if let Ok(val) = num_str.parse::<f64>() {
                        return Some(val);
                    }
                }
            }
        }

        None
    }

    fn extract_number(text: &str) -> Option<&str> {
        let start = text.find(|c: char| c.is_ascii_digit() || c == '.')?;
        let end = text[start..].find(|c: char| !c.is_ascii_digit() && c != '.')?;
        Some(&text[start..start + end])
    }
}