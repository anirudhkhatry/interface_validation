#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Value {
    pub value: Vec<u8>,
    pub len: usize,
}
pub struct BtreeKey {
    pub key: Vec<u8>,
    pub len: usize,
}
pub struct Entry {
    pub key: BtreeKey,
    pub value: Value,
}
pub struct EntryList {
    pub entries: Vec<Entry>,
    pub len: usize,
    pub cap: usize,
}
pub fn min_size(a: usize, b: usize) -> usize { unimplemented!() }
pub fn calc_key_hash(key: &[u8], key_len: usize) -> u32 { unimplemented!() }
pub fn new_btree<T>() -> Box<T> { unimplemented!() }
pub fn new_node<K, V, N>(key: &K, key_len: usize, value: &V, value_len: usize) -> Box<N> { unimplemented!() }
pub fn find_entry<'a, T, K>(self_: &'a mut T, key: &K, key_len: usize) -> Option<&'a mut Value> { unimplemented!() }
pub fn add_entry<T, K, V>(self_: &mut T, key: &K, key_len: usize, value: &V, value_len: usize) { unimplemented!() }
pub fn free_tree<T>(self_: &mut Option<Box<T>>) { unimplemented!() }
pub fn remove_entry<T, K>(self_: Option<&mut T>, key: &K, key_len: usize) { unimplemented!() }
pub fn list_entries<T>(self_: Option<&T>) -> Option<Box<EntryList>> { unimplemented!() }
pub fn get_entry_count<T>(self_: Option<&T>) -> usize { unimplemented!() }
pub fn free_entry_list(list: &mut Option<Box<EntryList>>) { unimplemented!() }
