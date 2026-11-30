#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Bitset {
    pub flip: bool,
    pub size: usize,
    pub count: usize,
    pub array: Vec<u8>,
}
pub fn cb_bitset_count(bs: &Bitset) -> usize { unimplemented!() }
pub fn cb_bitset_size(bs: &Bitset) -> usize { unimplemented!() }
pub fn cb_bitset_test(bs: &Bitset, idx: usize) -> bool { unimplemented!() }
pub fn cb_bitset_any(bs: &Bitset) -> bool { unimplemented!() }
pub fn cb_bitset_none(bs: &Bitset) -> bool { unimplemented!() }
pub fn cb_bitset_all(bs: &Bitset) -> bool { unimplemented!() }
pub fn cb_bitset_set(bs: &mut Bitset, idx: usize, value: bool) { unimplemented!() }
pub fn cb_bitset_reset(bs: &mut Bitset) { unimplemented!() }
pub fn cb_bitset_flip(bs: &mut Bitset) { unimplemented!() }
pub fn cb_bitset_new(nb_bits: usize) -> Box<Bitset> { unimplemented!() }
pub fn cb_bitset_delete(bs: Box<Bitset>) { unimplemented!() }
pub fn cb_bitset_to_string(bs: &Bitset) -> String { unimplemented!() }
pub fn cb_bitset_write(bs: &Bitset, path: &str) { unimplemented!() }
pub fn cb_bitset_read(path: &str) -> Box<Bitset> { unimplemented!() }
