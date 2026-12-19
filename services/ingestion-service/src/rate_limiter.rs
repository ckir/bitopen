use anyhow::{anyhow, Result};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::Mutex;
use tracing::debug;

pub struct RateLimiter {
    max_per_second: f64,
    burst: u32,
    tokens: Arc<Mutex<f64>>,
    last_refill: Arc<Mutex<Instant>>,
}

impl RateLimiter {
    pub fn new(max_per_second: f64, burst: u32) -> Result<Self> {
        if !max_per_second.is_finite() || max_per_second <= 0.0 {
            return Err(anyhow!(
                "rate limiter max_per_second must be finite and > 0.0, got {max_per_second}"
            ));
        }
        Ok(Self {
            max_per_second,
            burst,
            tokens: Arc::new(Mutex::new(burst as f64)),
            last_refill: Arc::new(Mutex::new(Instant::now())),
        })
    }

    pub async fn until_ready(&self) {
        loop {
            let mut tokens_guard = self.tokens.lock().await;
            let mut last_refill_guard = self.last_refill.lock().await;

            let now = Instant::now();
            let elapsed = now.duration_since(*last_refill_guard).as_secs_f64();
            
            if elapsed > 0.0 {
                let new_tokens = (*tokens_guard + elapsed * self.max_per_second).min(self.burst as f64);
                *tokens_guard = new_tokens;
                *last_refill_guard = now;
            }

            if *tokens_guard >= 1.0 {
                *tokens_guard -= 1.0;
                debug!("Rate limiter: token consumed, remaining: {}", *tokens_guard);
                return;
            }

            drop(tokens_guard);
            drop(last_refill_guard);
            
            let wait_time = (1.0 / self.max_per_second) * 1000.0;
            tokio::time::sleep(Duration::from_millis(wait_time as u64)).await;
        }
    }
}