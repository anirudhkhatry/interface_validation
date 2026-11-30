#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn generate_matrix(matrix: &mut Option<Vec<Vec<f32>>>, x: usize, y: usize, random: bool) -> i32 { unimplemented!() }
pub fn free_matrix(matrix: &mut Option<Vec<Vec<f32>>>, x: usize) -> i32 { unimplemented!() }
pub fn multiply(m1: &[Vec<f32>], m2: &[Vec<f32>], r: &mut [Vec<f32>], x1: usize, y1: usize, x2: usize, y2: usize, method: i32) -> i32 { unimplemented!() }
pub fn algorithm1(m1: &[Vec<f32>], m2: &[Vec<f32>], r: &mut [Vec<f32>], x1: usize, y1: usize, x2: usize, y2: usize) -> i32 { unimplemented!() }
pub fn algorithm2(a: &[Vec<f32>], bb: &[Vec<f32>], c: &mut [Vec<f32>], size: usize) -> i32 { unimplemented!() }
pub fn algorithm3(m1: &[Vec<f32>], m2: &[Vec<f32>], r: &mut [Vec<f32>], x1: usize, y1: usize, x2: usize, y2: usize) -> i32 { unimplemented!() }
pub fn _mm256_loadu_ps(p: &[f32]) -> [f32; 8] { unimplemented!() }
pub fn _mm256_mul_ps(a: [f32; 8], b: [f32; 8]) -> [f32; 8] { unimplemented!() }
pub fn print_array(matrix: &[Vec<f32>], x: usize, y: usize, name: &str, r#type: &str) -> i32 { unimplemented!() }
pub fn print_float_array(matrix: &[Vec<f32>], x: usize, y: usize) -> i32 { unimplemented!() }
