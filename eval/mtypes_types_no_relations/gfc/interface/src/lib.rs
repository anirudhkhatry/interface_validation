#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct GFC {
    pub M: usize,
    pub r: usize,
    pub a: usize,
    pub b: usize,
    pub speck_exp: Vec<u32>,
}
pub fn speck_expand(K: &[u32; 4], S: &mut [u32; 27]) { unimplemented!() }
pub fn speck_encrypt(pt: &[u32; 2], ct: &mut [u32; 2], K: &[u32; 27]) { unimplemented!() }
pub fn gfc_init(range: usize, rounds: usize, seed: usize) -> Option<Box<GFC>> { unimplemented!() }
pub fn gfc_destroy(gfc: Box<GFC>) { unimplemented!() }
pub fn gfc_decrypt(gfc: &GFC, m: usize) -> usize { unimplemented!() }
pub fn gfc_encrypt(gfc: &GFC, m: usize) -> usize { unimplemented!() }
