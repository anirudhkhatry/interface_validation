#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct BigInt {
    pub is_negative: bool,
    pub digits: Option<Rc<RefCell<Vec<i64>>>>,
    pub size: usize,
}
pub fn bigint_zero() -> BigInt { unimplemented!() }
pub fn bigint_is_64_bit(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_remove_leading_zeros(n: &mut BigInt) { unimplemented!() }
pub fn bigint_from_int(n: i64) -> BigInt { unimplemented!() }
pub fn bigint_to_int(n: BigInt) -> i64 { unimplemented!() }
pub fn bigint_copy(n: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_gt(a: BigInt, b: BigInt) -> bool { unimplemented!() }
pub fn bigint_eq(a: BigInt, b: BigInt) -> bool { unimplemented!() }
pub fn bigint_eqzero(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_ltzero(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_gtzero(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_lezero(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_gezero(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_abs(n: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_ge(a: BigInt, b: BigInt) -> bool { unimplemented!() }
pub fn bigint_lt(a: BigInt, b: BigInt) -> bool { unimplemented!() }
pub fn bigint_le(a: BigInt, b: BigInt) -> bool { unimplemented!() }
pub fn bigint_is_even(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_is_odd(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_from_string(n: &str) -> BigInt { unimplemented!() }
pub fn bigint_print(n: BigInt) { unimplemented!() }
pub fn bigint_sub(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_add(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_inc(n: &mut BigInt) -> BigInt { unimplemented!() }
pub fn bigint_dec(n: &mut BigInt) -> BigInt { unimplemented!() }
pub fn bigint_mul(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_divmod(numerator: BigInt, denominator: BigInt, remainder: &mut BigInt) -> BigInt { unimplemented!() }
pub fn bigint_div(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_mod(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_pow(a: BigInt, b: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_fast_pow(a: BigInt, b: BigInt, m: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_modinv(a: BigInt, m: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_sqrt(n: BigInt) -> BigInt { unimplemented!() }
pub fn bigint_is_prime(n: BigInt) -> bool { unimplemented!() }
pub fn bigint_delete(n: BigInt) { unimplemented!() }
