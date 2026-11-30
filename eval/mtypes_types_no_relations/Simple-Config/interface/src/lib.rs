#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CfgVal { _opaque: () }
pub struct Cfg {
    pub entries: Vec<CfgEntry>,
    pub count: usize,
    pub capacity: usize,
}
pub struct CfgColor {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}
pub struct CfgEntry {
    pub r#type: i32,
    pub key: [u8; 33],
    pub val: CfgVal,
}
pub struct CfgError {
    pub off: i32,
    pub col: i32,
    pub row: i32,
    pub msg: String,
}
pub struct Scanner<'a> {
    pub src: &'a [u8],
    pub len: i32,
    pub cur: usize,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn init_scanner<'a>(s: &mut Scanner<'a>, src: &'a [u8], src_len: i32) { unimplemented!() }
pub fn is_at_end(s: &Scanner<'_>) -> bool { unimplemented!() }
pub fn cur(s: &Scanner<'_>) -> usize { unimplemented!() }
pub fn set_cur(s: &mut Scanner<'_>, n: usize) { unimplemented!() }
pub fn peek(s: &Scanner<'_>) -> u8 { unimplemented!() }
pub fn peek_next(s: &Scanner<'_>) -> u8 { unimplemented!() }
pub fn advance(s: &mut Scanner<'_>) -> u8 { unimplemented!() }
pub fn advance2(s: &mut Scanner<'_>, n: usize) -> u8 { unimplemented!() }
pub fn skip_whitespace(s: &mut Scanner<'_>) { unimplemented!() }
pub fn skip_blank(s: &mut Scanner<'_>) { unimplemented!() }
pub fn skip_comment(s: &mut Scanner<'_>) { unimplemented!() }
pub fn skip_whitespace_and_comments(s: &mut Scanner<'_>) { unimplemented!() }
pub fn copy_slice_into(s: &Scanner<'_>, src_off: usize, src_len: usize, dst: &mut [u8], max: usize) { unimplemented!() }
pub fn match_literal(s: &Scanner<'_>, offset: usize, literal: &str, len: usize) -> bool { unimplemented!() }
pub fn consume_literal(s: &mut Scanner<'_>, offset: usize, literal: &str, len: usize) -> bool { unimplemented!() }
pub fn is_key(ch: u8) -> bool { unimplemented!() }
pub fn is_string(ch: u8) -> bool { unimplemented!() }
pub fn init_error(err: &mut CfgError) { unimplemented!() }
pub fn error(s: &Scanner<'_>, err: &mut CfgError, fmt: &str) -> i32 { unimplemented!() }
pub fn cfg_fprint_error(stream: &mut dyn std::io::Write, err: &CfgError) { unimplemented!() }
pub fn parse_string(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn consume_int(s: &mut Scanner<'_>, number: &mut i32, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn consume_float(s: &mut Scanner<'_>, number: &mut f32, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn match_float(s: &mut Scanner<'_>) -> bool { unimplemented!() }
pub fn parse_number(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_rgba(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_true(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_false(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_literal(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_value(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_key(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn consume_colon(s: &mut Scanner<'_>, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn parse_entry(s: &mut Scanner<'_>, entry: &mut CfgEntry, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn cfg_parse(src: &[u8], src_len: i32, cfg: &mut Cfg, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn read_file(filename: &std::path::Path, count: &mut i32, err: &mut String) -> Option<Vec<u8>> { unimplemented!() }
pub fn cfg_parse_file(filename: &std::path::Path, cfg: &mut Cfg, err: &mut CfgError) -> i32 { unimplemented!() }
pub fn get_val<'a>(cfg: &'a Cfg, key: &str, fallback: &'a dyn std::any::Any, r#type: i32) -> &'a dyn std::any::Any { unimplemented!() }
pub fn cfg_get_string<'a>(cfg: &'a Cfg, key: &str, fallback: &'a [u8; 65]) -> &'a [u8; 65] { unimplemented!() }
pub fn cfg_get_bool(cfg: &Cfg, key: &str, fallback: bool) -> bool { unimplemented!() }
pub fn cfg_get_int(cfg: &Cfg, key: &str, fallback: i32) -> i32 { unimplemented!() }
pub fn cfg_get_int_min(cfg: &Cfg, key: &str, fallback: i32, min: i32) -> i32 { unimplemented!() }
pub fn cfg_get_int_max(cfg: &Cfg, key: &str, fallback: i32, max: i32) -> i32 { unimplemented!() }
pub fn cfg_get_int_range(cfg: &Cfg, key: &str, fallback: i32, min: i32, max: i32) -> i32 { unimplemented!() }
pub fn cfg_get_float(cfg: &Cfg, key: &str, fallback: f32) -> f32 { unimplemented!() }
pub fn cfg_get_float_min(cfg: &Cfg, key: &str, fallback: f32, min: f32) -> f32 { unimplemented!() }
pub fn cfg_get_float_max(cfg: &Cfg, key: &str, fallback: f32, max: f32) -> f32 { unimplemented!() }
pub fn cfg_get_float_range(cfg: &Cfg, key: &str, fallback: f32, min: f32, max: f32) -> f32 { unimplemented!() }
pub fn cfg_get_color(cfg: &Cfg, key: &str, fallback: CfgColor) -> CfgColor { unimplemented!() }
pub fn cfg_fprint(stream: &mut dyn std::io::Write, cfg: &Cfg) { unimplemented!() }
