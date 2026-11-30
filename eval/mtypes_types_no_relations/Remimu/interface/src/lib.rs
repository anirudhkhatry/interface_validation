#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct RegexToken {
    pub kind: u8,
    pub mode: u8,
    pub count_lo: u16,
    pub count_hi: u16,
    pub mask: [u16; 16],
    pub pair_offset: i16,
}
pub struct RegexMatcherState {
    pub k: usize,
    pub group_state: u32,
    pub prev: usize,
    pub i: usize,
    pub range_min: usize,
    pub range_max: usize,
}
pub fn regex_parse(pattern: &[u8], tokens: &mut [RegexToken], token_count: &mut i16, flags: i32) -> i32 { unimplemented!() }
pub fn regex_match(tokens: &[RegexToken], text: &[u8], start_i: usize, cap_slots: usize, cap_pos: Option<&mut [i64]>, cap_span: Option<&mut [i64]>) -> i64 { unimplemented!() }
pub fn print_regex_tokens(tokens: &[RegexToken]) { unimplemented!() }
