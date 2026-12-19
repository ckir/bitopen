use anyhow::Result;
use clap::Parser;
use ingestion_service::{
    dedup::DedupEngine,
    http::{serve_http, Metrics},
    kafka_producer::EventProducer,
    models::Config,
};
use std::future::Future;
use std::pin::Pin;
use std::sync::atomic::Ordering;
use std::sync::Arc;
use tokio::signal;
use tokio::task::JoinSet;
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
    let config_path = if args.config_path.is_empty() {
        None
    } else {
        Some(args.config_path.as_str())
    };

    let config = Config::load(config_path)?;
    info!("Configuration loaded");

    let dedup = Arc::new(DedupEngine::new(config.dedup.clone())?);
    let producer = Arc::new(EventProducer::new(&config)?);
    let metrics = Arc::new(Metrics::default());

    let http_producer = Some(producer.clone());
    let http_metrics = metrics.clone();
    tokio::spawn(async move {
        if let Err(e) = serve_http("0.0.0.0:9090", http_producer, http_metrics).await {
            error!(error = %e, "HTTP health/metrics server exited");
        }
    });

    info!("Starting ingestion service");

    let sources: Vec<(&'static str, Arc<dyn SourceClient + Send + Sync>)> = vec![
        ("arXiv", Arc::new(ingestion_service::arxiv::ArxivClient::new(config.sources.arxiv.clone())?)),
        ("ePrint", Arc::new(ingestion_service::eprint::EprintClient::new(config.sources.eprint.clone())?)),
        ("NIST", Arc::new(ingestion_service::nist::NistClient::new(config.sources.nist.clone())?)),
        ("GitHub", Arc::new(ingestion_service::github::GithubClient::new(config.sources.github.clone())?)),
        ("Twitter", Arc::new(ingestion_service::twitter::TwitterClient::new(config.sources.twitter.clone())?)),
    ];

    if args.once {
        run_once(&sources, &dedup, &producer, &metrics).await?;
    } else {
        run_continuous(&sources, &dedup, &producer, &metrics, config.polling_interval()).await?;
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

async fn poll_all_sources(
    sources: &[(&'static str, Arc<dyn SourceClient + Send + Sync>)],
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
    metrics: &Arc<Metrics>,
) {
    let mut join_set = JoinSet::new();
    for (name, client) in sources {
        let name = *name;
        let client = client.clone();
        let dedup = dedup.clone();
        let producer = producer.clone();
        let metrics = metrics.clone();
        join_set.spawn(async move {
            let res = fetch_and_process(client.as_ref(), &dedup, &producer, &metrics).await;
            (name, res)
        });
    }

    while let Some(joined) = join_set.join_next().await {
        match joined {
            Ok((name, Ok(count))) => info!(source = name, events = count, "Ingestion cycle complete"),
            Ok((name, Err(e))) => {
                metrics.poll_errors.fetch_add(1, Ordering::Relaxed);
                error!(source = name, error = %e, "Ingestion cycle failed");
            }
            Err(e) => {
                metrics.poll_errors.fetch_add(1, Ordering::Relaxed);
                error!(error = %e, "Source polling task panicked");
            }
        }
    }
}

async fn run_once(
    sources: &[(&'static str, Arc<dyn SourceClient + Send + Sync>)],
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
    metrics: &Arc<Metrics>,
) -> Result<()> {
    info!("Running single ingestion cycle");
    poll_all_sources(sources, dedup, producer, metrics).await;
    Ok(())
}

async fn run_continuous(
    sources: &[(&'static str, Arc<dyn SourceClient + Send + Sync>)],
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
    metrics: &Arc<Metrics>,
    interval: std::time::Duration,
) -> Result<()> {
    let mut interval_timer = tokio::time::interval(interval);
    let mut shutdown = Box::pin(signal::ctrl_c());

    loop {
        tokio::select! {
            _ = interval_timer.tick() => {
                info!("Starting scheduled ingestion cycle");
                poll_all_sources(sources, dedup, producer, metrics).await;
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
    client: &dyn SourceClient,
    dedup: &Arc<DedupEngine>,
    producer: &Arc<EventProducer>,
    metrics: &Arc<Metrics>,
) -> Result<usize> {
    let events = client.fetch().await?;
    let mut sent = 0;

    for event in events {
        if dedup.is_duplicate(&event).await {
            metrics.events_deduplicated.fetch_add(1, Ordering::Relaxed);
            continue;
        }
        match producer.send_event(&event).await {
            Ok(()) => {
                dedup.record(&event).await;
                metrics.events_ingested.fetch_add(1, Ordering::Relaxed);
                sent += 1;
            }
            Err(e) => {
                metrics.events_failed.fetch_add(1, Ordering::Relaxed);
                warn!(event_id = %event.event_id, error = %e, "Failed to send event");
            }
        }
    }

    Ok(sent)
}
