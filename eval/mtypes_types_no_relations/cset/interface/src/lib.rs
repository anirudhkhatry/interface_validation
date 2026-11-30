#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn XXH_swap32(x: u32) -> u32 { unimplemented!() }
pub fn XXH64_round(acc: u64, input: u64) -> u64 { unimplemented!() }
pub fn XXH64_mergeRound(acc: u64, val: u64) -> u64 { unimplemented!() }
pub fn XXH64_avalanche(h64: u64) -> u64 { unimplemented!() }
pub fn XXH_readLE64(memPtr: Option<&[u8]>) -> u64 { unimplemented!() }
pub fn XXH_readLE64_align(ptr: Option<&[u8]>) -> u64 { unimplemented!() }
pub fn XXH_read32(memPtr: Option<&[u8]>) -> u32 { unimplemented!() }
pub fn XXH_readLE32(ptr: Option<&[u8]>) -> u32 { unimplemented!() }
pub fn XXH_readLE32_align(ptr: Option<&[u8]>) -> u32 { unimplemented!() }
pub fn XXH64_finalize(h64: u64, ptr: Option<&[u8]>, len: usize) -> u64 { unimplemented!() }
pub fn XXH64_endian_align(input: Option<&[u8]>, len: usize, seed: u64) -> u64 { unimplemented!() }
pub fn XXH64_endian_align_h(input: Option<&[u8]>, len: usize, seed: u64) -> u64 { unimplemented!() }
pub fn XXH64(input: Option<&[u8]>, len: usize, seed: u64) -> u64 { unimplemented!() }
pub fn XXH64_h(input: Option<&[u8]>, len: usize, seed: u64) -> u64 { unimplemented!() }
pub fn cset__hash1_callback(memptr: Option<&[u8]>, size: usize) -> u64 { unimplemented!() }
pub fn cset__hash2_callback(memptr: Option<&[u8]>, size: usize) -> u64 { unimplemented!() }
