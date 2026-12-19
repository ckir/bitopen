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
    description: String,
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
    pub fn new(config: GithubConfig) -> Result<Self> {
        let mut builder = Client::builder()
            .timeout(std::time::Duration::from_secs(30))
            .user_agent("crypto-risk-ingestion/0.1");

        if let Some(token) = &config.token {
            builder = builder.default_headers({
                let mut headers = reqwest::header::HeaderMap::new();
                headers.insert(
                    reqwest::header::AUTHORIZATION,
                    format!("Bearer {}", token).parse().unwrap(),
                );
                headers
            });
        }

        let client = builder.build()?;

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

        debug!("Fetching from GitHub Security Advisories");

        self.rate_limiter.until_ready().await;

        let url = "https://api.github.com/advisories?per_page=100&sort=published&direction=desc";

        let response = self.client.get(url).send().await
            .context("Failed to fetch from GitHub")?;

        if !response.status().is_success() {
            warn!("GitHub API returned status: {}", response.status());
            return Ok(vec![]);
        }

        let advisories: Vec<GithubAdvisory> = response.json().await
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
        let text = format!("{} {}", advisory.summary, advisory.description).to_lowercase();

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

        let curves = self.extract_curves(&advisory.summary, &advisory.description);
        let claim_type = self.classify_claim(&advisory.summary, &advisory.description);
        let (claimed_constant, previous_constant) = (None, None);

        Some(CryptanalyticEvent::new(
            Source::Github,
            advisory.summary,
            advisory.description,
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

        if text.contains("vulnerability") || text.contains("exploit") || text.contains("break") {
            ClaimType::PracticalAttack
        } else if text.contains("implementation") || text.contains("bug") || text.contains("flaw") {
            ClaimType::Implementation
        } else {
            ClaimType::Other("advisory".to_string())
        }
    }
}