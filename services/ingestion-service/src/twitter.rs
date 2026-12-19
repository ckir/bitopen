use crate::models::{ClaimType, CryptanalyticEvent, Source, TwitterConfig};
use crate::rate_limiter::RateLimiter;
use anyhow::{Context, Result};
use chrono::{DateTime, Utc};
use reqwest::Client;
use serde::Deserialize;
use std::sync::Arc;
use tracing::{debug, info, warn};

#[derive(Debug, Deserialize)]
struct TwitterResponse {
    data: Option<Vec<TwitterTweet>>,
    meta: Option<TwitterMeta>,
}

#[derive(Debug, Deserialize)]
struct TwitterTweet {
    id: String,
    text: String,
    author_id: String,
    created_at: String,
    #[serde(default)]
    lang: Option<String>,
    #[serde(default)]
    entities: Option<TwitterEntities>,
}

#[derive(Debug, Deserialize)]
struct TwitterMeta {
    result_count: u32,
    #[serde(default)]
    next_token: Option<String>,
}

#[derive(Debug, Deserialize)]
struct TwitterEntities {
    #[serde(default)]
    urls: Vec<TwitterUrl>,
    #[serde(default)]
    hashtags: Vec<TwitterHashtag>,
}

#[derive(Debug, Deserialize)]
struct TwitterUrl {
    url: String,
    expanded_url: String,
    display_url: String,
}

#[derive(Debug, Deserialize)]
struct TwitterHashtag {
    tag: String,
}

pub struct TwitterClient {
    client: Client,
    rate_limiter: Arc<RateLimiter>,
    config: TwitterConfig,
}

impl TwitterClient {
    pub fn new(config: TwitterConfig) -> Result<Self> {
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
        if !self.config.enabled || self.config.bearer_token.is_none() {
            return Ok(vec![]);
        }

        debug!("Fetching from Twitter/X filtered stream");

        self.rate_limiter.until_ready().await;

        let query = "secp256k1 OR P-256 OR ECDLP OR elliptic curve discrete log OR NIST PQC OR post-quantum crypto";
        let url = format!(
            "https://api.twitter.com/2/tweets/search/recent?query={}&max_results=100&tweet.fields=created_at,author_id,lang,entities",
            urlencoding::encode(query)
        );

        let response = self.client
            .get(&url)
            .bearer_auth(self.config.bearer_token.as_ref().unwrap())
            .send()
            .await
            .context("Failed to fetch from Twitter")?;

        if !response.status().is_success() {
            warn!("Twitter API returned status: {}", response.status());
            return Ok(vec![]);
        }

        let twitter_response: TwitterResponse = response.json().await
            .context("Failed to parse Twitter response")?;

        let mut events = Vec::new();

        if let Some(tweets) = twitter_response.data {
            for tweet in tweets {
                if let Some(event) = self.parse_tweet(tweet).await {
                    events.push(event);
                }
            }
        }

        info!("Fetched {} events from Twitter", events.len());
        Ok(events)
    }

    async fn parse_tweet(&self, tweet: TwitterTweet) -> Option<CryptanalyticEvent> {
        let published_at = DateTime::parse_from_rfc3339(&tweet.created_at)
            .ok()?
            .timestamp_millis();

        let url = tweet.entities
            .and_then(|e| e.urls.first().map(|u| u.expanded_url.clone()))
            .unwrap_or_else(|| format!("https://twitter.com/i/status/{}", tweet.id));

        let authors = vec![format!("twitter:{}", tweet.author_id)];

        let curves = self.extract_curves(&tweet.text);
        let claim_type = self.classify_claim(&tweet.text);
        let (claimed_constant, previous_constant) = self.extract_constants(&tweet.text);

        Some(CryptanalyticEvent::new(
            Source::Twitter,
            tweet.text.chars().take(200).collect::<String>(),
            tweet.text,
            authors,
            url,
            published_at,
            curves,
            claim_type,
            claimed_constant,
            previous_constant,
        ))
    }

    fn extract_curves(&self, text: &str) -> Vec<String> {
        let mut curves = Vec::new();
        let text_lower = text.to_lowercase();

        let curve_keywords = [
            "secp256k1", "p-256", "p-384", "p-521",
            "nist p-256", "nist p-384", "nist p-521",
            "ed25519", "curve25519", "bn254", "bls12-381",
        ];

        for curve in &curve_keywords {
            if text_lower.contains(curve) {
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

    fn classify_claim(&self, text: &str) -> ClaimType {
        let text_lower = text.to_lowercase();

        if text_lower.contains("break") || text_lower.contains("attack") || text_lower.contains("vuln") {
            ClaimType::PracticalAttack
        } else if text_lower.contains("implementation") || text_lower.contains("code") || text_lower.contains("poc") {
            ClaimType::Implementation
        } else if text_lower.contains("bound") || text_lower.contains("l[1/2]") || text_lower.contains("constant") {
            ClaimType::BoundImprovement
        } else {
            ClaimType::Other("social".to_string())
        }
    }

    fn extract_constants(&self, text: &str) -> (Option<f64>, Option<f64>) {
        let claimed = Self::find_constant(text, &["c =", "constant", "l[1/2", "l_q[1/2"]);
        let previous = Self::find_constant(text, &["previous", "was", "from", "improved from"]);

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