#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct RectOutInfo {
    pub x: i32,
    pub y: i32,
    pub packed: bool,
    pub page: i32,
}
pub struct RectR {
    pub id: i32,
    pub w: i32,
    pub h: i32,
    pub info: RectOutInfo,
}
pub fn empty_rect_r() -> RectOutInfo { unimplemented!() }
pub fn rect_pack(max_w: i32, max_h: i32, paging: bool, rects: &mut [RectR], rects_size: usize) -> bool { unimplemented!() }
