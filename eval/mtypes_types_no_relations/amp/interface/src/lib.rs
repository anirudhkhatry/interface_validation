#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Amp {
    pub version: i16,
    pub argc: i16,
    pub buf: String,
}
pub fn read_u32_be(buf: &[u8]) -> u32 { unimplemented!() }
pub fn write_u32_be(buf: &mut [u8], n: u32) { unimplemented!() }
pub fn roundtrip(n: u32) -> u32 { unimplemented!() }
pub fn amp_encode(argv: &[&str], argc: usize) -> String { unimplemented!() }
pub fn amp_decode(msg: &mut Amp, buf: &str) { unimplemented!() }
pub fn amp_decode_arg(msg: &mut Amp) -> &str { unimplemented!() }
