use crate::models::{Config, CryptanalyticEvent};
use anyhow::{Context, Result};
use rdkafka::config::ClientConfig;
use rdkafka::producer::{FutureProducer, FutureRecord, Producer};
use rdkafka::util::Timeout;
use std::time::Duration;
use tracing::{debug, info};

pub struct EventProducer {
    producer: FutureProducer,
    topic: String,
}

impl EventProducer {
    pub fn new(config: &Config) -> Result<Self> {
        let producer: FutureProducer = ClientConfig::new()
            .set("bootstrap.servers", config.kafka_brokers())
            .set("transactional.id", config.transactional_id())
            .set("enable.idempotence", "true")
            .set("acks", "all")
            .set("linger.ms", "5")
            .set("batch.size", "16384")
            .set("compression.type", "snappy")
            .set("max.in.flight.requests.per.connection", "5")
            .set("delivery.timeout.ms", "30000")
            .create()
            .context("Failed to create Kafka producer")?;

        producer.init_transactions(Timeout::from(Duration::from_secs(10)))
            .context("Failed to initialize transactions")?;

        info!("Kafka producer initialized with transactional ID: {}", config.transactional_id());

        Ok(Self {
            producer,
            topic: config.kafka_topic().to_string(),
        })
    }

    pub async fn send_event(&self, event: &CryptanalyticEvent) -> Result<()> {
        let key = event.event_id.to_string();
        let payload = serde_json::to_vec(event)
            .context("Failed to serialize event")?;

        self.producer.begin_transaction()
            .context("Failed to begin transaction")?;

        let record = FutureRecord::to(&self.topic)
            .key(&key)
            .payload(&payload);

        self.producer.send(record, Timeout::from(Duration::from_secs(10)))
            .await
            .map_err(|(e, _)| e)
            .context("Failed to send event to Kafka")?;

        self.producer.commit_transaction(Timeout::from(Duration::from_secs(10)))
            .context("Failed to commit transaction")?;

        debug!(event_id = %event.event_id, "Event sent to Kafka");
        Ok(())
    }

    pub async fn send_events_batch(&self, events: &[CryptanalyticEvent]) -> Result<()> {
        if events.is_empty() {
            return Ok(());
        }

        self.producer.begin_transaction()
            .context("Failed to begin transaction")?;

        for event in events {
            let key = event.event_id.to_string();
            let payload = serde_json::to_vec(event)
                .context("Failed to serialize event")?;

            let record = FutureRecord::to(&self.topic)
                .key(&key)
                .payload(&payload);

            self.producer.send(record, Timeout::from(Duration::from_secs(10)))
                .await
                .map_err(|(e, _)| e)
                .context("Failed to send event in batch")?;
        }

        self.producer.commit_transaction(Timeout::from(Duration::from_secs(10)))
            .context("Failed to commit batch transaction")?;

        info!(count = events.len(), "Batch of events sent to Kafka");
        Ok(())
    }

    pub fn flush(&self) {
        let _ = self.producer.flush(Duration::from_secs(10));
    }
}

pub struct HealthChecker {
    producer: FutureProducer,
}

impl HealthChecker {
    pub fn new(config: &Config) -> Result<Self> {
        let producer: FutureProducer = ClientConfig::new()
            .set("bootstrap.servers", config.kafka_brokers())
            .set("client.id", "ingestion-health-check")
            .create()
            .context("Failed to create health check producer")?;

        Ok(Self { producer })
    }

    pub async fn check_kafka_connectivity(&self) -> Result<()> {
        let metadata = self.producer
            .client()
            .fetch_metadata(Some("crypto-risk-kafka"), Duration::from_secs(5))
            .context("Failed to fetch Kafka metadata")?;

        if metadata.brokers().is_empty() {
            anyhow::bail!("No Kafka brokers available");
        }

        Ok(())
    }
}