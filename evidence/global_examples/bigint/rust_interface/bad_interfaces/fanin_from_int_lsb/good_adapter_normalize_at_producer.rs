//! GOOD ADAPTER: convert at the producer, so every BigInt has one meaning.
//!
//! What it does: from_int may compute least-significant-first internally but reverses
//! before returning. The adapter sits at the producer, not at the consumer.
//!
//! Why it is good: after it, every BigInt in the program is most-significant-first,
//! whoever made it. add, eq and to_int need no adapters at all. When several producers
//! feed one consumer through the same Rust type, this placement works and placing the
//! adapter at the consumer does not.
//!
//! Evidence: from_int, from_str and mixed inputs all match C, including RBench's
//! from_int(100) == from_str("100").
//!
//! Run: rustc --edition 2021 --test good_adapter_normalize_at_producer.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt { negative: bool, digits: Vec<u8> }

impl BigInt {
    pub fn from_str(s: &str) -> Self { BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() } }
    pub fn from_int(mut n: i64) -> Self {
        let mut d = Vec::new();
        loop { d.push((n % 10) as u8); n /= 10; if n == 0 { break; } }
        d.reverse(); // ← adapter, applied by the producer
        BigInt { negative: false, digits: d }
    }
    pub fn to_int(&self) -> i64 { self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64) }
    pub fn add(&self, other: &Self) -> Self { // MSB in, MSB out (C's loop)
        let (a, b) = (&self.digits, &other.digits);
        let n = a.len().max(b.len());
        let mut out = vec![0u8; n]; let mut carry = 0u8;
        for i in 0..n {
            let mut s = carry;
            if i < a.len() { s += a[a.len() - 1 - i]; }
            if i < b.len() { s += b[b.len() - 1 - i]; }
            out[n - 1 - i] = s % 10; carry = s / 10;
        }
        if carry > 0 { out.insert(0, carry); }
        BigInt { negative: false, digits: out }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_from_int_inputs() { assert_eq!(BigInt::from_int(12).add(&BigInt::from_int(9)).to_int(), 21); }
    #[test]
    fn adapter_from_str_inputs() { assert_eq!(BigInt::from_str("12").add(&BigInt::from_str("9")).to_int(), 21); }
    #[test]
    fn adapter_mixed_inputs() { assert_eq!(BigInt::from_int(12).add(&BigInt::from_str("9")).to_int(), 21); }
    #[test]
    fn adapter_rbench_test2() { assert!(BigInt::from_int(100) == BigInt::from_str("100")); }
}
