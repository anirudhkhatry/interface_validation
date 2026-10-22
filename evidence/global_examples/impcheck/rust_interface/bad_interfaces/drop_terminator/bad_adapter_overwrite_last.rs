//! BAD ADAPTER: writes the 0 OVER the last literal instead of appending it (off by one).
//!
//! What it does: c(v) = { v[len-1] = 0; v }
//!
//! Why it is bad: the slice now ends in 0, so nothing crashes, but the last literal is
//! lost. impcheck is a TRUSTED proof checker: with this adapter it accepts a duplicate
//! clause that is not equivalent ({1,-2} vs {1,-3} both become [1,0]) and mis-evaluates
//! models. The bug is silent, so testing for crashes would miss it.
//!
//! Evidence: both tests fail. CBMC: checks/impcheck_terminator.c -DPLAN=2 → FAILS with
//! one literal ([x] becomes [0], expected [x, 0]).
//!
//! Run: rustc --edition 2021 --test bad_adapter_overwrite_last.rs -o /tmp/t && /tmp/t

include!("../../common/table_core.rs");

pub fn overwrite_last(v: Vec<i32>) -> Vec<i32> { let mut v = v; if let Some(l) = v.last_mut() { *l = 0; } v }
fn init_with_adapter(d: &[i32]) -> Vec<i32> { overwrite_last(clause_init_drop0(d)) }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_rejects_non_equivalent_duplicate() {
        // C (lenient): clause 7 = {1,-2}, then {1,-3} with the same id → REJECTED
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], init_with_adapter, clauses_equivalent_c));
        assert!(!ck.add_axiomatic_clause(7, &[1, -3], init_with_adapter, clauses_equivalent_c)); // FAILS: accepted
    }
    #[test]
    fn adapter_validate_sat() {
        // C: clause {1,-2} under model {-1,-2} is satisfied (by -2) → validate_sat true
        let mut ck = Checker::new(false);
        ck.add_axiomatic_clause(1, &[1, -2], init_with_adapter, clauses_equivalent_c);
        assert!(ck.validate_sat(1, &[-1, -2], satisfied_c)); // FAILS: -2 was overwritten by 0
    }
}
