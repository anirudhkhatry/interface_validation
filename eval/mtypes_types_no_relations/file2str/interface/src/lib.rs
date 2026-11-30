#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub fn ftell(stream: &mut std::fs::File) -> i64 { unimplemented!() }
pub fn fread(ptr: &mut [u8], size: usize, nmemb: usize, stream: &mut std::fs::File) -> usize { unimplemented!() }
pub fn file2strl(path: &std::ffi::CStr, file_len_out: Option<&mut u32>) -> Option<Vec<u8>> { unimplemented!() }
pub fn file2str(path: &std::ffi::CStr) -> Option<Vec<u8>> { unimplemented!() }
