#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct fnvhash { _opaque: () }
pub struct Header {
    pub version: usize,
    pub n: usize,
    pub p: f64,
    pub k: usize,
    pub m: usize,
    pub N: usize,
}
pub struct BloomFilter {
    pub version: usize,
    pub datasize: usize,
    pub h: Header,
    pub M: usize,
    pub v: Vec<usize>,
    pub Data: Vec<u8>,
    pub modified: i32,
    pub error: i32,
}
pub fn fnv1(buf: &[u8], buf_size: usize) -> usize { unimplemented!() }
pub fn fleur_initialize(n: usize, p: f64, buf: Vec<u8>) -> BloomFilter { unimplemented!() }
pub fn fleur_bloom_filter_from_file(f: &mut std::fs::File) -> BloomFilter { unimplemented!() }
pub fn fleur_add(bf: &mut BloomFilter, buf: &[u8], buf_size: usize) -> i32 { unimplemented!() }
pub fn fleur_check(bf: &BloomFilter, buf: &[u8], buf_size: usize) -> i32 { unimplemented!() }
pub fn fleur_join(src: &BloomFilter, dst: &mut BloomFilter) -> i32 { unimplemented!() }
pub fn fleur_bloom_filter_to_file(bf: &mut BloomFilter, of: &mut std::fs::File) -> i32 { unimplemented!() }
pub fn fleur_set_data(bf: &mut BloomFilter, buf: &[u8], buf_size: usize) { unimplemented!() }
pub fn fleur_fingerprint(bf: &BloomFilter, buf: &[u8], buf_size: usize, fingerprint: &mut Vec<usize>) { unimplemented!() }
pub fn fleur_destroy_filter(bf: &mut BloomFilter) { unimplemented!() }
pub fn fleur_print_header(h: &Header) { unimplemented!() }
pub fn fleur_print_filter(bf: &BloomFilter) { unimplemented!() }
pub fn fleur_check_header(h: &Header) -> i32 { unimplemented!() }
pub fn getDigest(fh: &fnvhash, str: &mut [u8]) { unimplemented!() }
pub fn print_bin(n: usize) -> String { unimplemented!() }
