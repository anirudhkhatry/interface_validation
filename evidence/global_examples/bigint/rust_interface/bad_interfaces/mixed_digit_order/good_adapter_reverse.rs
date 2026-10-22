//! GOOD ADAPTER: reverse the digits between from_str and add (and back for to_int).
//!
//! What it does: c(digits) = digits reversed, inserted on the flows from_str → add and
//! add → to_int of rust_interface/bad_interfaces/mixed_digit_order/interface.rs.
//!
//! Why it is good: the two rules differ only by order, and reversal loses nothing, so
//! for every C input, reverse(from_str's output) is exactly what add expects. It is
//! correct on all inputs, not just tested ones.
//!
//! Evidence: CBMC proves it on the real C for every 1–3 digit string:
//!   checks/bigint_edge.c -DADAPTER_REVERSE → SUCCESSFUL.
//!
//! Run: rustc --edition 2021 --test good_adapter_reverse.rs -o /tmp/t && /tmp/t

#[derive(Clone, Debug, PartialEq)]
pub struct BigInt { negative: bool, digits: Vec<u8> }

// ---- the plan's functions, unchanged from rust_interface/bad_interfaces/mixed_digit_order/interface.rs ----
impl BigInt {
    pub fn from_str(s: &str) -> Self { BigInt { negative: false, digits: s.bytes().map(|c| c - b'0').collect() } }
    pub fn to_int(&self) -> i64 { self.digits.iter().fold(0, |acc, &d| acc * 10 + d as i64) }
    pub fn add(&self, other: &Self) -> Self { // LSB first
        let (a, b) = (&self.digits, &other.digits);
        let mut out = Vec::new(); let mut carry = 0u8;
        for i in 0..a.len().max(b.len()) {
            let s = carry + a.get(i).copied().unwrap_or(0) + b.get(i).copied().unwrap_or(0);
            out.push(s % 10); carry = s / 10;
        }
        if carry > 0 { out.push(carry); }
        BigInt { negative: false, digits: out }
    }
}

// ---- the adapter: c(β_from_str(x)) = α_add(x), and c(β_add(y)) = α_to_int(y) ----
pub fn reverse(x: &BigInt) -> BigInt {
    BigInt { negative: x.negative, digits: x.digits.iter().rev().copied().collect() }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_composed_from_str_add_to_int() {
        // C: add(from_string "12", from_string "9") -> 21
        let (a, b) = (BigInt::from_str("12"), BigInt::from_str("9"));
        let r = reverse(&reverse(&a).add(&reverse(&b)));
        assert_eq!(r.to_int(), 21);
    }
    #[test]
    fn adapter_on_cbmc_witness() {
        // CBMC's A5 witness on the real C: "903"
        let a = BigInt::from_str("903");
        assert_eq!(reverse(&a).digits, vec![3, 0, 9]); // what add's rule expects
    }
}
