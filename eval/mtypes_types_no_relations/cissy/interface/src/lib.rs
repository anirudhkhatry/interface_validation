#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CsvField {
    pub data: Option<Vec<u8>>,
    pub len: usize,
}
pub struct CsvLine {
    pub field: Option<Vec<Box<CsvField>>>,
    pub fieldsize: usize,
    pub currentIdx: usize,
    pub eolStr: &'static str,
}
pub struct RangeElement {
    pub start: u32,
    pub end: u32,
    pub rangetype: i32,
    pub next: Option<Rc<RefCell<RangeElement>>>,
}
pub fn csvfield_printToFile(pField: &CsvField, fp: &mut dyn std::io::Write) { unimplemented!() }
pub fn csvfield_set(pField: &mut CsvField, buf: &[u8], offset: usize, buflen: usize) { unimplemented!() }
pub fn csvfield_append(pField: &mut CsvField, buf: &[u8], offset: usize, buflen: usize) { unimplemented!() }
pub fn csvfield_create() -> Box<CsvField> { unimplemented!() }
pub fn csvfield_reset(pField: &mut CsvField) { unimplemented!() }
pub fn csvline_getFieldCnt(cline: &CsvLine) -> usize { unimplemented!() }
pub fn csvline_getField(cline: &CsvLine, idx: usize) -> Option<&[u8]> { unimplemented!() }
pub fn csvline_reset(ptr: &mut CsvLine) { unimplemented!() }
pub fn csvline_create() -> Box<CsvLine> { unimplemented!() }
pub fn csvline_printToFile(ptr: &CsvLine, fp: &mut dyn std::io::Write) { unimplemented!() }
pub fn csvline_addField(cline: &mut CsvLine, txtfield: &[u8], fieldstartidx: usize, fieldlen: usize) { unimplemented!() }
pub fn csvline_appendField(cline: &mut CsvLine, txtfield: &[u8], fieldstartidx: usize, fieldlen: usize) { unimplemented!() }
pub fn rangeFree(list: Option<Rc<RefCell<RangeElement>>>) { unimplemented!() }
pub fn rangeCreate() -> Rc<RefCell<RangeElement>> { unimplemented!() }
pub fn rangeAddStartEnd(start: u32, end: u32, startOfList: Option<Rc<RefCell<RangeElement>>>) -> Rc<RefCell<RangeElement>> { unimplemented!() }
pub fn rangeAddGreaterEqual(num: u32, startOfList: Option<Rc<RefCell<RangeElement>>>) -> Rc<RefCell<RangeElement>> { unimplemented!() }
pub fn rangeAddSingle(num: u32, startOfList: Option<Rc<RefCell<RangeElement>>>) -> Rc<RefCell<RangeElement>> { unimplemented!() }
pub fn rangeElementToString<'a>(buf: &'a mut [u8], bufsize: usize, element: &RangeElement) -> &'a mut [u8] { unimplemented!() }
pub fn rangeListToString<'a>(buf: &'a mut [u8], bufsize: usize, startOfList: Option<Rc<RefCell<RangeElement>>>) -> &'a mut [u8] { unimplemented!() }
pub fn rangeContainsNum(num: u32, startOfList: &RangeElement) -> bool { unimplemented!() }
pub fn parseIntRanges(text: &[u8]) -> Option<Rc<RefCell<RangeElement>>> { unimplemented!() }
