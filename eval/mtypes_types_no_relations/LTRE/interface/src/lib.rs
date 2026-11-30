#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Dstate { _opaque: () }
pub struct Nstate { _opaque: () }
pub struct Nfa {
    pub initial: Option<Rc<RefCell<Nstate>>>,
    pub r#final: Option<Rc<RefCell<Nstate>>>,
    pub complemented: bool,
}
pub fn bitset_get(bitset: &[u8], id: u32) -> bool { unimplemented!() }
pub fn bitset_set(bitset: &mut [u8], id: u32) { unimplemented!() }
pub fn nfa_free(nfa: Nfa) { unimplemented!() }
pub fn dfa_free(dfa: Option<Rc<RefCell<Dstate>>>) { unimplemented!() }
pub fn dfa_serialize(dfa: Rc<RefCell<Dstate>>, size: &mut usize) -> Vec<u8> { unimplemented!() }
pub fn dfa_deserialize(buf: &[u8], size: &mut usize) -> Rc<RefCell<Dstate>> { unimplemented!() }
pub fn ltre_parse(regex: &mut &str, error: Option<&mut Option<&'static str>>) -> Nfa { unimplemented!() }
pub fn ltre_fixed_string(string: &[u8]) -> Nfa { unimplemented!() }
pub fn ltre_partial(nfa: &mut Nfa) { unimplemented!() }
pub fn ltre_ignorecase(nfa: &mut Nfa) { unimplemented!() }
pub fn ltre_complement(nfa: &mut Nfa) { unimplemented!() }
pub fn ltre_compile(nfa: Nfa) -> Rc<RefCell<Dstate>> { unimplemented!() }
pub fn ltre_uncompile(dfa: Rc<RefCell<Dstate>>) -> Nfa { unimplemented!() }
pub fn ltre_decompile(dfa: Rc<RefCell<Dstate>>) -> String { unimplemented!() }
pub fn ltre_matches(dfa: Rc<RefCell<Dstate>>, input: &[u8]) -> bool { unimplemented!() }
pub fn ltre_matches_lazy(dfap: &mut Option<Rc<RefCell<Dstate>>>, nfa: Nfa, input: &[u8]) -> bool { unimplemented!() }
