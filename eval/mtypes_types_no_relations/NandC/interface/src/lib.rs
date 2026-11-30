#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn nand(a: bool, b: bool) -> bool { unimplemented!() }
pub fn not(a: bool) -> bool { unimplemented!() }
pub fn or(a: bool, b: bool) -> bool { unimplemented!() }
pub fn and(a: bool, b: bool) -> bool { unimplemented!() }
pub fn xor(a: bool, b: bool) -> bool { unimplemented!() }
pub fn add_bit(a: bool, b: bool, carry: bool, carry_result: &mut bool) -> bool { unimplemented!() }
pub fn half_sub(a: bool, b: bool, carry_result: &mut bool) -> bool { unimplemented!() }
pub fn sub_bit(a: bool, b: bool, carry: bool, carry_result: &mut bool) -> bool { unimplemented!() }
pub fn add_u4(a: u8, b: u8) -> u8 { unimplemented!() }
pub fn sub_u4(a: u8, b: u8) -> u8 { unimplemented!() }
