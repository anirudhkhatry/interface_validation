#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct TwoBitHeader {
    pub magic: u32,
    pub version: u32,
    pub nChroms: u32,
}
pub struct TwoBitCL {
    pub chrom: Vec<String>,
    pub offset: Vec<u32>,
}
pub struct TwoBitMaskedIdx {
    pub size: Vec<u32>,
    pub nBlockCount: Vec<u32>,
    pub nBlockStart: Vec<Vec<u32>>,
    pub nBlockSizes: Vec<Vec<u32>>,
    pub maskBlockCount: Vec<u32>,
    pub maskBlockStart: Option<Vec<Vec<u32>>>,
    pub maskBlockSizes: Option<Vec<Vec<u32>>>,
    pub offset: Vec<u64>,
}
pub struct TwoBit {
    pub fp: Option<std::fs::File>,
    pub sz: u64,
    pub offset: u64,
    pub data: Option<Vec<u8>>,
    pub hdr: Option<Box<TwoBitHeader>>,
    pub cl: Option<Box<TwoBitCL>>,
    pub idx: Option<Box<TwoBitMaskedIdx>>,
}
pub fn byte2base(byte: u8, offset: usize) -> u8 { unimplemented!() }
pub fn bytes2bases(seq: &mut [u8], byte: &[u8], sz: usize, offset: usize) { unimplemented!() }
pub fn getByteMaskFromOffset(offset: i32) -> u8 { unimplemented!() }
pub fn twobitOpen(fname: &str, storeMasked: i32) -> Option<Box<TwoBit>> { unimplemented!() }
pub fn twobitClose(tb: Option<Box<TwoBit>>) { unimplemented!() }
pub fn twobitChromLen(tb: &TwoBit, chrom: &str) -> u32 { unimplemented!() }
pub fn twobitSequence(tb: &mut TwoBit, chrom: &str, start: u32, end: u32) -> Option<String> { unimplemented!() }
pub fn twobitBases<T>(tb: &mut TwoBit, chrom: &str, start: u32, end: u32, fraction: i32) -> Option<Vec<T>> { unimplemented!() }
