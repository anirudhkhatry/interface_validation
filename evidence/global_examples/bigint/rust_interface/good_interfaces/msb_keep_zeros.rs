//! GOOD INTERFACE: one meaning for BigInt everywhere.
//!
//! What it says, for EVERY function that makes or reads a BigInt:
//!   digits   = C's digits array exactly: most significant first, leading zeros where C has them
//!   negative = C's is_negative
//!
//! Why it is good: all producers (from_str, from_int, add) and all consumers (add, eq,
//! to_int, is_64_bit) agree. No adapters are needed, nothing C can observe is lost, and a
//! BigInt means the same thing whoever made it. add may still compute least-significant-
//! first internally; that is a private detail, not part of the interface.
//!
//! Evidence: every composed test matches C (checks/c_expected.txt). CBMC:
//!   bigint_leading_zeros.c -DKEEP_ZEROS and bigint_fanin.c -DFROM_INT_MSB → SUCCESSFUL.
//!
//! Run: rustc --edition 2021 --test msb_keep_zeros.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug)]
pub struct BigInt {
    negative: bool,
    digits: Vec<u8>,
}

fn strip(d: &mut Vec<u8>) { while d.len() > 1 && d[0] == 0 { d.remove(0); } } // C: remove_leading_zeros

impl BigInt {
    pub fn from_str(s: &str) -> Self {
        BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() } // keeps zeros, as C
    }
    pub fn from_int(n: i64) -> Self {
        let mut d: Vec<u8> = n.to_string().bytes().map(|c| c - b'0').collect();
        strip(&mut d); // C strips (bigint_from_int calls remove_leading_zeros)
        BigInt { negative: false, digits: d }
    }
    pub fn to_int(&self) -> i64 { self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64) }
    pub fn is_64_bit(&self) -> bool { self.digits.len() < 10 }
    pub fn add(&self, other: &Self) -> Self {
        // internal LSB computation is fine: the interface is MSB on both sides
        let a: Vec<u8> = self.digits.iter().rev().copied().collect();
        let b: Vec<u8> = other.digits.iter().rev().copied().collect();
        let mut out = Vec::new();
        let mut carry = 0u8;
        for i in 0..a.len().max(b.len()) {
            let s = carry + a.get(i).copied().unwrap_or(0) + b.get(i).copied().unwrap_or(0);
            out.push(s % 10);
            carry = s / 10;
        }
        if carry > 0 { out.push(carry); }
        out.reverse();
        strip(&mut out); // C's add ends with remove_leading_zeros
        BigInt { negative: false, digits: out }
    }
}

impl PartialEq for BigInt {
    fn eq(&self, o: &Self) -> bool {
        // C's bigint_eq strips leading zeros on copies before comparing
        let (mut a, mut b) = (self.digits.clone(), o.digits.clone());
        strip(&mut a); strip(&mut b);
        self.negative == o.negative && a == b
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    // every expected value below is C's answer (checks/c_expected.txt)
    #[test]
    fn composed_from_str_add_to_int() { assert_eq!(BigInt::from_str("12").add(&BigInt::from_str("9")).to_int(), 21); }
    #[test]
    fn composed_from_int_add() { assert_eq!(BigInt::from_int(12).add(&BigInt::from_str("9")).to_int(), 21); }
    #[test]
    fn composed_rbench_test2() { assert!(BigInt::from_int(100) == BigInt::from_str("100")); }
    #[test]
    fn composed_is_64_bit() {
        assert!(!BigInt::from_str("0000000001").is_64_bit());
        assert!(BigInt::from_str("1").is_64_bit());
    }
    #[test]
    fn digits_match_c() {
        assert_eq!(BigInt::from_str("903").digits, vec![9, 0, 3]);
        assert_eq!(BigInt::from_int(12).digits, vec![1, 2]);
        assert_eq!(BigInt::from_str("12").add(&BigInt::from_str("9")).digits, vec![2, 1]);
    }
}
