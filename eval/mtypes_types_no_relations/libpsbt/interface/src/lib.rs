#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn compactsize_peek_length(chsize: u8) -> u32 { unimplemented!() }
pub fn compactsize_length(data: usize) -> u32 { unimplemented!() }
pub fn serialize_u8(dest: &mut [u8], data: u8) { unimplemented!() }
pub fn serialize_u16(dest: &mut [u8], data: u16) { unimplemented!() }
pub fn serialize_u32(dest: &mut [u8], data: u32) { unimplemented!() }
pub fn serialize_u64(dest: &mut [u8], data: usize) { unimplemented!() }
pub fn compactsize_write(dest: &mut [u8], size: usize) { unimplemented!() }
pub fn base62_encode<'a>(src: &[u8], len: usize, out: Option<&'a mut [u8]>, out_capacity: usize, out_len: Option<&mut usize>) -> Option<&'a mut [u8]> { unimplemented!() }
pub fn base64_encode<'a>(src: &[u8], len: usize, out: Option<&'a mut [u8]>, out_capacity: usize, out_len: Option<&mut usize>) -> Option<&'a mut [u8]> { unimplemented!() }
pub fn base64_decode<'a>(src: &[u8], len: usize, out: Option<&'a mut [u8]>, out_capacity: usize, out_size: &mut usize) -> Option<&'a mut [u8]> { unimplemented!() }
pub fn compactsize_read(data: &[u8], err: Option<&mut i32>) -> usize { unimplemented!() }
