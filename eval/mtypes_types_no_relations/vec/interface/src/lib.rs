#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct VecInt {
    pub data: Vec<i32>,
    pub length: usize,
    pub capacity: usize,
}
pub fn vec_expand_<T>(data: &mut Vec<T>, length: &usize, capacity: &mut usize) -> i32 { unimplemented!() }
pub fn vec_reserve_<T>(data: &mut Vec<T>, length: &usize, capacity: &mut usize, n: usize) -> i32 { unimplemented!() }
pub fn vec_reserve_po2_<T>(data: &mut Vec<T>, length: &usize, capacity: &mut usize, n: usize) -> i32 { unimplemented!() }
pub fn vec_compact_<T>(data: &mut Vec<T>, length: &usize, capacity: &mut usize) -> i32 { unimplemented!() }
pub fn vec_insert_<T>(data: &mut Vec<T>, length: &usize, capacity: &mut usize, idx: usize) -> i32 { unimplemented!() }
pub fn vec_splice_<T>(data: &mut Vec<T>, length: &usize, capacity: &usize, start: usize, count: usize) { unimplemented!() }
pub fn vec_swapsplice_<T>(data: &mut Vec<T>, length: &usize, capacity: &usize, start: usize, count: usize) { unimplemented!() }
pub fn vec_swap_<T>(data: &mut Vec<T>, length: &usize, capacity: &usize, idx1: usize, idx2: usize) { unimplemented!() }
pub fn vec_int_insert(v: &mut VecInt, idx: usize, val: i32) -> i32 { unimplemented!() }
pub fn vec_int_splice(v: &mut VecInt, start: usize, count: usize) { unimplemented!() }
pub fn vec_int_swapsplice(v: &mut VecInt, start: usize, count: usize) { unimplemented!() }
pub fn vec_int_reserve_po2(v: &mut VecInt, n: usize) -> i32 { unimplemented!() }
pub fn vec_int_expand(v: &mut VecInt) -> i32 { unimplemented!() }
pub fn vec_int_reserve(v: &mut VecInt, n: usize) -> i32 { unimplemented!() }
pub fn vec_int_compact(v: &mut VecInt) -> i32 { unimplemented!() }
pub fn vec_int_swap(v: &mut VecInt, idx1: usize, idx2: usize) { unimplemented!() }
