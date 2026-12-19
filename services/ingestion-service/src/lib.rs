pub mod proto {
    include!(concat!(env!("OUT_DIR"), "/crypto_risk.v1.rs"));
}

pub mod models;
pub mod extractor;
pub mod config;
pub mod dedup;
pub mod arxiv;
pub mod eprint;
pub mod nist;
pub mod github;
pub mod twitter;
pub mod kafka_producer;
pub mod rate_limiter;

pub use models::*;
pub use config::*;
pub use dedup::*;
pub use rate_limiter::*;