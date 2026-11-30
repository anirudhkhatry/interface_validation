#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn unpack0_8(base: u32, r#in: &[u8], out: &mut [u32]) -> usize { unimplemented!() }
pub fn pack0_x(base: u32, r#in: &[u32], out: &mut [u8], length: usize) -> usize { unimplemented!() }
pub fn unpack0_x(base: u32, r#in: &[u8], out: &mut [u32], length: usize) -> usize { unimplemented!() }
pub fn linsearch0_x(base: u32, r#in: &[u8], length: usize, value: u32, found: &mut i32) -> usize { unimplemented!() }
pub fn required_bits(v: u32) -> usize { unimplemented!() }
pub fn for_compressed_size_bits(length: usize, bits: usize) -> usize { unimplemented!() }
pub fn for_compressed_size_unsorted(r#in: &[u32], length: usize) -> usize { unimplemented!() }
pub fn for_compressed_size_sorted(r#in: &[u32], length: usize) -> usize { unimplemented!() }
pub fn for_compress_bits(r#in: &[u32], out: &mut [u8], length: usize, base: u32, bits: usize) -> usize { unimplemented!() }
pub fn for_compress_unsorted(r#in: &[u32], out: &mut [u8], length: usize) -> usize { unimplemented!() }
pub fn for_compress_sorted(r#in: &[u32], out: &mut [u8], length: usize) -> usize { unimplemented!() }
pub fn for_uncompress_bits(r#in: &[u8], out: &mut [u32], length: usize, base: u32, bits: usize) -> usize { unimplemented!() }
pub fn for_uncompress(r#in: &[u8], out: &mut [u32], length: usize) -> usize { unimplemented!() }
pub fn for_append_unsorted(r#in: &mut [u8], length: usize, value: u32) -> usize { unimplemented!() }
pub fn for_append_sorted(r#in: &mut [u8], length: usize, value: u32) -> usize { unimplemented!() }
pub fn for_append_bits(r#in: &mut [u8], length: usize, base: u32, bits: usize, value: u32) -> usize { unimplemented!() }
pub fn for_select_bits(r#in: &[u8], base: u32, bits: usize, index: usize) -> u32 { unimplemented!() }
pub fn for_select(r#in: &[u8], index: usize) -> u32 { unimplemented!() }
pub fn for_linear_search(r#in: &[u8], length: usize, value: u32) -> usize { unimplemented!() }
pub fn for_linear_search_bits(r#in: &[u8], length: usize, base: u32, bits: usize, value: u32) -> usize { unimplemented!() }
pub fn for_lower_bound_search(r#in: &[u8], length: usize, value: u32, actual: &mut u32) -> usize { unimplemented!() }
pub fn for_lower_bound_search_bits(r#in: &[u8], length: usize, base: u32, bits: usize, value: u32, actual: &mut u32) -> usize { unimplemented!() }
