// Shared by the impcheck plans and adapters (pulled in with `include!`).
//
// The clause table as RBench types it (rust_interface/given_crustbench/hash.rs):
//     hash_table_insert(&mut self, key: u64, val: Box<dyn std::any::Any>) -> bool
//     hash_table_find(&self, key: u64) -> Option<&Box<dyn std::any::Any>>
// so a clause crosses from its producer (clause_init) to its consumers ONLY through
// the heap, as an untyped Box. No call edge links them, and the Rust type records
// nothing about whether the trailing 0 is present.
//
// C (c_src/lrat_check.c): clause_init returns calloc(nb_lits+1) with cls[nb_lits] = 0
// (:45-50). Three consumers read "until the termination zero":
//   check_clause's hint loop (:83-85), clauses_equivalent (:136-151),
//   lrat_check_validate_sat (:264-268).

use std::any::Any;
use std::collections::HashMap;

pub struct Checker { table: HashMap<u64, Box<dyn Any>>, lenient: bool }

impl Checker {
    pub fn new(lenient: bool) -> Self { Checker { table: HashMap::new(), lenient } }
    fn find(&self, id: u64) -> Option<&Vec<i32>> { self.table.get(&id).and_then(|b| b.downcast_ref::<Vec<i32>>()) }
}

/// C's clauses_equivalent, faithful: each side is read UNTIL ITS 0.
pub fn clauses_equivalent_c(left: &[i32], right: &[i32]) -> bool {
    let mut i = 0;
    while left[i] != 0 {
        let mut found = false;
        let mut j = 0;
        while right[j] != 0 { if right[j] == left[i] { found = true; break; } j += 1; }
        if !found { return false; }
        i += 1;
    }
    let ls = i;
    let mut j = 0; while right[j] != 0 { j += 1; }
    ls == j
}

/// C's validate_sat inner loop, faithful: is the clause satisfied by `model`?
pub fn satisfied_c(cls: &[i32], model: &[i32]) -> bool {
    let mut i = 0;
    while cls[i] != 0 { if model.contains(&cls[i]) { return true; } i += 1; }
    false
}

/// The same consumers if the rule says "the slice holds the literals only".
pub fn clauses_equivalent_len(left: &[i32], right: &[i32]) -> bool {
    left.iter().all(|l| right.contains(l)) && left.len() == right.len()
}
pub fn satisfied_len(cls: &[i32], model: &[i32]) -> bool { cls.iter().any(|l| model.contains(l)) }

impl Checker {
    /// C's lrat_check_add_axiomatic_clause (:155-170): insert; in lenient mode a
    /// duplicate id is accepted iff the clauses are equivalent.
    pub fn add_axiomatic_clause(&mut self, id: u64, lits: &[i32],
                                init: fn(&[i32]) -> Vec<i32>,
                                equiv: fn(&[i32], &[i32]) -> bool) -> bool {
        let cls = init(lits);
        if self.table.contains_key(&id) {
            return self.lenient && self.find(id).map_or(false, |old| equiv(old, &cls));
        }
        self.table.insert(id, Box::new(cls));
        true
    }
    /// C's lrat_check_validate_sat (:258-275), for clause ids 1..=n.
    pub fn validate_sat(&self, n: u64, model: &[i32], sat: fn(&[i32], &[i32]) -> bool) -> bool {
        (1..=n).all(|id| self.find(id).map_or(false, |c| sat(c, model)))
    }
}

/// C's clause_init with the trailing 0 (the C convention).
pub fn clause_init_keep0(data: &[i32]) -> Vec<i32> { let mut v = data.to_vec(); v.push(0); v }
/// clause_init that drops the 0 (natural with Vec, which knows its length).
pub fn clause_init_drop0(data: &[i32]) -> Vec<i32> { data.to_vec() }
