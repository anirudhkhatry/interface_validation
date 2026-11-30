#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct TFCompressionBlock { _opaque: () }
pub struct TFHeader { _opaque: () }
pub struct TFVarHeader { _opaque: () }
pub struct TFChannelRange {
    pub firstChannelNumber: u32,
    pub channelCount: u32,
}
pub fn TFUint24_read(bd: &[u8]) -> u32 { unimplemented!() }
pub fn TFChannelRange_read<'a>(bd: &'a [u8], bs: usize, channelRange: &mut TFChannelRange, ep: Option<&mut &'a [u8]>) -> i32 { unimplemented!() }
pub fn TFError_string(err: i32) -> &'static str { unimplemented!() }
pub fn TFHeader_read<'a>(bd: &'a [u8], bs: usize, header: &mut TFHeader, ep: Option<&mut &'a [u8]>) -> i32 { unimplemented!() }
pub fn TFCompressionBlock_read<'a>(bd: &'a [u8], bs: usize, block: &mut TFCompressionBlock, ep: Option<&mut &'a [u8]>) -> i32 { unimplemented!() }
pub fn TFVarHeader_read<'a>(bd: &'a [u8], bs: usize, varHeader: &mut TFVarHeader, vd: Option<&mut [u8]>, vs: usize, ep: Option<&mut &'a [u8]>) -> i32 { unimplemented!() }
