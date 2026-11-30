#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct hamt_node_ { _opaque: () }
pub struct KeyValue<'a, T> {
    pub key: Option<&'a T>,
    pub value: Option<&'a T>,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub struct Hamt<'a, T> {
    pub root: Box<hamt_node_>,
    pub size: i32,
    pub hash_fn: fn(Option<&T>) -> u32,
    pub equals_fn: fn(Option<&T>, Option<&T>) -> bool,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub fn hamt_fnv1_hash(key: &[u8], len: usize) -> u32 { unimplemented!() }
pub fn hamt_get_symbol(hash: u32, lvl: i32) -> i32 { unimplemented!() }
pub fn hamt_int_hash(key: &i32) -> u32 { unimplemented!() }
pub fn hamt_str_hash(key: &str) -> u32 { unimplemented!() }
pub fn hamt_int_equals(a: Option<&i32>, b: Option<&i32>) -> bool { unimplemented!() }
pub fn hamt_str_equals(a: Option<&str>, b: Option<&str>) -> bool { unimplemented!() }
pub fn new_hamt<'a, T>(hash_fn: fn(Option<&T>) -> u32, equals_fn: fn(Option<&T>, Option<&T>) -> bool) -> Box<Hamt<'a, T>> { unimplemented!() }
pub fn hamt_size<'a, T>(trie: &Hamt<'a, T>) -> i32 { unimplemented!() }
pub fn hamt_set<'a, T>(trie: &mut Hamt<'a, T>, key: Option<&'a T>, value: Option<&'a T>, conflict_kv: &mut KeyValue<'a, T>) -> bool { unimplemented!() }
pub fn hamt_search<'a, 'b, T>(trie: &'b mut Hamt<'a, T>, key: Option<&T>) -> Option<&'b mut KeyValue<'a, T>> { unimplemented!() }
pub fn hamt_remove<'a, T>(trie: &mut Hamt<'a, T>, key: Option<&T>, removed_kv: &mut KeyValue<'a, T>) -> bool { unimplemented!() }
pub fn hamt_destroy<'a, T>(trie: Box<Hamt<'a, T>>, deallocate_fn: Option<fn(Option<&T>)>) { unimplemented!() }
pub fn hamt_print<'a, T>(trie: &Hamt<'a, T>, str_fn: for<'b> fn(Option<&'b T>) -> &'b str) { unimplemented!() }
