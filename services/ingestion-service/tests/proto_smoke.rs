use prost::Message;

pub mod crypto_risk {
    pub mod v1 {
        include!(concat!(env!("OUT_DIR"), "/crypto_risk.v1.rs"));
    }
}

use crypto_risk::v1::{Curve, Signal};

#[test]
fn test_signal_round_trip() {
    let orig = Signal {
        signal_id: "sig-123".to_string(),
        timestamp: None,
        curve: Curve::Secp256k1 as i32,
        break_prob_1y: 0.01,
        break_prob_5y: 0.05,
        expected_constant: Some(2.5),
        confidence: 0.92,
        evidence_ids: vec!["ev-1".to_string(), "ev-2".to_string()],
        model_version: "v1.0.0".to_string(),
    };

    let encoded = orig.encode_to_vec();
    let decoded = Signal::decode(encoded.as_slice()).expect("decode Signal");

    assert_eq!(decoded.signal_id, orig.signal_id);
    assert_eq!(decoded.curve, orig.curve);
    assert_eq!(decoded.expected_constant, orig.expected_constant);
    assert_eq!(decoded.evidence_ids, orig.evidence_ids);
    assert_eq!(decoded.model_version, orig.model_version);
}
