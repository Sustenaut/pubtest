//! What things cost.

pub mod rates;

pub use rates::Rate;

/// A price with its tax.
pub fn gross(net: f64, kind: &str) -> f64 {
    let rate = Rate::of(kind);
    (net * (1.0 + rate.share()) * 100.0).round() / 100.0
}
