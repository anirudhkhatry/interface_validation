#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Timespec {
    pub tv_sec: i64,
    pub tv_nsec: i64,
}
pub fn clock_gettime(clk: i32, tp: &mut Timespec) -> i32 { unimplemented!() }
pub fn getentropy(buf: &mut [u8], len: usize) -> i32 { unimplemented!() }
pub fn nanosleep(req: &Timespec, rem: Option<&mut Timespec>) -> i32 { unimplemented!() }
pub fn ulidgen_r(ulid: &mut [u8; 27]) { unimplemented!() }
