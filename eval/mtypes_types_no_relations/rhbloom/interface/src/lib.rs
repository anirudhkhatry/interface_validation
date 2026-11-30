#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Rhbloom {
    pub count: usize,
    pub nbuckets: usize,
    pub buckets: Option<Vec<usize>>,
    pub k: usize,
    pub m: usize,
    pub bits: Option<Vec<u8>>,
}
pub fn rhbloom_mix(key: usize) -> usize { unimplemented!() }
pub fn rhbloom_testadd(rhbloom: &mut Rhbloom, key: usize, add: bool) -> bool { unimplemented!() }
pub fn rhbloom_test(rhbloom: &mut Rhbloom, key: usize) -> bool { unimplemented!() }
pub fn rhbloom_memsize(rhbloom: &Rhbloom) -> usize { unimplemented!() }
pub fn rhbloom_upgraded(rhbloom: &Rhbloom) -> bool { unimplemented!() }
pub fn rhbloom_clear(rhbloom: &mut Rhbloom) { unimplemented!() }
pub fn rhbloom_new(n: usize, p: f64) -> Option<Box<Rhbloom>> { unimplemented!() }
pub fn rhbloom_new_with_allocator<T>(n: usize, p: f64, malloc: Option<fn(usize) -> Option<Box<T>>>, free: Option<fn(Box<T>)>) -> Option<Box<Rhbloom>> { unimplemented!() }
pub fn rhbloom_free(rhbloom: Box<Rhbloom>) { unimplemented!() }
pub fn rhbloom_add(rhbloom: &mut Rhbloom, key: usize) -> bool { unimplemented!() }
