//! BAD ADAPTER: put the `reverse` inside add (the consumer) when two producers disagree.
//!
//! What it does: for rust_interface/bad_interfaces/fanin_from_int_lsb/interface.rs, add reads its inputs as
//! least-significant-first, which is right for from_int's BigInts.
//!
//! Why it is bad: add also receives from_str's BigInts, which are most-significant-first.
//! add cannot tell which kind it got, because the Rust type does not say. The adapter
//! fixes the edge it was written for and breaks the other one.
//!
//! Evidence: from_int inputs pass; from_str inputs give 30 instead of 21.
//! CBMC fan-in check: checks/bigint_fanin.c → FAILS (no consumer-side adapter exists).
//!
//! Run: rustc --edition 2021 --test bad_adapter_reverse_in_add.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt { negative: bool, digits: Vec<u8> }

impl BigInt {
    pub fn from_str(s: &str) -> Self { BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() } } // MSB
    pub fn from_int(mut n: i64) -> Self { // least significant first
        let mut d = Vec::new();
        loop { d.push((n % 10) as u8); n /= 10; if n == 0 { break; } }
        BigInt { negative: false, digits: d }
    }
    pub fn to_int(&self) -> i64 { self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64) }
    /// add with the adapter on its inputs: treat inputs as LSB (correct for from_int only)
    pub fn add(&self, other: &Self) -> Self {
        let (a, b) = (&self.digits, &other.digits); // consumer-side "reverse": read as LSB
        let mut out = Vec::new(); let mut carry = 0u8;
        for i in 0..a.len().max(b.len()) {
            let s = carry + a.get(i).copied().unwrap_or(0) + b.get(i).copied().unwrap_or(0);
            out.push(s % 10); carry = s / 10;
        }
        if carry > 0 { out.push(carry); }
        out.reverse(); // return MSB, as to_int expects
        BigInt { negative: false, digits: out }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_from_int_inputs() { // C: 12 + 9 = 21
        assert_eq!(BigInt::from_int(12).add(&BigInt::from_int(9)).to_int(), 21); // passes
    }
    #[test]
    fn adapter_from_str_inputs() { // C: 12 + 9 = 21
        assert_eq!(BigInt::from_str("12").add(&BigInt::from_str("9")).to_int(), 21); // FAILS: 30
    }
}
