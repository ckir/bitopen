use crate::models::{Config, CryptanalyticEvent};
use anyhow::{Context, Result};
use prost::Message;
use rdkafka::config::ClientConfig;
use rdkafka::message::{Header, OwnedHeaders};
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
            .set("enable.idempotence", "true")
            .set("acks", "all")
            .set("linger.ms", "5")
            .set("batch.size", "16384")
            .set("compression.type", "snappy")
            .set("max.in.flight.requests.per.connection", "5")
            .set("delivery.timeout.ms", "30000")
            .create()
            .context("Failed to create Kafka producer")?;

        info!(
            topic = %config.kafka_topic(),
            "Idempotent Kafka producer initialized"
        );

        Ok(Self {
            producer,
            topic: config.kafka_topic().to_string(),
        })
    }

    pub async fn send_event(&self, event: &CryptanalyticEvent) -> Result<()> {
        let key = event.event_id.to_string();
        let payload = event.to_proto().encode_to_vec();
        let headers = OwnedHeaders::new().insert(Header {
            key: "content-type",
            value: Some("application/x-protobuf"),
        });

        let record = FutureRecord::to(&self.topic)
            .key(&key)
            .payload(&payload)
            .headers(headers);

        self.producer
            .send(record, Timeout::from(Duration::from_secs(10)))
            .await
            .map_err(|(e, _)| e)
            .context("Failed to send event to Kafka")?;

        debug!(event_id = %event.event_id, "Event sent to Kafka");
        Ok(())
    }

    pub fn check_ready(&self) -> Result<()> {
        self.producer
            .client()
            .fetch_metadata(Some(&self.topic), Timeout::from(Duration::from_secs(2)))
            .context("Kafka metadata probe failed")?;
        Ok(())
    }

    pub fn flush(&self) {
        let _ = self.producer.flush(Duration::from_secs(10));
    }
}
