#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct base122_error_t { _opaque: () }
pub struct BitReader<'a> {
    pub r#in: &'a [u8],
    pub len: usize,
    pub curBit: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub struct BitWriter<'a> {
    pub out: Option<&'a mut [u8]>,
    pub len: usize,
    pub curBit: usize,
    pub countOnly: i32,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn is_illegal(val: u8) -> i32 { unimplemented!() }
pub fn get_illegal_index(val: u8) -> u8 { unimplemented!() }
pub fn bitreader_read(reader: &mut BitReader<'_>, nbits: usize, out: &mut u8) -> usize { unimplemented!() }
pub fn bitwriter_write(writer: &mut BitWriter<'_>, nbits: usize, r#in: u8) -> i32 { unimplemented!() }
pub fn base122_encode(r#in: &[u8], in_len: usize, out: Option<&mut [u8]>, out_len: usize, out_written: &mut usize, error: &mut base122_error_t) -> i32 { unimplemented!() }
pub fn base122_decode(r#in: &[u8], in_len: usize, out: Option<&mut [u8]>, out_len: usize, out_written: &mut usize, error: &mut base122_error_t) -> i32 { unimplemented!() }
