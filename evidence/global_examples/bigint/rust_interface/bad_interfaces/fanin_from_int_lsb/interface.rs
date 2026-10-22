//! BAD INTERFACE: two producers of BigInt use different digit orders.
//!
//! What it says:
//!   from_str  output: most significant digit first (as C)
//!   from_int  output: least significant digit first (what a `n % 10` loop produces)
//!   add, eq, to_int input: most significant digit first
//!
//! Why it is bad: add, eq and to_int receive BigInts from both producers, and a Rust
//! BigInt does not record who made it. A [1,2] from from_str means 12; a [1,2] from
//! from_int means 21. No consumer can be written that is right for both. Looking at one
//! edge at a time misses this: each edge on its own can be fixed (identity, resp. reverse).
//!
//! Evidence: RBench's own test `from_int(100) == from_str("100")` fails, and
//! from_int(12) + from_str("9") gives 30 instead of 21. CBMC fan-in check:
//!   checks/bigint_fanin.c → FAILS: "42" from from_str and 24 from from_int are the same Rust value [4,2].
//! Fix: normalize at the producer, rust_interface/bad_interfaces/fanin_from_int_lsb/good_adapter_normalize_at_producer.rs.
//!
//! Run: rustc --edition 2021 --test interface.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug)]
pub struct BigInt {
    negative: bool,
    digits: Vec<u8>,
}

impl BigInt {
    /// β_from_str: MSB first.
    pub fn from_str(s: &str) -> Self {
        BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() }
    }
    /// β_from_int: LSB first. Correct for its own rule.
    pub fn from_int(mut n: i64) -> Self {
        let mut d = Vec::new();
        loop { d.push((n % 10) as u8); n /= 10; if n == 0 { break; } }
        BigInt { negative: false, digits: d }
    }
    /// α_to_int: MSB first.
    pub fn to_int(&self) -> i64 {
        self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64)
    }
    /// α_add / β_add: MSB first (C's own loop, reading from the end).
    pub fn add(&self, other: &Self) -> Self {
        let (a, b) = (&self.digits, &other.digits);
        let n = a.len().max(b.len());
        let mut out = vec![0u8; n];
        let mut carry = 0u8;
        for i in 0..n {
            let mut s = carry;
            if i < a.len() { s += a[a.len() - 1 - i]; }
            if i < b.len() { s += b[b.len() - 1 - i]; }
            out[n - 1 - i] = s % 10;
            carry = s / 10;
        }
        if carry > 0 { out.insert(0, carry); }
        BigInt { negative: false, digits: out }
    }
}

impl PartialEq for BigInt {
    /// α_eq: MSB first (C's bigint_eq compares digit arrays).
    fn eq(&self, o: &Self) -> bool { self.negative == o.negative && self.digits == o.digits }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_from_str() { assert_eq!(BigInt::from_str("12").digits, vec![1, 2]); }
    #[test]
    fn local_from_int() { assert_eq!(BigInt::from_int(12).digits, vec![2, 1]); } // its rule: reverse([1,2])
    #[test]
    fn local_add() {
        let a = BigInt { negative: false, digits: vec![1, 2] };
        let b = BigInt { negative: false, digits: vec![9] };
        assert_eq!(a.add(&b).digits, vec![2, 1]); // C: [2,1]
    }
    #[test]
    fn composed_rbench_test2() {
        // C: bigint_eq(from_int(100), from_string("100")) == 1   (RBench test2.rs:5-8)
        assert!(BigInt::from_int(100) == BigInt::from_str("100")); // FAILS
    }
    #[test]
    fn composed_from_int_add() {
        // C: add(from_int 12, from_string 9) -> to_int = 21
        let r = BigInt::from_int(12).add(&BigInt::from_str("9"));
        assert_eq!(r.to_int(), 21, "composed Rust gives {}", r.to_int()); // FAILS: 30
    }
}
