#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct ListNode {
    pub data: i32,
    pub next: Option<Rc<RefCell<ListNode>>>,
}
pub struct SlothProgram {
    pub codes: Vec<u8>,
}
pub struct StackHeader {
    pub top: Option<Rc<RefCell<ListNode>>>,
    pub bottom: Option<Rc<RefCell<ListNode>>>,
}
pub fn sstack_empty(S: &StackHeader) -> bool { unimplemented!() }
pub fn sstack_new() -> Box<StackHeader> { unimplemented!() }
pub fn spush(S: &mut StackHeader, x: i32) { unimplemented!() }
pub fn spop(S: &mut StackHeader) -> i32 { unimplemented!() }
pub fn speek(S: &StackHeader, pos: i32) -> i32 { unimplemented!() }
pub fn sprint(S: &StackHeader) { unimplemented!() }
pub fn sstack_free(S: Box<StackHeader>) { unimplemented!() }
pub fn mathErr(msg: Option<&str>) { unimplemented!() }
pub fn opErr(r#type: Option<&str>, code: u8) { unimplemented!() }
pub fn execute(sbin: &SlothProgram) -> i32 { unimplemented!() }
pub fn progLen(f: &mut std::fs::File) -> i32 { unimplemented!() }
pub fn freeProgram(P: Box<SlothProgram>) { unimplemented!() }
pub fn readline(file: &mut std::fs::File) -> Vec<i8> { unimplemented!() }
pub fn parse(filepath: &str) -> Box<SlothProgram> { unimplemented!() }
