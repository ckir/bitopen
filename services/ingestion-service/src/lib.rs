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
pub mod http;

pub use models::*;
pub use config::*;
pub use dedup::*;
pub use rate_limiter::*;

pub const MAX_RESPONSE_BYTES: usize = 10 * 1024 * 1024;

pub async fn read_response_bytes_limited(mut resp: reqwest::Response) -> anyhow::Result<Vec<u8>> {
    if let Some(len) = resp.content_length() {
        if len > MAX_RESPONSE_BYTES as u64 {
            anyhow::bail!(
                "Response body size {len} exceeds maximum allowed {MAX_RESPONSE_BYTES} bytes"
            );
        }
    }

    let mut buf = Vec::new();
    while let Some(chunk) = resp.chunk().await? {
        if buf.len() + chunk.len() > MAX_RESPONSE_BYTES {
            anyhow::bail!(
                "Response body exceeded maximum allowed {MAX_RESPONSE_BYTES} bytes"
            );
        }
        buf.extend_from_slice(&chunk);
    }
    Ok(buf)
}

pub async fn read_response_text_limited(resp: reqwest::Response) -> anyhow::Result<String> {
    let bytes = read_response_bytes_limited(resp).await?;
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}