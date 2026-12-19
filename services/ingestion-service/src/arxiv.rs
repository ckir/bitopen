use crate::models::{ArxivConfig, ClaimType, CryptanalyticEvent, Source};
use crate::rate_limiter::RateLimiter;
use anyhow::{Context, Result};
use chrono::{Duration, Utc};
use quick_xml::de::from_str;
use reqwest::Client;
use serde::Deserialize;
use std::sync::Arc;
use tracing::{debug, info, warn};

#[derive(Debug, Deserialize)]
struct ArxivFeed {
    #[serde(rename = "entry", default)]
    entries: Vec<ArxivEntry>,
}

#[derive(Debug, Deserialize)]
struct ArxivEntry {
    id: String,
    title: String,
    summary: String,
    #[serde(default)]
    author: Vec<ArxivAuthor>,
    published: String,
    updated: String,
    #[serde(default)]
    link: Vec<ArxivLink>,
    #[serde(default)]
    category: Vec<ArxivCategory>,
}

#[derive(Debug, Deserialize)]
struct ArxivAuthor {
    name: String,
}

#[derive(Debug, Deserialize)]
struct ArxivLink {
    #[serde(rename = "@href")]
    href: String,
    #[serde(rename = "@rel")]
    rel: Option<String>,
    #[serde(rename = "@type")]
    link_type: Option<String>,
}

#[derive(Debug, Deserialize)]
struct ArxivCategory {
    #[serde(rename = "@term")]
    term: String,
}

pub struct ArxivClient {
    client: Client,
    rate_limiter: Arc<RateLimiter>,
    pub config: ArxivConfig,
}

impl ArxivClient {
    pub fn new(config: ArxivConfig) -> Result<Self> {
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

    pub fn build_query_url(
        category: &str,
        since_yyyymmdd: &str,
        until_yyyymmdd: &str,
        max_results: usize,
    ) -> String {
        format!(
            "https://export.arxiv.org/api/query?search_query=cat:{}+AND+submittedDate:[{}0000+TO+{}2359]&max_results={}&sortBy=submittedDate&sortOrder=descending",
            category, since_yyyymmdd, until_yyyymmdd, max_results
        )
    }

    pub async fn fetch_recent(&self, category: &str) -> Result<Vec<CryptanalyticEvent>> {
        if !self.config.enabled {
            return Ok(vec![]);
        }

        let lookback_days = std::env::var("LOOKBACK_DAYS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(1);

        let now = Utc::now();
        let since = (now - Duration::days(lookback_days as i64))
            .format("%Y%m%d")
            .to_string();
        let until = now.format("%Y%m%d").to_string();

        let url = Self::build_query_url(category, &since, &until, self.config.max_results);

        debug!("Fetching from arXiv: {}", url);

        self.rate_limiter.until_ready().await;

        let response = self.client.get(&url).send().await
            .context("Failed to fetch from arXiv")?;

        if !response.status().is_success() {
            warn!("arXiv API returned status: {}", response.status());
            return Ok(vec![]);
        }

        let xml = crate::read_response_text_limited(response)
            .await
            .context("Failed to read arXiv response")?;

        let feed: ArxivFeed = from_str(&xml)
            .context("Failed to parse arXiv XML")?;

        let mut events = Vec::new();

        for entry in feed.entries {
            if let Some(event) = self.parse_entry(entry).await {
                events.push(event);
            }
        }

        info!("Fetched {} events from arXiv category: {}", events.len(), category);
        Ok(events)
    }

    async fn parse_entry(&self, entry: ArxivEntry) -> Option<CryptanalyticEvent> {
        let published_at = chrono::DateTime::parse_from_rfc3339(&entry.published)
            .ok()?
            .timestamp_millis();

        let url = entry.link.iter()
            .find(|l| l.rel.as_deref() == Some("alternate"))
            .map(|l| l.href.clone())
            .unwrap_or(entry.id);

        let authors = entry.author.into_iter().map(|a| a.name).collect();

        let combined = format!("{} {}", entry.title, entry.summary);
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
            Source::Arxiv,
            entry.title,
            entry.summary,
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