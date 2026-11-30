#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Bitset {
    pub words: Vec<u32>,
    pub n_words: usize,
}
pub fn bindex(b: usize) -> usize { unimplemented!() }
pub fn boffset(b: usize) -> usize { unimplemented!() }
pub fn bitset_set(bitset: &mut Bitset, b: usize) { unimplemented!() }
pub fn bitset_clear(bitset: &mut Bitset, b: usize) { unimplemented!() }
pub fn bitset_get(bitset: &Bitset, b: usize) -> i32 { unimplemented!() }
pub fn bitset_clear_all(bitset: &mut Bitset) { unimplemented!() }
pub fn bitset_set_all(bitset: &mut Bitset) { unimplemented!() }
pub fn bitset_union(a: &mut Bitset, b: &Bitset) { unimplemented!() }
pub fn bitset_intersect(a: &mut Bitset, b: &Bitset) { unimplemented!() }
pub fn bitset_toggle_all(bitset: &mut Bitset) -> &mut Bitset { unimplemented!() }
pub fn bitset_create(nbits: i32) -> Box<Bitset> { unimplemented!() }
pub fn bitset_remove(bitset: Box<Bitset>) { unimplemented!() }
