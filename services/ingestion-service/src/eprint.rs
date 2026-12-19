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
        )?);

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

        let xml = crate::read_response_text_limited(response)
            .await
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

        let combined = format!("{} {}", title, abstract_text);
        if !crate::extractor::is_relevant(&combined) {
            return None;
        }

        let curves: Vec<String> = crate::extractor::extract_curves(&combined)
            .into_iter()
            .map(|c| c.as_str_name().to_string())
            .collect();
        let claim_type = crate::extractor::classify_claim(&combined);
        let claimed_constant = crate::extractor::extract_l_constant(&combined);
        let previous_constant = None;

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
}