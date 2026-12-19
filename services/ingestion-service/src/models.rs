use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use uuid::Uuid;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Hash)]
#[serde(rename_all = "lowercase")]
pub enum Source {
    Arxiv,
    Eprint,
    Nist,
    Github,
    Twitter,
    Unknown,
}

impl From<String> for Source {
    fn from(s: String) -> Self {
        match s.to_lowercase().as_str() {
            "arxiv" => Source::Arxiv,
            "eprint" => Source::Eprint,
            "nist" => Source::Nist,
            "github" => Source::Github,
            "twitter" => Source::Twitter,
            _ => Source::Unknown,
        }
    }
}

impl From<&str> for Source {
    fn from(s: &str) -> Self {
        Source::from(s.to_string())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ClaimType {
    BoundImprovement,
    PracticalAttack,
    Implementation,
    NistMilestone,
    Other(String),
}

impl From<String> for ClaimType {
    fn from(s: String) -> Self {
        match s.to_lowercase().as_str() {
            "bound_improvement" => ClaimType::BoundImprovement,
            "practical_attack" => ClaimType::PracticalAttack,
            "implementation" => ClaimType::Implementation,
            "nist_milestone" => ClaimType::NistMilestone,
            _ => ClaimType::Other(s),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CryptanalyticEvent {
    pub event_id: Uuid,
    pub source: Source,
    pub title: String,
    pub abstract_text: String,
    pub authors: Vec<String>,
    pub url: String,
    pub published_at: i64,
    pub curves: Vec<String>,
    pub claim_type: ClaimType,
    pub claimed_constant: Option<f64>,
    pub previous_constant: Option<f64>,
    pub metadata: HashMap<String, String>,
}

impl CryptanalyticEvent {
    pub fn new(
        source: Source,
        title: String,
        abstract_text: String,
        authors: Vec<String>,
        url: String,
        published_at: i64,
        curves: Vec<String>,
        claim_type: ClaimType,
        claimed_constant: Option<f64>,
        previous_constant: Option<f64>,
    ) -> Self {
        Self {
            event_id: Uuid::new_v4(),
            source,
            title,
            abstract_text,
            authors,
            url,
            published_at,
            curves,
            claim_type,
            claimed_constant,
            previous_constant,
            metadata: HashMap::new(),
        }
    }

    pub fn simhash(&self) -> u64 {
        let content = format!("{} {}", self.title, self.abstract_text);
        simhash::simhash(&content)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Config {
    pub kafka: KafkaConfig,
    pub sources: SourcesConfig,
    pub dedup: DedupConfig,
    pub polling: PollingConfig,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KafkaConfig {
    pub brokers: String,
    pub topic: String,
    pub transactional_id_prefix: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SourcesConfig {
    pub arxiv: ArxivConfig,
    pub eprint: EprintConfig,
    pub nist: NistConfig,
    pub github: GithubConfig,
    pub twitter: TwitterConfig,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArxivConfig {
    pub enabled: bool,
    pub categories: Vec<String>,
    pub max_results: usize,
    pub rate_limit_per_sec: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EprintConfig {
    pub enabled: bool,
    pub rss_url: String,
    pub rate_limit_per_sec: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NistConfig {
    pub enabled: bool,
    pub mailing_list_url: String,
    pub rate_limit_per_sec: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GithubConfig {
    pub enabled: bool,
    pub token: Option<String>,
    pub rate_limit_per_sec: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TwitterConfig {
    pub enabled: bool,
    pub bearer_token: Option<String>,
    pub rate_limit_per_sec: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DedupConfig {
    pub window_ms: i64,
    pub max_entries: usize,
}

impl Default for DedupConfig {
    fn default() -> Self {
        Self {
            window_ms: 3600000, // 1 hour
            max_entries: 10000,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PollingConfig {
    pub interval_secs: u64,
    pub lookback_days: u64,
}