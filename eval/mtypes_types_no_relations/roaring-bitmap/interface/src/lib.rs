#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Rset {
    pub buffer: Vec<u16>,
    pub size: u32,
}
pub fn rset_is_empty(set: &Rset) -> bool { unimplemented!() }
pub fn rset_is_full(set: &Rset) -> bool { unimplemented!() }
pub fn rset_is_bitset(set: &Rset) -> bool { unimplemented!() }
pub fn rset_is_array(set: &Rset) -> bool { unimplemented!() }
pub fn rset_is_inverted_array(set: &Rset) -> bool { unimplemented!() }
pub fn rset_cardinality(set: &Rset) -> u32 { unimplemented!() }
pub fn rset_truncate(set: &mut Rset) -> bool { unimplemented!() }
pub fn rset_fill(set: &mut Rset) -> bool { unimplemented!() }
pub fn rset_length_for(cardinality: u32) -> usize { unimplemented!() }
pub fn rset_length(set: &Rset) -> usize { unimplemented!() }
pub fn rset_contains_array(set: &Rset, item: u16) -> bool { unimplemented!() }
pub fn rset_contains_bitset(set: &Rset, item: u16) -> bool { unimplemented!() }
pub fn rset_contains(set: &Rset, item: u16) -> bool { unimplemented!() }
pub fn rset_new() -> Option<Box<Rset>> { unimplemented!() }
pub fn rset_free(set: Box<Rset>) { unimplemented!() }
pub fn rset_add(set: &mut Rset, item: u16) -> bool { unimplemented!() }
pub fn rset_equals(set: &Rset, comparison: &Rset) -> bool { unimplemented!() }
pub fn rset_invert(set: &Rset, result: &mut Rset) -> bool { unimplemented!() }
pub fn rset_intersection(a: &Rset, b: &Rset, result: &mut Rset) -> bool { unimplemented!() }
pub fn rset_export(set: &Rset) -> &[u16] { unimplemented!() }
pub fn rset_import(buffer: Option<&[u16]>, length: usize) -> Option<Box<Rset>> { unimplemented!() }
pub fn rset_copy(set: &Rset) -> Option<Box<Rset>> { unimplemented!() }
