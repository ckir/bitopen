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

    pub fn to_proto(&self) -> crate::proto::CryptanalyticEvent {
        let target_curve = self
            .curves
            .first()
            .and_then(|c| crate::extractor::extract_curves(c).into_iter().next())
            .unwrap_or(crate::proto::Curve::Unspecified);

        let proto_source = match self.source {
            Source::Arxiv => crate::proto::Source::Arxiv,
            Source::Eprint => crate::proto::Source::Eprint,
            Source::Nist => crate::proto::Source::Nist,
            Source::Github => crate::proto::Source::Github,
            Source::Twitter => crate::proto::Source::Twitter,
            Source::Unknown => crate::proto::Source::Unspecified,
        };

        let proto_claim = match self.claim_type {
            ClaimType::BoundImprovement => crate::proto::ClaimType::BoundImprovement,
            ClaimType::PracticalAttack => crate::proto::ClaimType::PracticalAttack,
            ClaimType::Implementation => crate::proto::ClaimType::ImplementationFlaw,
            ClaimType::NistMilestone => crate::proto::ClaimType::NistMilestone,
            ClaimType::Other(_) => crate::proto::ClaimType::Other,
        };

        crate::proto::CryptanalyticEvent {
            event_id: self.event_id.to_string(),
            source: proto_source as i32,
            title: self.title.clone(),
            summary: self.abstract_text.clone(),
            url: self.url.clone(),
            published_at: Some(prost_types::Timestamp {
                seconds: self.published_at,
                nanos: 0,
            }),
            target_curve: target_curve as i32,
            claim_type: proto_claim as i32,
            claimed_constant: self.claimed_constant,
            previous_constant: self.previous_constant,
            credibility_score: 0.0,
            metadata: self.metadata.clone(),
        }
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

fn default_max_hamming_distance() -> u32 {
    3
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DedupConfig {
    pub window_ms: i64,
    pub max_entries: usize,
    #[serde(default = "default_max_hamming_distance")]
    pub max_hamming_distance: u32,
}

impl Default for DedupConfig {
    fn default() -> Self {
        Self {
            window_ms: 604_800_000, // 7 days
            max_entries: 10000,
            max_hamming_distance: 3,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PollingConfig {
    pub interval_secs: u64,
    pub lookback_days: u64,
}