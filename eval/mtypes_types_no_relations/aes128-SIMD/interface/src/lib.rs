#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn RemovePadding(input: &[u8], inputLen: usize) -> usize { unimplemented!() }
pub fn g_mult(a: u8, b: u8) -> u8 { unimplemented!() }
pub fn InvSub(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn Sub(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn Shift(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn InvShift(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn Columns(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn InvColumns(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn Add(state: &mut [[u8; 4]; 4], RoundKey: &[[u8; 4]; 4]) { unimplemented!() }
pub fn Expansion(Key: &[u8; 16], w: &mut [u8; 176]) { unimplemented!() }
pub fn PadBuffer(input: &[u8], inputLen: usize, output: &mut Vec<u8>, outputLen: &mut usize) { unimplemented!() }
pub fn Cipher(r#in: &[u8; 16], out: &mut [u8; 16], w: &[u8; 176]) { unimplemented!() }
pub fn InvCipher(r#in: &[u8; 16], out: &mut [u8; 16], w: &[u8; 176]) { unimplemented!() }
pub fn base64_encode(input: &[u8], len: i32) -> String { unimplemented!() }
pub fn g_mult_sse(first: std::arch::x86_64::__m128i, second: std::arch::x86_64::__m128i) -> std::arch::x86_64::__m128i { unimplemented!() }
pub fn Columns_sse(state: &mut [[u8; 4]; 4]) { unimplemented!() }
pub fn g_mult_sse_byte(first: u8, second: u8) -> u8 { unimplemented!() }
