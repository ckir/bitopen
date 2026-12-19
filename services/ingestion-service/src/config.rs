use crate::models::Config;
use anyhow::Result;
use config::{Config as ConfigBuilder, Environment, File};
use once_cell::sync::Lazy;
use std::path::Path;

static CONFIG: Lazy<Config> = Lazy::new(|| {
    Config::load().expect("Failed to load configuration")
});

pub fn get_config() -> &'static Config {
    &CONFIG
}

impl Config {
    pub fn load() -> Result<Self> {
        let env = std::env::var("ENVIRONMENT").unwrap_or_else(|_| "development".to_string());
        let config_path = std::env::var("CONFIG_PATH").unwrap_or_else(|_| "./config".to_string());

        let mut builder = ConfigBuilder::builder()
            .add_source(File::from(Path::new(&config_path).join("default")).required(false))
            .add_source(File::from(Path::new(&config_path).join(env)).required(false))
            .add_source(Environment::with_prefix("INGESTION").separator("__"));

        let config = builder.build()?;
        Ok(config.try_deserialize()?)
    }

    pub fn kafka_brokers(&self) -> &str {
        &self.kafka.brokers
    }

    pub fn kafka_topic(&self) -> &str {
        &self.kafka.topic
    }

    pub fn transactional_id(&self) -> String {
        format!("{}-{}", self.kafka.transactional_id_prefix, uuid::Uuid::new_v4())
    }

    pub fn dedup_window_ms(&self) -> i64 {
        self.dedup.window_ms
    }

    pub fn dedup_max_entries(&self) -> usize {
        self.dedup.max_entries
    }

    pub fn polling_interval(&self) -> std::time::Duration {
        std::time::Duration::from_secs(self.polling.interval_secs)
    }

    pub fn lookback_days(&self) -> u64 {
        self.polling.lookback_days
    }
}