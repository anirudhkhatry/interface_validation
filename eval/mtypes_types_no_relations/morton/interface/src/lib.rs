#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Morton {
    pub lo: u32,
    pub hi: u32,
}
pub fn morton(hi: u32, lo: u32) -> u64 { unimplemented!() }
pub fn unmortoner(x: u64) -> u32 { unimplemented!() }
pub fn unmorton(z: u64) -> Morton { unimplemented!() }
