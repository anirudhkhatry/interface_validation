//! GOOD INTERFACE (with a stated precondition): drop the 0 everywhere; consumers use the slice length.
//!
//! What it says:
//!   clause_init output and every consumer input: slice = the literals only
//!   precondition: every literal is non-zero (true for DIMACS / LRAT input)
//!
//! Why it is good, and when: it is more idiomatic than keeping the 0, and the producer
//! and all consumers agree. It is correct ONLY under the precondition: a C clause ends
//! at its first 0, while the Rust Vec keeps everything. The checker finds this and makes
//! the precondition explicit instead of leaving it implicit.
//!
//! Evidence: composed tests match C. CBMC:
//!   checks/impcheck_terminator.c -DPLAN=3 → SUCCESSFUL
//!   checks/impcheck_terminator.c -DPLAN=3 -DALLOW_ZERO_LITS → FAILS on literals [a, b, 0].
//!
//! Run: rustc --edition 2021 --test drop_terminator_everywhere.rs -o /tmp/t && /tmp/t

include!("../common/table_core.rs");

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn composed_lenient_readd() {
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], clause_init_drop0, clauses_equivalent_len));
        assert!(ck.add_axiomatic_clause(7, &[-2, 1], clause_init_drop0, clauses_equivalent_len)); // C: accepted
        assert!(!ck.add_axiomatic_clause(7, &[1, -3], clause_init_drop0, clauses_equivalent_len)); // C: rejected
    }
    #[test]
    fn composed_validate_sat() {
        let mut ck = Checker::new(false);
        ck.add_axiomatic_clause(1, &[1, -2], clause_init_drop0, clauses_equivalent_len);
        ck.add_axiomatic_clause(2, &[2], clause_init_drop0, clauses_equivalent_len);
        assert!(ck.validate_sat(2, &[1, 2], satisfied_len));
        assert!(!ck.validate_sat(2, &[-1, -2], satisfied_len));
    }
    #[test]
    fn outside_domain_differs_from_c() {
        // C: clause_init([5, 0, 7]) = [5,0,7,0]; consumers see {5}.  Rust plan B sees {5,0,7}.
        // This test PASSES by showing the difference: plan B is only correct when literals != 0.
        let c_view = vec![5];
        assert_ne!(clause_init_drop0(&[5, 0, 7]), c_view);
    }
}
