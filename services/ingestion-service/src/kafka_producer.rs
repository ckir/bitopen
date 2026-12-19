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

    pub fn flush(&self) {
        let _ = self.producer.flush(Duration::from_secs(10));
    }
}