#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn format<T>(args: &mut T, c: u8, len: &mut i32) -> i32 { unimplemented!() }
pub fn ft_printf<T>(s: Option<&[u8]>) -> i32 { unimplemented!() }
pub fn writeint(n: i32, len: &mut i32) -> i32 { unimplemented!() }
pub fn writeuint(n: usize, len: &mut i32) -> i32 { unimplemented!() }
pub fn writehex(n: usize, c: u8, len: &mut i32) -> i32 { unimplemented!() }
pub fn writepoint<T>(ptr: Option<&T>, len: &mut i32) -> i32 { unimplemented!() }
pub fn writechar(c: u8, len: &mut i32) -> i32 { unimplemented!() }
pub fn writestring(s: Option<&[u8]>, len: &mut i32) -> i32 { unimplemented!() }
