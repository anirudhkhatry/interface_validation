//! GOOD INTERFACE: keep C's trailing 0 in the Vec, for the producer and all consumers.
//!
//! What it says: Vec<i32> / &[i32] == C's int array, literals followed by 0, everywhere.
//!
//! Why it is good: producer and all three consumers (clauses_equivalent, validate_sat,
//! check_clause's hint loop) agree on what a clause looks like, for EVERY input,
//! with no assumption about the literals.
//!
//! Evidence: all composed tests match C. CBMC: checks/impcheck_terminator.c -DPLAN=1 → SUCCESSFUL.
//!
//! Run: rustc --edition 2021 --test keep_terminator.rs -o /tmp/t && /tmp/t

include!("../common/table_core.rs");

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn composed_lenient_readd() {
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], clause_init_keep0, clauses_equivalent_c));
        assert!(ck.add_axiomatic_clause(7, &[-2, 1], clause_init_keep0, clauses_equivalent_c)); // C: accepted
        assert!(!ck.add_axiomatic_clause(7, &[1, -3], clause_init_keep0, clauses_equivalent_c)); // C: rejected
    }
    #[test]
    fn composed_validate_sat() {
        let mut ck = Checker::new(false);
        ck.add_axiomatic_clause(1, &[1, -2], clause_init_keep0, clauses_equivalent_c);
        ck.add_axiomatic_clause(2, &[2], clause_init_keep0, clauses_equivalent_c);
        assert!(ck.validate_sat(2, &[1, 2], satisfied_c));   // C: true
        assert!(!ck.validate_sat(2, &[-1, -2], satisfied_c)); // C: false
    }
    #[test]
    fn composed_empty_clause() { // the CBMC witness for the bad plan
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(3, &[], clause_init_keep0, clauses_equivalent_c));
        assert!(ck.add_axiomatic_clause(3, &[], clause_init_keep0, clauses_equivalent_c)); // C: accepted
    }
}
