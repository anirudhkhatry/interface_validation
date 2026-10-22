//! GOOD ADAPTER: append the 0 when the clause is created, before it goes into the table.
//!
//! What it does: c(v) = v ++ [0], applied by clause_init (the producer) in
//! rust_interface/bad_interfaces/drop_terminator/interface.rs.
//!
//! Why it is good: one producer feeds three consumers through the table. Fixing the
//! producer gives every consumer what it expects, for every input, with one change.
//!
//! Evidence: composed tests match C. CBMC: checks/impcheck_terminator.c -DPLAN=1 → SUCCESSFUL.
//!
//! Run: rustc --edition 2021 --test good_adapter_push_zero_at_producer.rs -o /tmp/t && /tmp/t

include!("../../common/table_core.rs");

pub fn push_zero(v: Vec<i32>) -> Vec<i32> { let mut v = v; v.push(0); v }
fn init_with_adapter(d: &[i32]) -> Vec<i32> { push_zero(clause_init_drop0(d)) }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adapter_lenient_readd() {
        let mut ck = Checker::new(true);
        assert!(ck.add_axiomatic_clause(7, &[1, -2], init_with_adapter, clauses_equivalent_c));
        assert!(ck.add_axiomatic_clause(7, &[-2, 1], init_with_adapter, clauses_equivalent_c));
        assert!(!ck.add_axiomatic_clause(7, &[1, -3], init_with_adapter, clauses_equivalent_c));
    }
    #[test]
    fn adapter_validate_sat() {
        let mut ck = Checker::new(false);
        ck.add_axiomatic_clause(1, &[1, -2], init_with_adapter, clauses_equivalent_c);
        assert!(ck.validate_sat(1, &[1], satisfied_c));
    }
}
