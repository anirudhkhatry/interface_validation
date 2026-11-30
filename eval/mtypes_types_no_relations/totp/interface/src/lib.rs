#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn unpack32(x: u32, a: &mut [u8]) { unimplemented!() }
pub fn unpack64(x: u64, a: &mut [u8]) { unimplemented!() }
pub fn pack32(a: &[u8]) -> u32 { unimplemented!() }
pub fn rotl(x: u32, n: i32) -> u32 { unimplemented!() }
pub fn memset<'a>(s: &'a mut [u8], c: i32, n: usize) -> &'a mut [u8] { unimplemented!() }
pub fn memcpy<'a>(dst: &'a mut [u8], src: &[u8], n: usize) -> &'a mut [u8] { unimplemented!() }
pub fn strlen(s: &[i8]) -> usize { unimplemented!() }
