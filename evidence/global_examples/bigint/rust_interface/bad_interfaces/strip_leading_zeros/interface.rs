//! BAD INTERFACE: from_str drops information that is_64_bit needs.
//!
//! What it says:
//!   from_str   output: digits with leading zeros removed ("007" → [7]), tidy and idiomatic
//!   is_64_bit  input:  digits exactly as C has them (C decides by the digit count)
//!
//! Why it is bad: C's from_string keeps leading zeros and C's is_64_bit answers by size:
//! "1" is 64-bit, "0000000001" (size 10) is not. Under this interface both strings become
//! the same Rust value [1], so is_64_bit cannot tell them apart. No adapter can repair
//! this, because the information is gone before the adapter runs. The interface itself
//! must change.
//!
//! Evidence: composed test fails. CBMC check C on the real C:
//!   checks/bigint_leading_zeros.c → FAILS: "00000110" and "0000000110" (same Rust value,
//!   is_64_bit true vs false).
//! Fix: keep the zeros (rust_interface/good_interfaces/msb_keep_zeros.rs).
//!
//! Run: rustc --edition 2021 --test interface.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt {
    negative: bool,
    digits: Vec<u8>,
}

impl BigInt {
    /// β_from_str: MSB first, leading zeros stripped ("0000" → [0]).
    pub fn from_str(s: &str) -> Self {
        let mut d: Vec<u8> = s.bytes().map(|c| c - b'0').collect();
        while d.len() > 1 && d[0] == 0 { d.remove(0); }
        BigInt { negative: false, digits: d }
    }
    /// α_is_64_bit: C digits; faithful to C's size test.
    pub fn is_64_bit(&self) -> bool { self.digits.len() < 10 }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_from_str() { assert_eq!(BigInt::from_str("007").digits, vec![7]); } // its rule: strip([0,0,7])
    #[test]
    fn local_is_64_bit() {
        // C: size 10 → false.  is_64_bit's rule: input = C digits as-is
        let ten = BigInt { negative: false, digits: vec![0, 0, 0, 0, 0, 0, 0, 0, 0, 1] };
        assert!(!ten.is_64_bit());
    }
    #[test]
    fn composed_from_str_is_64_bit() {
        // C (checks/c_expected.txt): is_64_bit(from_string("0000000001")) == 0
        assert!(!BigInt::from_str("0000000001").is_64_bit()); // FAILS: Rust says true
    }
}
