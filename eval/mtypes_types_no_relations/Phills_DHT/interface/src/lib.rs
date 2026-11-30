#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct DhtState {
    pub table: Option<Vec<usize>>,
    pub lower_bound: u32,
    pub upper_bound: u32,
}
pub fn dht_init() { unimplemented!() }
pub fn dht_init_table(new_lower_bound: u32, new_upper_bound: u32, migrate: bool) -> bool { unimplemented!() }
pub fn dht_is_initialised() -> bool { unimplemented!() }
pub fn dht_get_lower_bound() -> u32 { unimplemented!() }
pub fn dht_get_upper_bound() -> u32 { unimplemented!() }
pub fn dht_get_size() -> u32 { unimplemented!() }
pub fn dht_read(location: u32) -> usize { unimplemented!() }
pub fn dht_write(location: u32, data: usize) { unimplemented!() }
pub fn dht_st_install(st: &DhtState) { unimplemented!() }
pub fn dht_st_save(st: &mut DhtState) { unimplemented!() }
pub fn dht_init_st() -> DhtState { unimplemented!() }
pub fn dht_is_initialised_st(st: &DhtState) -> bool { unimplemented!() }
pub fn dht_get_lower_bound_st(st: &DhtState) -> u32 { unimplemented!() }
pub fn dht_get_upper_bound_st(st: &DhtState) -> u32 { unimplemented!() }
pub fn dht_get_size_st(st: &DhtState) -> u32 { unimplemented!() }
pub fn dht_read_st(st: &DhtState, location: u32) -> usize { unimplemented!() }
pub fn dht_write_st(st: &mut DhtState, location: u32, data: usize) { unimplemented!() }
pub fn dht_init_table_st(st: &mut DhtState, new_lower_bound: u32, new_upper_bound: u32, migrate: bool) -> bool { unimplemented!() }
pub fn syslog(priority: i32, format: &str) { unimplemented!() }
