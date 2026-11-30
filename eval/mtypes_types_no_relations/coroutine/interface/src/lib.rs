#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Schedule {
    pub running: i32,
}
pub fn coroutine_running(S: &Schedule) -> i32 { unimplemented!() }
pub fn coroutine_open() -> Box<Schedule> { unimplemented!() }
pub fn coroutine_close(arg1: Box<Schedule>) { unimplemented!() }
pub fn coroutine_new<T>(arg1: &mut Schedule, arg2: fn(&mut Schedule, &mut T), ud: &mut T) -> i32 { unimplemented!() }
pub fn coroutine_resume(arg1: &mut Schedule, id: i32) { unimplemented!() }
pub fn coroutine_status(arg1: &Schedule, id: i32) -> i32 { unimplemented!() }
pub fn coroutine_yield(arg1: &mut Schedule) { unimplemented!() }
