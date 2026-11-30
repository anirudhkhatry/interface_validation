#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct StringT {
    pub bytes: Vec<u8>,
    pub size: usize,
}
pub fn new_string(size: usize) -> Box<StringT> { unimplemented!() }
pub fn string_len(str: &StringT) -> usize { unimplemented!() }
pub fn string_substr(str: &StringT, pos: usize, len: usize) -> Box<StringT> { unimplemented!() }
pub fn new_string_from_bytes(bytes: &[u8]) -> Box<StringT> { unimplemented!() }
pub fn string_free(str: Box<StringT>) { unimplemented!() }
pub fn string_bytes(str: &StringT) -> Vec<u8> { unimplemented!() }
pub fn string_eq(left: &StringT, right: &StringT) -> i32 { unimplemented!() }
pub fn string_copy(str: &StringT) -> Box<StringT> { unimplemented!() }
pub fn string_concat(first: &mut StringT, second: &StringT) -> Box<StringT> { unimplemented!() }
pub fn string_t_is_space_char(byte: u8) -> i32 { unimplemented!() }
pub fn string_startswith(str: &StringT, suffix: &[u8]) -> i32 { unimplemented!() }
pub fn string_endswith(str: &StringT, prefix: &[u8]) -> i32 { unimplemented!() }
pub fn string_find(str: &StringT, chars: &[u8]) -> i32 { unimplemented!() }
pub fn string_strip(str: &StringT) -> Box<StringT> { unimplemented!() }
pub fn string_split(str: &StringT, arr_size: Option<&mut usize>) -> Vec<Box<StringT>> { unimplemented!() }
pub fn string_split_by(str: &StringT, arr_size: Option<&mut usize>, split_chars: &[u8]) -> Vec<Box<StringT>> { unimplemented!() }
pub fn string_join_arr(str_arr: &[Box<StringT>], arr_size: usize, space_chars: &[u8]) -> Box<StringT> { unimplemented!() }
