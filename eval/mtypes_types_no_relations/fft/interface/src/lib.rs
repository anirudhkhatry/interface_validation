#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct FftComplex {
    pub real: f32,
    pub imag: f32,
}
pub fn fft_clz(n: usize) -> usize { unimplemented!() }
pub fn next_reversed_n(reversed_n: usize, shift: usize) -> usize { unimplemented!() }
pub fn fft(x: &[FftComplex], X: &mut [FftComplex], logsize: usize) { unimplemented!() }
pub fn fft_inplace(x: &mut [FftComplex], logsize: usize) { unimplemented!() }
