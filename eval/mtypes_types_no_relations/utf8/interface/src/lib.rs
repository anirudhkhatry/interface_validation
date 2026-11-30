#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Utf8CharValidity {
    pub valid: bool,
    pub next_offset: usize,
}
pub struct Utf8Validity {
    pub valid: bool,
    pub valid_upto: usize,
}
pub struct Utf8String<'a> {
    pub str: Option<&'a [u8]>,
    pub byte_len: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct OwnedUtf8String {
    pub str: Option<Vec<u8>>,
    pub byte_len: usize,
}
pub struct Utf8CharIter<'a> {
    pub str: Option<&'a [u8]>,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct Utf8Char<'a> {
    pub str: Option<&'a [u8]>,
    pub byte_len: u8,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn validate_utf8_char(str: &[u8], offset: usize) -> Utf8CharValidity { unimplemented!() }
pub fn is_utf8_char_boundary(str: &u8) -> bool { unimplemented!() }
pub fn validate_utf8(str: Option<&[u8]>) -> Utf8Validity { unimplemented!() }
pub fn make_utf8_string<'a>(str: Option<&'a [u8]>) -> Utf8String<'a> { unimplemented!() }
pub fn make_utf8_string_lossy(str: Option<&[u8]>) -> OwnedUtf8String { unimplemented!() }
pub fn as_utf8_string<'a>(owned_str: &'a OwnedUtf8String) -> Utf8String<'a> { unimplemented!() }
pub fn free_owned_utf8_string(owned_str: &mut OwnedUtf8String) { unimplemented!() }
pub fn slice_utf8_string<'a>(ustr: Utf8String<'a>, byte_index: usize, byte_len: usize) -> Utf8String<'a> { unimplemented!() }
pub fn make_utf8_char_iter<'a>(ustr: Utf8String<'a>) -> Utf8CharIter<'a> { unimplemented!() }
pub fn next_utf8_char<'a>(iter: &mut Utf8CharIter<'a>) -> Utf8Char<'a> { unimplemented!() }
pub fn nth_utf8_char<'a>(ustr: Utf8String<'a>, char_index: usize) -> Utf8Char<'a> { unimplemented!() }
pub fn utf8_char_count<'a>(ustr: Utf8String<'a>) -> usize { unimplemented!() }
pub fn unicode_code_point<'a>(uchar: Utf8Char<'a>) -> u32 { unimplemented!() }
