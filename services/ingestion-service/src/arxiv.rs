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
    #[serde(rename = "entry")]
    entries: Vec<ArxivEntry>,
}

#[derive(Debug, Deserialize)]
struct ArxivEntry {
    id: String,
    title: String,
    summary: String,
    author: Vec<ArxivAuthor>,
    published: String,
    updated: String,
    link: Vec<ArxivLink>,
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
        ));

        Ok(Self {
            client,
            rate_limiter,
            config,
        })
    }

    pub async fn fetch_recent(&self, category: &str) -> Result<Vec<CryptanalyticEvent>> {
        if !self.config.enabled {
            return Ok(vec![]);
        }

        let lookback_days = std::env::var("LOOKBACK_DAYS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(1);

        let since = (Utc::now() - Duration::days(lookback_days as i64))
            .format("%Y%m%d")
            .to_string();

        let url = format!(
            "http://export.arxiv.org/api/query?search_query=cat:{}+AND+submittedDate:[{}]&max_results={}&sortBy=submittedDate&sortOrder=descending",
            category, since, self.config.max_results
        );

        debug!("Fetching from arXiv: {}", url);

        self.rate_limiter.until_ready().await;

        let response = self.client.get(&url).send().await
            .context("Failed to fetch from arXiv")?;

        if !response.status().is_success() {
            warn!("arXiv API returned status: {}", response.status());
            return Ok(vec![]);
        }

        let xml = response.text().await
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

        let curves = self.extract_curves(&entry.title, &entry.summary);

        let claim_type = self.classify_claim(&entry.title, &entry.summary);

        let (claimed_constant, previous_constant) = self.extract_constants(&entry.title, &entry.summary);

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