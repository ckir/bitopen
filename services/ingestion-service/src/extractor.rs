use once_cell::sync::Lazy;
use regex::Regex;
use uuid::Uuid;

use crate::models::ClaimType;
use crate::proto::Curve;

static L_CONSTANT_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)L(?:_?q)?\[\s*1/2\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*\]")
        .expect("valid L-constant regex")
});

static RELEVANT_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\b(ecdlp|elliptic\s+curve|secp256k1|nist\s+p-?256|p-256|p256|p-384|p384|p-521|p521|ed25519|curve25519|x25519|ed448|curve448|x448|discrete\s+logarithm|index\s+calculus|pollard|shor|cryptanalysis|diffie-hellman|ecdsa|schnorr|bls12-381|bn254|pairing-friendly)\b",
    )
    .expect("valid relevance regex")
});

static CURVE_PATTERNS: Lazy<Vec<(Regex, Curve)>> = Lazy::new(|| {
    vec![
        (Regex::new(r"(?i)\bsecp256k1\b").unwrap(), Curve::Secp256k1),
        (
            Regex::new(r"(?i)\b(?:nist\s+)?p-?256\b|\bsecp256r1\b|\bprime256v1\b").unwrap(),
            Curve::P256,
        ),
        (
            Regex::new(r"(?i)\b(?:nist\s+)?p-?384\b|\bsecp384r1\b").unwrap(),
            Curve::P384,
        ),
        (
            Regex::new(r"(?i)\b(?:nist\s+)?p-?521\b|\bsecp521r1\b").unwrap(),
            Curve::P521,
        ),
        (
            Regex::new(r"(?i)\bed25519\b|\bcurve25519\b|\bx25519\b").unwrap(),
            Curve::Ed25519,
        ),
        (
            Regex::new(r"(?i)\bed448\b|\bcurve448\b|\bx448\b").unwrap(),
            Curve::Ed448,
        ),
    ]
});

/// Extract canonical `proto::Curve` variants mentioned in `text`.
/// Never uppercases into invalid strings like `"SECP256K1"` or `"P-P-256"`,
/// and never defaults unrelated text to `Secp256k1`.
pub fn extract_curves(text: &str) -> Vec<Curve> {
    let mut curves = Vec::new();
    for (re, curve) in CURVE_PATTERNS.iter() {
        if re.is_match(text) && !curves.contains(curve) {
            curves.push(*curve);
        }
    }
    curves
}

/// Classify the cryptanalytic claim type from text.
pub fn classify_claim(text: &str) -> ClaimType {
    let lower = text.to_lowercase();
    if lower.contains("nist") || lower.contains("standardization") || lower.contains("fips") {
        ClaimType::NistMilestone
    } else if lower.contains("practical")
        || lower.contains("exploit")
        || lower.contains("key recovery")
        || lower.contains("broken")
    {
        ClaimType::PracticalAttack
    } else if lower.contains("l[1/2")
        || lower.contains("l_q[1/2")
        || lower.contains("complexity")
        || lower.contains("bound")
        || lower.contains("subexponential")
        || lower.contains("speedup")
    {
        ClaimType::BoundImprovement
    } else if lower.contains("implementation")
        || lower.contains("library")
        || lower.contains("side-channel")
        || lower.contains("timing")
    {
        ClaimType::Implementation
    } else {
        ClaimType::Other("general".to_string())
    }
}

/// Extract the subexponential constant `c` from `L[1/2, c]` or `L_q[1/2, c]`.
/// Operates directly on `text_lower` via `regex::Regex` so non-ASCII Unicode
/// (e.g. Turkish `İ` -> `i\u{307}`) never causes byte-index panics.
pub fn extract_l_constant(text: &str) -> Option<f64> {
    let text_lower = text.to_lowercase();
    L_CONSTANT_RE
        .captures(&text_lower)
        .and_then(|caps| caps.get(1))
        .and_then(|m| m.as_str().parse::<f64>().ok())
}

/// Word-boundary relevance filter for crypto/ECDLP content.
/// Never matches substrings like `"dh"` in `"redhat"` or `"width"`.
pub fn is_relevant(text: &str) -> bool {
    RELEVANT_RE.is_match(text)
}

/// Compute a deterministic UUIDv5 over a canonicalized URL or paper ID.
/// Strips scheme, `www.`, trailing slashes, and arXiv version suffixes (`v1`, `v2`, ...).
pub fn canonical_event_id(url: &str) -> Uuid {
    let mut s = url.trim().to_lowercase();
    for prefix in ["https://", "http://"] {
        if let Some(rest) = s.strip_prefix(prefix) {
            s = rest.to_string();
            break;
        }
    }
    if let Some(rest) = s.strip_prefix("www.") {
        s = rest.to_string();
    }
    s = s.trim_end_matches('/').to_string();

    // Normalize arXiv / ePrint paper IDs so versioned/mirror URLs map to the same ID
    if let Some(idx) = s.find("arxiv.org/abs/").or_else(|| s.find("arxiv.org/pdf/")) {
        let id_part = &s[idx + 14..];
        let id_no_pdf = id_part.trim_end_matches(".pdf");
        let id_no_ver = strip_arxiv_version(id_no_pdf);
        s = format!("paper:{}", id_no_ver);
    } else if let Some(idx) = s.find("eprint.iacr.org/") {
        let id_part = &s[idx + 16..];
        let id_no_pdf = id_part.trim_end_matches(".pdf");
        s = format!("paper:{}", id_no_pdf);
    }

    Uuid::new_v5(&Uuid::NAMESPACE_URL, s.as_bytes())
}

fn strip_arxiv_version(id: &str) -> &str {
    if let Some(v_pos) = id.rfind('v') {
        let after = &id[v_pos + 1..];
        if !after.is_empty() && after.chars().all(|c| c.is_ascii_digit()) {
            return &id[..v_pos];
        }
    }
    id
}
