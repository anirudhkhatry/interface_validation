#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Aces { _opaque: () }
pub struct Channel { _opaque: () }
pub struct CipherMessage { _opaque: () }
pub struct Matrix3D { _opaque: () }
pub struct Pair { _opaque: () }
pub struct Parameters { _opaque: () }
pub struct PolyArray { _opaque: () }
pub struct Polynomial { _opaque: () }
pub struct SharedInfo { _opaque: () }
pub struct Xgcd { _opaque: () }
pub struct Matrix2D {
    pub dim: usize,
    pub data: Vec<u64>,
}
pub fn max(a: u64, b: u64) -> u64 { unimplemented!() }
pub fn min(a: u64, b: u64) -> u64 { unimplemented!() }
pub fn clamp(min_value: u64, max_value: u64, value: u64) -> u64 { unimplemented!() }
pub fn gcd(x: u64, y: u64) -> u64 { unimplemented!() }
pub fn xgcd(x: u64, y: u64) -> Xgcd { unimplemented!() }
pub fn are_coprime(x: u64, y: u64) -> i32 { unimplemented!() }
pub fn matrix2d_row(matrix: &mut Matrix2D, row: usize) -> &mut [u64] { unimplemented!() }
pub fn matrix2d_get(matrix: &Matrix2D, row: usize, col: usize) -> u64 { unimplemented!() }
pub fn matrix2d_set(matrix: &mut Matrix2D, row: usize, col: usize, value: u64) { unimplemented!() }
pub fn init_channel(arg1: &mut Channel, p: u64, q: u64, w: u64) -> i32 { unimplemented!() }
pub fn matrix3d_get(lambda: &mut Matrix3D, idx: usize) -> &mut Matrix2D { unimplemented!() }
pub fn matrix2d_multiply(m: &Matrix2D, invm: &Matrix2D, result: &mut Matrix2D, r#mod: u64) -> i32 { unimplemented!() }
pub fn swap_transform(m: &mut Matrix2D, invm: &mut Matrix2D, r#mod: u64) -> i32 { unimplemented!() }
pub fn linear_mix_transform(m: &mut Matrix2D, invm: &mut Matrix2D, r#mod: u64) -> i32 { unimplemented!() }
pub fn scale_transform(m: &mut Matrix2D, invm: &mut Matrix2D, r#mod: u64) -> i32 { unimplemented!() }
pub fn matrix2d_eye(m: &mut Matrix2D) -> i32 { unimplemented!() }
pub fn fill_random_invertible_pairs(m: &mut Matrix2D, invm: &mut Matrix2D, r#mod: u64, iterations: usize) -> i32 { unimplemented!() }
pub fn poly_equal(arg1: &Polynomial, arg2: &Polynomial) -> i32 { unimplemented!() }
pub fn poly_free(poly: &mut Polynomial) { unimplemented!() }
pub fn set_polynomial(p: &mut Polynomial, coeffs: &mut [i64], size: usize) -> i32 { unimplemented!() }
pub fn get_polynomial(p: &mut Polynomial, size: usize) -> i32 { unimplemented!() }
pub fn get_polyarray(p: &mut PolyArray, size: usize) -> i32 { unimplemented!() }
pub fn set_zero(p: &mut Polynomial) -> i32 { unimplemented!() }
pub fn coef_sum(poly: Option<&Polynomial>) -> i64 { unimplemented!() }
pub fn poly_degree(poly: &Polynomial) -> u64 { unimplemented!() }
pub fn poly_fit(poly: Option<&mut Polynomial>, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_mul(poly1: &Polynomial, poly2: &Polynomial, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_add(poly1: &Polynomial, poly2: &Polynomial, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_sub(poly1: &Polynomial, poly2: &Polynomial, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_lshift(poly1: &Polynomial, poly2: &Polynomial, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_mod(poly1: &mut Polynomial, poly2: &Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_sub_scaler(poly: &Polynomial, scaler: u64, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn poly_add_scaler(poly: &Polynomial, scaler: u64, result: &mut Polynomial, r#mod: u64) -> i32 { unimplemented!() }
pub fn generate_error(q: u64, message: u64, rm: &mut Polynomial) -> i32 { unimplemented!() }
pub fn generate_vanisher(p: u64, q: u64, e: &mut Polynomial) -> u64 { unimplemented!() }
pub fn generate_linear(p: u64, q: u64, b: &mut Polynomial) -> u64 { unimplemented!() }
pub fn generate_u(channel: &Channel, param: &Parameters, u: &mut Polynomial) -> i32 { unimplemented!() }
pub fn generate_secret(channel: &Channel, param: &Parameters, u: &Polynomial, secret: &mut PolyArray, lambda: &mut Matrix3D) -> i32 { unimplemented!() }
pub fn generate_f0(channel: &Channel, param: &Parameters, f0: &mut PolyArray) -> i32 { unimplemented!() }
pub fn generate_f1(channel: &Channel, param: &Parameters, f0: &PolyArray, x: &PolyArray, u: &Polynomial, f1: &mut Polynomial) -> i32 { unimplemented!() }
pub fn set_aces(aces: &mut Aces, dim: usize, mem: &mut [u8], size: usize) -> i32 { unimplemented!() }
pub fn init_aces(p: u64, q: u64, dim: u64, aces: &mut Aces) -> i32 { unimplemented!() }
pub fn aces_encrypt(aces: &Aces, message: &[u64], size: usize, result: &mut CipherMessage) -> i32 { unimplemented!() }
pub fn aces_decrypt(aces: &Aces, message: &CipherMessage, size: usize, result: &mut u64) -> i32 { unimplemented!() }
pub fn aces_add(arg1: &CipherMessage, arg2: &CipherMessage, arg3: &SharedInfo, arg4: &mut CipherMessage) -> i32 { unimplemented!() }
pub fn aces_mul(arg1: &CipherMessage, arg2: &CipherMessage, arg3: &SharedInfo, arg4: &mut CipherMessage) -> i32 { unimplemented!() }
pub fn aces_refresh(info: &SharedInfo, a: &mut CipherMessage, k: u64) -> i32 { unimplemented!() }
pub fn randinverse(value: u64) -> Pair { unimplemented!() }
pub fn randrange(lower: u64, upper: u64) -> u64 { unimplemented!() }
pub fn normal_rand(mean: f64, stddev: f64) -> f64 { unimplemented!() }
