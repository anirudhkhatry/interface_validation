#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Matrix {
    pub n_rows: usize,
    pub n_cols: usize,
    pub vals: Vec<f64>,
}
pub fn avalanche(hash: fn(&mut [u8], usize, &mut [u32]), ins: &mut dyn std::io::Read, max_iter: usize, results: &mut Matrix) { unimplemented!() }
pub fn matrix_alloc(n_rows: usize, n_cols: usize) -> Box<Matrix> { unimplemented!() }
pub fn matrix_free(M: Option<Box<Matrix>>) { unimplemented!() }
pub fn matrix_fprintf(fout: &mut dyn std::io::Write, format: &str, M: Option<&Matrix>) { unimplemented!() }
pub fn matrix_get(M: &Matrix, row: usize, col: usize) -> f64 { unimplemented!() }
pub fn matrix_set(M: &mut Matrix, row: usize, col: usize, val: f64) { unimplemented!() }
