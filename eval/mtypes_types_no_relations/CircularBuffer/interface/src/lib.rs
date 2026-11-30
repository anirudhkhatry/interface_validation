#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CircularBuffer {
    pub size: usize,
    pub dataSize: usize,
    pub tailOffset: usize,
    pub headOffset: usize,
}
pub fn CircularBufferReset(cBuf: &mut CircularBuffer) { unimplemented!() }
pub fn CircularBufferGetCapacity(cBuf: &CircularBuffer) -> usize { unimplemented!() }
pub fn CircularBufferGetSize(cBuf: &CircularBuffer) -> usize { unimplemented!() }
pub fn CircularBufferGetDataSize(cBuf: &CircularBuffer) -> usize { unimplemented!() }
pub fn CircularBufferCreate(size: usize) -> Box<CircularBuffer> { unimplemented!() }
pub fn CircularBufferFree(cBuf: Box<CircularBuffer>) { unimplemented!() }
pub fn CircularBufferPush(cBuf: &mut CircularBuffer, src: &[u8], length: usize) { unimplemented!() }
pub fn CircularBufferPop(cBuf: &mut CircularBuffer, length: usize, dataOut: Option<&mut [u8]>) -> usize { unimplemented!() }
pub fn CircularBufferRead(cBuf: &CircularBuffer, length: usize, dataOut: Option<&mut [u8]>) -> usize { unimplemented!() }
pub fn CircularBufferPrint(cBuf: &CircularBuffer, hex: bool) { unimplemented!() }
