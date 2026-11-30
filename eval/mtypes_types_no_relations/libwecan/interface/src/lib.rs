#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn compute_indexes(startbit: u16, len: u8, endianness: u8, offset_lsb: &mut u16, byte_idx_lsb: &mut usize, byte_idx_msb: &mut usize) { unimplemented!() }
pub fn frame_to_local(frame: &[u8], byte_idx_lsb: usize, byte_idx_msb: usize, endianness: u8) -> u64 { unimplemented!() }
pub fn extract(frame: &[u8], startbit: u16, len: u8, signedness: u8, endianness: u8) -> u64 { unimplemented!() }
pub fn insert(frame: &mut [u8], startbit: u16, len: u8, can_value: u64, endianness: u8) { unimplemented!() }
pub fn encode_uint64_t(frame: &mut [u8], phy_value: u64, startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) { unimplemented!() }
pub fn encode_int64_t(frame: &mut [u8], phy_value: i64, startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) { unimplemented!() }
pub fn encode_double(frame: &mut [u8], phy_value: f64, startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) { unimplemented!() }
pub fn encode_float(frame: &mut [u8], phy_value: f32, startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) { unimplemented!() }
pub fn decode_uint64_t(frame: &mut [u8], startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) -> u64 { unimplemented!() }
pub fn decode_int64_t(frame: &mut [u8], startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) -> i64 { unimplemented!() }
pub fn decode_double(frame: &mut [u8], startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) -> f64 { unimplemented!() }
pub fn decode_float(frame: &mut [u8], startbit: u16, len: u8, endianness: u8, factor: f64, offset: f64) -> f32 { unimplemented!() }
