//! BAD ADAPTER: fix only the consumer that crashed (clauses_equivalent), not the others.
//!
//! What it does: clauses_equivalent switches to the slice length; validate_sat and
//! check_clause's hint loop still read up to the 0.
//!
//! Why it is bad: clause_init's output reaches three consumers through the table. The
//! fix covers one flow and leaves the other two broken. It only looks fixed because the
//! failing test happened to exercise clauses_equivalent.
//!
//! Evidence: the fixed consumer passes; validate_sat still panics (C returns false).
//!
//! Run: rustc --edition 2021 --test bad_adapter_fix_one_consumer.rs -o /tmp/t && /tmp/t

include!("../../common/table_core.rs");

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_fixed_consumer_ok() {
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], clause_init_drop0, clauses_equivalent_len));
        assert!(ck.add_axiomatic_clause(7, &[-2, 1], clause_init_drop0, clauses_equivalent_len)); // ok
    }
    #[test]
    fn adapter_other_consumer_still_broken() {
        let mut ck = Checker::new(false);
        ck.add_axiomatic_clause(1, &[-1, -2], clause_init_drop0, clauses_equivalent_len);
        // C: clause {-1,-2} under model {1, 2} → unsatisfied → validate_sat false
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(move || ck.validate_sat(1, &[1, 2], satisfied_c)));
        assert!(matches!(r, Ok(false)), "C: false; Rust: {:?}", r.map_err(|_| "panic: index out of bounds")); // FAILS
    }
}
