use ingestion_service::{models::Config, dedup::DedupEngine, kafka_producer::EventProducer, rate_limiter::RateLimiter};
use anyhow::Result;
use clap::Parser;
use std::future::Future;
use std::pin::Pin;
use std::sync::Arc;
use tokio::signal;
use tracing::{error, info, warn};

#[derive(Parser, Debug)]
#[command(name = "ingestion-service", version, about = "Cryptanalytic event ingestion service")]
struct Args {
    #[arg(long, default_value = "false")]
    once: bool,

    #[arg(long, default_value = "")]
    config_path: String,
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();

    let args = Args::parse();

    if !args.config_path.is_empty() {
        std::env::set_var("CONFIG_PATH", &args.config_path);
    }

    let config = Config::load()?;
    info!("Configuration loaded");

    let dedup = Arc::new(DedupEngine::new(config.dedup.clone()));
    let producer = Arc::new(EventProducer::new(&config)?);

    info!("Starting ingestion service");

    let sources = vec![
        ("arXiv", Box::new(ingestion_service::arxiv::ArxivClient::new(config.sources.arxiv.clone())?) as Box<dyn SourceClient + Send + Sync>),
        ("ePrint", Box::new(ingestion_service::eprint::EprintClient::new(config.sources.eprint.clone())?) as Box<dyn SourceClient + Send + Sync>),
        ("NIST", Box::new(ingestion_service::nist::NistClient::new(config.sources.nist.clone())?) as Box<dyn SourceClient + Send + Sync>),
        ("GitHub", Box::new(ingestion_service::github::GithubClient::new(config.sources.github.clone())?) as Box<dyn SourceClient + Send + Sync>),
        ("Twitter", Box::new(ingestion_service::twitter::TwitterClient::new(config.sources.twitter.clone())?) as Box<dyn SourceClient + Send + Sync>),
    ];

    if args.once {
        run_once(&sources, &dedup, &producer).await?;
    } else {
        run_continuous(&sources, &dedup, &producer, config.polling_interval()).await?;
    }

    info!("Shutting down ingestion service");
    producer.flush();
    Ok(())
}

trait SourceClient: Send + Sync {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>>;
    fn name(&self) -> &str;
}

impl SourceClient for ingestion_service::arxiv::ArxivClient {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>> {
        Box::pin(async move {
            let mut all_events = Vec::new();
            for category in &self.config.categories {
                let events = self.fetch_recent(category).await?;
                all_events.extend(events);
            }
            Ok(all_events)
        })
    }
    fn name(&self) -> &str { "arXiv" }
}

impl SourceClient for ingestion_service::eprint::EprintClient {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>> {
        Box::pin(self.fetch_recent())
    }
    fn name(&self) -> &str { "ePrint" }
}

impl SourceClient for ingestion_service::nist::NistClient {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>> {
        Box::pin(self.fetch_recent())
    }
    fn name(&self) -> &str { "NIST" }
}

impl SourceClient for ingestion_service::github::GithubClient {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>> {
        Box::pin(self.fetch_recent())
    }
    fn name(&self) -> &str { "GitHub" }
}

impl SourceClient for ingestion_service::twitter::TwitterClient {
    fn fetch(&self) -> Pin<Box<dyn Future<Output = Result<Vec<ingestion_service::models::CryptanalyticEvent>>> + Send + '_>> {
        Box::pin(self.fetch_recent())
    }
    fn name(&self) -> &str { "Twitter" }
}

async fn run_once(
    sources: &[(&str, Box<dyn SourceClient + Send + Sync>)],
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
) -> Result<()> {
    info!("Running single ingestion cycle");

    for (name, client) in sources {
        match fetch_and_process(name, client, dedup, producer).await {
            Ok(count) => info!(source = name, events = count, "Ingestion cycle complete"),
            Err(e) => error!(source = name, error = %e, "Ingestion cycle failed"),
        }
    }

    Ok(())
}

async fn run_continuous(
    sources: &[(&str, Box<dyn SourceClient + Send + Sync>)],
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
    interval: std::time::Duration,
) -> Result<()> {
    let mut interval_timer = tokio::time::interval(interval);
    let mut shutdown = Box::pin(signal::ctrl_c());

    loop {
        tokio::select! {
            _ = interval_timer.tick() => {
                info!("Starting scheduled ingestion cycle");
                for (name, client) in sources {
                    match fetch_and_process(name, client, dedup, producer).await {
                        Ok(count) => info!(source = name, events = count, "Ingestion cycle complete"),
                        Err(e) => error!(source = name, error = %e, "Ingestion cycle failed"),
                    }
                }
            }
            _ = &mut shutdown => {
                info!("Shutdown signal received");
                break;
            }
        }
    }

    Ok(())
}

async fn fetch_and_process(
    name: &str,
    client: &Box<dyn SourceClient + Send + Sync>,
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
) -> Result<usize> {
    let events = client.fetch().await?;
    let mut sent = 0;

    for event in events {
        if let Some(deduped) = dedup.process(event).await {
            if let Err(e) = producer.send_event(&deduped).await {
                warn!(event_id = %deduped.event_id, error = %e, "Failed to send event");
            } else {
                sent += 1;
            }
        }
    }

    Ok(sent)
}