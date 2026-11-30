#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct FloatDecoder { _opaque: () }
pub struct FloatEncoder { _opaque: () }
pub struct BitReader<'a> {
    pub data: &'a [u8],
    pub len: usize,
    pub v: u64,
    pub n: u32,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn bitslen(x: u64) -> i32 { unimplemented!() }
pub fn leading_zero64(u: u64) -> i32 { unimplemented!() }
pub fn trailing_zero64(u: u64) -> i32 { unimplemented!() }
pub fn bit_readbuf(br: &mut BitReader<'_>) -> i32 { unimplemented!() }
pub fn read_bits(br: &mut BitReader<'_>, nbits: u32) -> u64 { unimplemented!() }
pub fn read_bit(br: &mut BitReader<'_>) -> u64 { unimplemented!() }
pub fn can_read_bitfast(br: &BitReader<'_>) -> bool { unimplemented!() }
pub fn read_bitfast(br: &mut BitReader<'_>) -> bool { unimplemented!() }
pub fn float_encoder_init(s: &mut FloatEncoder) -> i32 { unimplemented!() }
pub fn float_encode_write(s: &mut FloatEncoder, v: f64) -> i32 { unimplemented!() }
pub fn float_encode_flush(s: &mut FloatEncoder, dst: &mut [u8], len: &mut usize) -> i32 { unimplemented!() }
pub fn float_cache_print(s: &FloatEncoder) -> i32 { unimplemented!() }
pub fn float_decode_block(s: &mut FloatDecoder, data: &[u8], len: usize, res: &mut [f64], res_len: &mut usize) -> i32 { unimplemented!() }
