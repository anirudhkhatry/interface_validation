//! BAD ADAPTERS: no adapter can fix from_str → is_64_bit when from_str strips zeros.
//!
//! What they do (three plausible attempts, for rust_interface/bad_interfaces/strip_leading_zeros/interface.rs):
//!   identity, "pad to 10 digits", "restore one leading zero".
//!
//! Why they are bad, and why EVERY adapter is: from_str("1") and from_str("0000000001")
//! are the same Rust value, so any adapter turns them into the same thing, and is_64_bit
//! then gives the same answer for both. C gives different answers (true / false), so
//! one of them is always wrong. The fix must change the interface (keep the zeros).
//!
//! Evidence: all three adapter tests fail. CBMC check C proves no adapter exists:
//!   checks/bigint_leading_zeros.c → FAILS with "00000110" vs "0000000110".
//!
//! Run: rustc --edition 2021 --test bad_adapters_none_can_work.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt { negative: bool, digits: Vec<u8> }

impl BigInt {
    pub fn from_str(s: &str) -> Self { // strips leading zeros (the bad interface)
        let mut d: Vec<u8> = s.bytes().map(|c| c - b'0').collect();
        while d.len() > 1 && d[0] == 0 { d.remove(0); }
        BigInt { negative: false, digits: d }
    }
    pub fn is_64_bit(&self) -> bool { self.digits.len() < 10 }
}

fn identity(x: &BigInt) -> BigInt { x.clone() }
fn pad_to_ten(x: &BigInt) -> BigInt { // "C strings were up to 10 chars"
    let mut d = vec![0u8; 10usize.saturating_sub(x.digits.len())];
    d.extend(&x.digits);
    BigInt { negative: x.negative, digits: d }
}
fn pad_one(x: &BigInt) -> BigInt { // "restore one leading zero"
    let mut d = vec![0u8]; d.extend(&x.digits);
    BigInt { negative: x.negative, digits: d }
}

/// C's answers (checks/c_expected.txt): "1" → is_64_bit = 1, "0000000001" → 0
fn agrees_with_c(c: fn(&BigInt) -> BigInt) -> bool {
    c(&BigInt::from_str("1")).is_64_bit() == true && c(&BigInt::from_str("0000000001")).is_64_bit() == false
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_identity() { assert!(agrees_with_c(identity)); } // FAILS
    #[test]
    fn adapter_pad_to_ten() { assert!(agrees_with_c(pad_to_ten)); } // FAILS
    #[test]
    fn adapter_pad_one() { assert!(agrees_with_c(pad_one)); } // FAILS
    #[test]
    fn same_rust_input_for_both() { // why every adapter fails
        assert_eq!(BigInt::from_str("1"), BigInt::from_str("0000000001"));
    }
}
