//! BAD INTERFACE: from_str and add disagree on digit order.
//!
//! What it says:
//!   from_str  output: digits = C digits, most significant first (as C stores them)
//!   to_int    input:  digits = C digits, most significant first
//!   add       input and output: digits REVERSED, least significant first (handy for carrying)
//!
//! Why it is bad: each rule is fine alone, and each function below follows its own rule,
//! so every per-function test passes. But from_str hands add a most-significant-first
//! vector that add reads as least-significant-first: "12" + "9" gives 3 instead of 21.
//! Only a check that compares from_str's output rule with add's input rule (A5) sees it.
//!
//! Evidence: composed test fails (Rust 3, C 21). CBMC on the real C:
//!   checks/bigint_edge.c → A5 FAILS on "903" ([9,0,3] given, [3,0,9] expected).
//! Fix: the adapter rust_interface/bad_interfaces/mixed_digit_order/good_adapter_reverse.rs, or align the rules (rust_interface/good_interfaces/msb_keep_zeros.rs).
//!
//! Run: rustc --edition 2021 --test interface.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt {
    negative: bool,
    digits: Vec<u8>,
}

impl BigInt {
    /// β_from_str: MSB first, like C's `digits[i] = n[i] - '0'`.
    pub fn from_str(s: &str) -> Self {
        BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() }
    }
    /// α_to_int: MSB first, like C's `result = result * 10 + digits[i]`.
    pub fn to_int(&self) -> i64 {
        self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64)
    }
    /// α_add / β_add: LSB first. Correct for its own rule.
    pub fn add(&self, other: &Self) -> Self {
        let (a, b) = (&self.digits, &other.digits);
        let mut out = Vec::new();
        let mut carry = 0u8;
        for i in 0..a.len().max(b.len()) {
            let s = carry + a.get(i).copied().unwrap_or(0) + b.get(i).copied().unwrap_or(0);
            out.push(s % 10);
            carry = s / 10;
        }
        if carry > 0 { out.push(carry); }
        BigInt { negative: false, digits: out }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    // ---- local tests: each function against its own rule (inputs built by that rule) ----
    #[test]
    fn local_from_str() { assert_eq!(BigInt::from_str("12").digits, vec![1, 2]); } // C: [1,2]
    #[test]
    fn local_to_int() { assert_eq!(BigInt { negative: false, digits: vec![1, 2] }.to_int(), 12); }
    #[test]
    fn local_add() {
        // C: 12 + 9 = 21.  add's rule: inputs [2,1] and [9], output [1,2]
        let a = BigInt { negative: false, digits: vec![2, 1] };
        let b = BigInt { negative: false, digits: vec![9] };
        assert_eq!(a.add(&b).digits, vec![1, 2]);
    }
    // ---- composed: what a user of the migrated library sees ----
    #[test]
    fn composed_from_str_add_to_int() {
        // C (checks/c_expected.txt): add(from_string "12", from_string "9") -> to_int = 21
        let r = BigInt::from_str("12").add(&BigInt::from_str("9"));
        assert_eq!(r.to_int(), 21, "composed Rust gives {}", r.to_int()); // FAILS: Rust gives 3
    }
}
