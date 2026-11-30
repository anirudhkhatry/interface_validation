#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct MemBlock {
    pub start: usize,
    pub size: usize,
}
pub struct Ljmm<'a> {
    pub page_size: usize,
    pub page_mask: usize,
    pub addr_upbound: usize,
    pub addr_lowbound: usize,
    pub dummy_blk: usize,
    pub map_file: Option<&'a str>,
    pub buffer: Option<&'a mut [u8]>,
    pub buf_len: i32,
    pub OS_take_care_1G_2G: i8,
    pub init_succ: i8,
    pub _p: core::marker::PhantomData<(&'a (),)>,
}
pub fn ljmm_init() { unimplemented!() }
pub fn ljmm_finalize() { unimplemented!() }
pub fn read_maps_to_buffer() -> i32 { unimplemented!() }
pub fn page_align_addr(addr: usize) -> usize { unimplemented!() }
pub fn parse_addr(addr_str: &[u8], addr_val: &mut usize) -> i32 { unimplemented!() }
pub fn find_best_fit(length: usize) -> usize { unimplemented!() }
pub fn __wrap_mmap64(addr: Option<usize>, length: usize, prot: i32, flags: i32, fd: i32, offset: i64) -> usize { unimplemented!() }
pub fn ljmm_let_OS_take_care_1G_2G(turn_on: i32) { unimplemented!() }
pub fn ljmm_test_set_test_param(map_file: Option<&'static str>, sbrk0: usize, page_size: i32) { unimplemented!() }
pub fn ljmm_let_OS_take_care_1G_2G_st<'a>(st: &mut Ljmm<'a>, turn_on: i32) { unimplemented!() }
pub fn ljmm_test_set_test_param_st<'a>(st: &mut Ljmm<'a>, map_file: Option<&'a str>, sbrk0: usize, page_size: i32) { unimplemented!() }
pub fn sbrk(increment: i64) -> Option<usize> { unimplemented!() }
pub fn __real_mmap64(addr: Option<usize>, length: usize, prot: i32, flags: i32, fd: i32, offset: i64) -> usize { unimplemented!() }
