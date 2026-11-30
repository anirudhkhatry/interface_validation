#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct IntVec {
    pub capacity: usize,
    pub size: usize,
    pub data: Vec<i32>,
}
pub fn trusted_utils_copy_bytes(to: &mut [u8], from: &[u8], nb_bytes: usize) { unimplemented!() }
pub fn trusted_utils_equal_signatures(left: &[u8; 16], right: &[u8; 16]) -> bool { unimplemented!() }
pub fn trusted_utils_calloc<T>(nb_objs: usize) -> Vec<T> { unimplemented!() }
pub fn clause_init(data: &[i32], nb_lits: i32) -> Vec<i32> { unimplemented!() }
pub fn exit_oom() { unimplemented!() }
pub fn trusted_utils_log(msg: &str) { unimplemented!() }
pub fn trusted_utils_log_err(msg: &str) { unimplemented!() }
pub fn trusted_utils_exit_eof() { unimplemented!() }
pub fn trusted_utils_try_match_arg<'a>(arg: &'a str, opt: &str, out: &mut Option<&'a str>) { unimplemented!() }
pub fn trusted_utils_try_match_flag(arg: &str, opt: &str, out: &mut bool) { unimplemented!() }
pub fn trusted_utils_malloc<T>(size: usize) -> Vec<T> { unimplemented!() }
pub fn trusted_utils_realloc<T>(from: Vec<T>, new_size: usize) -> Vec<T> { unimplemented!() }
pub fn trusted_utils_read_bool(file: &mut std::fs::File) -> bool { unimplemented!() }
pub fn trusted_utils_read_char(file: &mut std::fs::File) -> i32 { unimplemented!() }
pub fn trusted_utils_read_int(file: &mut std::fs::File) -> i32 { unimplemented!() }
pub fn trusted_utils_read_ints(data: &mut [i32], nb_ints: usize, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_read_ul(file: &mut std::fs::File) -> usize { unimplemented!() }
pub fn trusted_utils_read_uls(data: &mut [usize], nb_uls: usize, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_read_sig(out_sig: Option<&mut [u8; 16]>, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_bool(b: bool, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_char(c: i8, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_int(i: i32, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_ints(data: &[i32], nb_ints: usize, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_ul(u: usize, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_uls(data: &[usize], nb_uls: usize, file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_write_sig(sig: &[u8; 16], file: &mut std::fs::File) { unimplemented!() }
pub fn trusted_utils_sig_to_str(sig: &[u8; 16], out: &mut [u8]) { unimplemented!() }
pub fn trusted_utils_str_to_sig(str: &str, out: &mut [u8; 16]) -> bool { unimplemented!() }
pub fn int_vec_init(capacity: usize) -> Box<IntVec> { unimplemented!() }
pub fn int_vec_free(vec: &mut IntVec) { unimplemented!() }
pub fn int_vec_reserve(vec: &mut IntVec, new_size: usize) { unimplemented!() }
pub fn int_vec_push(vec: &mut IntVec, elem: i32) { unimplemented!() }
pub fn int_vec_clear(vec: &mut IntVec) { unimplemented!() }
