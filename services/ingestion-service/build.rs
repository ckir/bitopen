use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let proto_dir = PathBuf::from("../../proto");
    let protos = [
        proto_dir.join("crypto_risk/v1/common.proto"),
        proto_dir.join("crypto_risk/v1/events.proto"),
        proto_dir.join("crypto_risk/v1/alerting_service.proto"),
        proto_dir.join("crypto_risk/v1/backtest_service.proto"),
        proto_dir.join("crypto_risk/v1/market_data_service.proto"),
        proto_dir.join("crypto_risk/v1/portfolio_service.proto"),
        proto_dir.join("crypto_risk/v1/pricing_service.proto"),
        proto_dir.join("crypto_risk/v1/signal_service.proto"),
    ];

    for proto in &protos {
        println!("cargo:rerun-if-changed={}", proto.display());
    }

    let fds = protox::compile(&protos, [&proto_dir])?;
    prost_build::Config::new().compile_fds(fds)?;
    Ok(())
}
