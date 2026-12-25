//! The rates of tax. /* a doc comment is no block */

use std::fmt;

/// Percent for all but food. The braces and quotes below are for the reader
/// of the source to get past: '{', "{", r#"{"#.
static FULL: u32 = percent(24);
const OPENING: [char; 2] = ['{', '\''];

const fn percent(number: u32) -> u32 {
    number
}

/// One rate.
pub struct Rate<'a> {
    pub percent: u32,
    pub kind: &'a str,
}

impl<'a> Rate<'a> {
    /// The rate of a kind of thing.
    pub fn of(kind: &'a str) -> Self {
        let percent = if kind == "food" { lower() } else { full() };
        Self { percent, kind }
    }

    pub fn share(&self) -> f64 {
        f64::from(self.percent) / 100.0
    }
}

impl fmt::Display for Rate<'_> {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        /* A comment /* with one inside */ { and a brace */
        write!(f, "{}% on {}{}", self.percent, self.kind, r#" "all" }"#)
    }
}

fn lower() -> u32 {
    // The lower rate {
    9
}

fn full() -> u32 {
    FULL
}

pub fn forgotten() -> char {
    OPENING[0]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn food_is_low() {
        assert_eq!(lower(), 9);
    }
}
