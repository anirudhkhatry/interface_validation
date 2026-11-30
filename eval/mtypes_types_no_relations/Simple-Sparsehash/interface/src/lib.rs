#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct SparseArray<T> {
    pub maximum: usize,
    pub groups: Vec<SparseArrayGroup<T>>,
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct SparseArrayGroup<T> {
    pub count: u32,
    pub group: Vec<(usize, T)>,
    pub bitmap: [u32; 2],
    pub _p: core::marker::PhantomData<(T,)>,
}
pub struct SparseBucket {
    pub key: Vec<u8>,
    pub klen: usize,
    pub val: Vec<u8>,
    pub vlen: usize,
    pub hash: u64,
}
pub struct SparseDict {
    pub bucket_max: usize,
    pub bucket_count: usize,
    pub buckets: Option<Box<SparseArray<SparseBucket>>>,
}
pub fn hash_fnv1a(key: &[u8], klen: usize) -> u64 { unimplemented!() }
pub fn charbit(position: u32) -> u32 { unimplemented!() }
pub fn modbit(position: u32) -> u32 { unimplemented!() }
pub fn popcount_32(x: u32) -> u32 { unimplemented!() }
pub fn position_to_offset(bitmap: &[u32], position: u32) -> u32 { unimplemented!() }
pub fn is_position_occupied(bitmap: &[u32], position: u32) -> i32 { unimplemented!() }
pub fn set_position(bitmap: &mut [u32], position: u32) { unimplemented!() }
pub fn _sparse_array_group_set<T>(arr: &mut SparseArrayGroup<T>, i: u32, val: &T, vlen: usize) -> i32 { unimplemented!() }
pub fn _sparse_array_group_get<'a>(arr: &'a SparseArrayGroup<SparseBucket>, i: u32, outsize: Option<&mut usize>) -> Option<&'a SparseBucket> { unimplemented!() }
pub fn _sparse_array_group_free<T>(arr: &mut SparseArrayGroup<T>) -> i32 { unimplemented!() }
pub fn sparse_array_init(element_size: usize, maximum: u32) -> Option<Box<SparseArray<SparseBucket>>> { unimplemented!() }
pub fn sparse_array_set<T>(arr: Option<&mut SparseArray<T>>, i: u32, val: &T, vlen: usize) -> i32 { unimplemented!() }
pub fn sparse_array_get<'a>(arr: Option<&'a SparseArray<SparseBucket>>, i: u32, outsize: Option<&mut usize>) -> Option<&'a SparseBucket> { unimplemented!() }
pub fn sparse_array_free(arr: Option<Box<SparseArray<SparseBucket>>>) -> i32 { unimplemented!() }
pub fn sparse_dict_init() -> Option<Box<SparseDict>> { unimplemented!() }
pub fn _create_and_insert_new_bucket(array: Option<&mut SparseArray<SparseBucket>>, i: u32, key: &[u8], klen: usize, value: &[u8], vlen: usize, key_hash: u64) -> i32 { unimplemented!() }
pub fn _rehash_and_grow_table(dict: &mut SparseDict) -> i32 { unimplemented!() }
pub fn sparse_dict_set(dict: &mut SparseDict, key: &[u8], klen: usize, value: &[u8], vlen: usize) -> i32 { unimplemented!() }
pub fn sparse_dict_get<'a>(dict: &'a SparseDict, key: &[u8], klen: usize, outsize: Option<&mut usize>) -> Option<&'a [u8]> { unimplemented!() }
pub fn sparse_dict_free(dict: Box<SparseDict>) -> i32 { unimplemented!() }
