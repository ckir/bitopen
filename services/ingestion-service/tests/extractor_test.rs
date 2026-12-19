use ingestion_service::extractor::{
    canonical_event_id, classify_claim, extract_curves, extract_l_constant, is_relevant,
};
use ingestion_service::models::ClaimType;
use ingestion_service::proto::Curve;

#[test]
fn test_extract_curves_canonical_proto() {
    assert_eq!(extract_curves("NIST P-256"), vec![Curve::P256]);
    assert_eq!(extract_curves("p-256"), vec![Curve::P256]);
    assert_eq!(extract_curves("secp256k1"), vec![Curve::Secp256k1]);
    assert_eq!(
        extract_curves("Attacks on secp256k1 and NIST P-256"),
        vec![Curve::Secp256k1, Curve::P256]
    );
    assert!(extract_curves("unrelated paper about sorting").is_empty());
}

#[test]
fn test_extract_l_constant_unicode_safe() {
    let val = extract_l_constant("İstanbul … L_q[1/2, 1.9]");
    assert_eq!(val, Some(1.9));

    let val2 = extract_l_constant("Subexponential L[1/2, 1.442] algorithm");
    assert_eq!(val2, Some(1.442));
}

#[test]
fn test_previous_work_yields_none() {
    assert_eq!(extract_l_constant("previous work on P-256"), None);
}

#[test]
fn test_is_relevant_filters_unrelated_and_substrings() {
    // Unrelated cs.IT abstract
    assert!(!is_relevant(
        "On the capacity of polar codes over binary erasure channels in cs.IT"
    ));
    // "redhat width" must not match "dh"
    assert!(!is_relevant("redhat width configuration for terminal output"));
    // Relevant ECDLP abstract
    assert!(is_relevant(
        "Improved Pollard rho algorithm for ECDLP on secp256k1"
    ));
}

#[test]
fn test_canonical_event_id_arxiv_and_eprint() {
    let id1 = canonical_event_id("https://arxiv.org/abs/2023/1234v2");
    let id2 = canonical_event_id("http://eprint.iacr.org/2023/1234");
    assert_eq!(id1, id2);

    let v1 = canonical_event_id("https://arxiv.org/abs/2301.12345v1");
    let v2 = canonical_event_id("https://arxiv.org/pdf/2301.12345.pdf");
    assert_eq!(v1, v2);
}

#[test]
fn test_classify_claim() {
    assert_eq!(
        classify_claim("Subexponential L[1/2, 1.9] bound improvement"),
        ClaimType::BoundImprovement
    );
    assert_eq!(
        classify_claim("Practical attack on ECDSA nonce"),
        ClaimType::PracticalAttack
    );
}
