#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct TextBuffer { _opaque: () }
pub struct GapBuffer {
    pub buffer: Vec<u8>,
    pub str_len: i32,
    pub gap_len: i32,
    pub gap_loc: i32,
}
pub fn GapBufferBackSpace(instance: &mut GapBuffer) { unimplemented!() }
pub fn GapBufferCharAt(instance: &GapBuffer, i: usize) -> u8 { unimplemented!() }
pub fn GapBufferMoveGap(instance: &mut GapBuffer, location: i32) -> i32 { unimplemented!() }
pub fn CreateGapBuffer(capacity: usize) -> Option<Box<GapBuffer>> { unimplemented!() }
pub fn DestroyGapBuffer(instance: Box<GapBuffer>) { unimplemented!() }
pub fn GapBufferInsertChar(instance: &mut GapBuffer, ch: u8) -> i32 { unimplemented!() }
pub fn GapBufferGetString(instance: &GapBuffer) -> Option<Vec<u8>> { unimplemented!() }
pub fn GapBufferSplit(instance: &mut GapBuffer) -> Option<Box<GapBuffer>> { unimplemented!() }
pub fn CreateGapBufferFromString(str: Option<&[u8]>, gap_len: usize) -> Option<Box<GapBuffer>> { unimplemented!() }
pub fn CreateTextBuffer(lines: usize, line_size: usize) -> Option<Box<TextBuffer>> { unimplemented!() }
pub fn DestroyTextBuffer(instance: Box<TextBuffer>) { unimplemented!() }
pub fn TextBufferMoveCursor(instance: &mut TextBuffer, row: i32, col: i32) { unimplemented!() }
pub fn TextBufferInsert(instance: &mut TextBuffer, ch: u8) -> i32 { unimplemented!() }
pub fn TextBufferBackspace(instance: &mut TextBuffer) -> i32 { unimplemented!() }
pub fn TextBufferNewLine(instance: &mut TextBuffer) -> i32 { unimplemented!() }
pub fn TextBufferGetLine(instance: &TextBuffer, row: i32) -> Option<Vec<u8>> { unimplemented!() }
pub fn CreateTextBufferFromFile(fp: Option<&mut std::fs::File>) -> Option<Box<TextBuffer>> { unimplemented!() }
