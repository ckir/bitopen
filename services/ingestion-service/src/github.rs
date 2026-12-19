use crate::models::{ClaimType, CryptanalyticEvent, GithubConfig, Source};
use crate::rate_limiter::RateLimiter;
use anyhow::{Context, Result};
use chrono::{DateTime, Utc};
use reqwest::Client;
use serde::Deserialize;
use std::sync::Arc;
use tracing::{debug, info, warn};

#[derive(Debug, Deserialize)]
struct GithubAdvisory {
    ghsa_id: String,
    summary: String,
    #[serde(default)]
    description: Option<String>,
    severity: String,
    published_at: String,
    updated_at: String,
    references: Vec<GithubReference>,
    identifiers: Vec<GithubIdentifier>,
}

#[derive(Debug, Deserialize)]
struct GithubReference {
    url: String,
    #[serde(default)]
    ref_type: Option<String>,
}

#[derive(Debug, Deserialize)]
struct GithubIdentifier {
    #[serde(rename = "type")]
    id_type: String,
    value: String,
}

pub struct GithubClient {
    client: Client,
    rate_limiter: Arc<RateLimiter>,
    config: GithubConfig,
}

impl GithubClient {
    pub fn build_default_headers(token: Option<&str>) -> Result<reqwest::header::HeaderMap> {
        let mut headers = reqwest::header::HeaderMap::new();
        if let Some(token) = token.map(str::trim).filter(|t| !t.is_empty()) {
            headers.insert(
                reqwest::header::AUTHORIZATION,
                format!("Bearer {}", token)
                    .parse()
                    .context("Invalid GitHub token header value")?,
            );
        }
        Ok(headers)
    }

    pub fn new(config: GithubConfig) -> Result<Self> {
        let mut builder = Client::builder()
            .timeout(std::time::Duration::from_secs(30))
            .user_agent("crypto-risk-ingestion/0.1");

        let headers = Self::build_default_headers(config.token.as_deref())?;
        if !headers.is_empty() {
            builder = builder.default_headers(headers);
        }

        let client = builder.build()?;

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

        debug!("Fetching from GitHub Security Advisories");

        self.rate_limiter.until_ready().await;

        let url = "https://api.github.com/advisories?per_page=100&sort=published&direction=desc";

        let response = self.client.get(url).send().await
            .context("Failed to fetch from GitHub")?;

        if !response.status().is_success() {
            warn!("GitHub API returned status: {}", response.status());
            return Ok(vec![]);
        }

        let body = crate::read_response_bytes_limited(response)
            .await
            .context("Failed to read GitHub response")?;
        let advisories: Vec<GithubAdvisory> = serde_json::from_slice(&body)
            .context("Failed to parse GitHub response")?;

        let mut events = Vec::new();

        for advisory in advisories {
            if self.is_crypto_related(&advisory) {
                if let Some(event) = self.parse_advisory(advisory).await {
                    events.push(event);
                }
            }
        }

        info!("Fetched {} crypto-related events from GitHub", events.len());
        Ok(events)
    }

    fn is_crypto_related(&self, advisory: &GithubAdvisory) -> bool {
        let desc = advisory.description.as_deref().unwrap_or("");
        let text = format!("{} {}", advisory.summary, desc).to_lowercase();

        let crypto_keywords = [
            "ecdsa", "eddsa", "secp256k1", "p-256", "p-384", "p-521",
            "elliptic curve", "discrete log", "ecdlp", "rsa", "dh", "diffie-hellman",
            "cryptography", "cryptographic", "signature", "key exchange",
            "openssl", "boringssl", "libsodium", "nacl", "pqc", "post-quantum",
            "ml-kem", "ml-dsa", "slh-dsa", "falcon", "sphincs", "kyber", "dilithium",
        ];

        crypto_keywords.iter().any(|kw| text.contains(kw))
    }

    async fn parse_advisory(&self, advisory: GithubAdvisory) -> Option<CryptanalyticEvent> {
        let published_at = DateTime::parse_from_rfc3339(&advisory.published_at)
            .ok()?
            .timestamp_millis();

        let url = format!("https://github.com/advisories/{}", advisory.ghsa_id);

        let authors = vec!["GitHub Security".to_string()];

        let desc = advisory.description.unwrap_or_default();
        let combined = format!("{} {}", advisory.summary, desc);
        if !crate::extractor::is_relevant(&combined) {
            return None;
        }

        let curves: Vec<String> = crate::extractor::extract_curves(&combined)
            .into_iter()
            .map(|c| c.as_str_name().to_string())
            .collect();
        let claim_type = crate::extractor::classify_claim(&combined);
        let (claimed_constant, previous_constant) = (None, None);

        Some(CryptanalyticEvent::new(
            Source::Github,
            advisory.summary,
            desc,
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