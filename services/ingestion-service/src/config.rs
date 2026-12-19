use crate::models::Config;
use anyhow::Result;
use config::{Config as ConfigBuilder, Environment, File};
use std::path::Path;

impl Config {
    pub fn load(path: Option<&str>) -> Result<Self> {
        let env = std::env::var("ENVIRONMENT").unwrap_or_else(|_| "development".to_string());
        let config_path = path
            .map(str::to_string)
            .or_else(|| std::env::var("CONFIG_PATH").ok())
            .unwrap_or_else(|| "./config".to_string());

        let builder = ConfigBuilder::builder()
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

    pub fn polling_interval(&self) -> std::time::Duration {
        std::time::Duration::from_secs(self.polling.interval_secs)
    }
}