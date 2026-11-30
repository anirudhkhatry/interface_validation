#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn hecc_encode_impl(inbuf: &[u8], outbuf: &mut [u8], insize: usize) { unimplemented!() }
pub fn hecc_encode(inbuf: &[u8], insize: usize, outbuf: &mut [u8], outsize: &mut usize) -> bool { unimplemented!() }
pub fn log2uint8(v: u8) -> u8 { unimplemented!() }
pub fn hecc_decode_impl(inbuf: &[u8], outbuf: &mut [u8], insize: usize) -> bool { unimplemented!() }
pub fn hecc_decode(inbuf: &[u8], insize: usize, outbuf: &mut [u8], outsize: &mut usize) -> bool { unimplemented!() }
