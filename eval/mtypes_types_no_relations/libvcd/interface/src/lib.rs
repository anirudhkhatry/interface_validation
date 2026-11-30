#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct ValueChange {
    pub timestamp: u32,
    pub value: [u8; 64],
}
pub struct Signal {
    pub name: [u8; 32],
    pub size: usize,
    pub value_changes: [ValueChange; 4096],
    pub changes_count: usize,
}
pub struct Timescale {
    pub unit: [u8; 8],
    pub scale: usize,
}
pub struct Vcd {
    pub signals_count: usize,
    pub signals: [Signal; 32],
    pub date: [u8; 64],
    pub version: [u8; 64],
    pub timescale: Timescale,
}
pub fn get_signal_index(string: &str) -> i32 { unimplemented!() }
pub fn vcd_read_from_path(path: &str) -> Option<Box<Vcd>> { unimplemented!() }
pub fn vcd_get_signal_by_name<'a>(vcd: &'a Vcd, signal_name: &str) -> Option<&'a Signal> { unimplemented!() }
pub fn vcd_signal_get_value_at_timestamp<'a>(signal: &'a Signal, timestamp: u32) -> Option<&'a [u8]> { unimplemented!() }
