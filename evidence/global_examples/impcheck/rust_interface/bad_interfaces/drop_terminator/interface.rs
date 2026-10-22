//! BAD INTERFACE: clause_init drops the terminating 0, consumers still read up to it.
//!
//! What it says:
//!   clause_init         output: Vec = the literals only (a Vec knows its length)
//!   clauses_equivalent  input:  slice = C's array, literals AND the trailing 0
//!   validate_sat        input:  slice = C's array, literals AND the trailing 0
//!
//! Why it is bad: each rule is reasonable and each function passes its own tests. But
//! clauses travel from clause_init to the consumers through a hash table of
//! Box<dyn Any>, not through a call, and the consumers look for a 0 that is no longer
//! there: they read past the end of the Vec. No RBench test calls either function.
//!
//! Evidence: re-adding an equivalent clause in lenient mode panics (C accepts it).
//! CBMC A5: checks/impcheck_terminator.c -DPLAN=0 → FAILS on the empty clause (Rust [], expected [0]).
//!
//! Run: rustc --edition 2021 --test interface.rs -o /tmp/t && /tmp/t

include!("../../common/table_core.rs");

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_clause_init() { assert_eq!(clause_init_drop0(&[1, -2]), vec![1, -2]); } // its rule
    #[test]
    fn local_clauses_equivalent() { // its rule: C arrays incl. the 0
        assert!(clauses_equivalent_c(&[1, -2, 0], &[-2, 1, 0])); // C: true
    }
    #[test]
    fn composed_lenient_readd() {
        // C (lenient): adding clause 7 = {1,-2} twice is accepted (equivalent)
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], clause_init_drop0, clauses_equivalent_c));
        let again = std::panic::catch_unwind(std::panic::AssertUnwindSafe(move || ck.add_axiomatic_clause(7, &[-2, 1], clause_init_drop0, clauses_equivalent_c)));
        assert!(matches!(again, Ok(true)), "C accepts; Rust: {:?}", again.map_err(|_| "panic: index out of bounds")); // FAILS
    }
}
